// GĐ3 for Microbig. The Agent works alone in a private copy; this file prepares the copy and judges what it left.
import { spawn } from 'node:child_process'
import { copyFileSync, cpSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, utimesSync, writeFileSync } from 'node:fs'
import { basename, dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { isLoginError, splitModel, vendorName } from './codex-agent.mjs'
import { createProgressTracker, recordUsage, watchCancellation } from './gd2-runner.mjs'
import { changedFiles, commitBaseline, dependencies, exportTree, inOrder, projectToken, Refused, REPO, PROJECT_ID, syncMirror, ticketCancelled, treeOf, writeFiles } from './microbig-workspace.mjs'
import { uploadEvidenceImages } from './publish.mjs'
import { helps, MODELS, stageModels, stageOn, SWITCHES } from './stage-settings.mjs'
import { holdsSecret, runAgent } from './vendor-agent.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const JOB = /^(\d{1,10})-(fix|repair|live|probe)-[0-9a-f]{16}$/
export const CHECKS = [
  ['lint', ['npm', 'run', 'lint']],
  ['typecheck', ['npm', 'run', 'typecheck']],
  ['test:unit', ['npm', 'run', 'test:unit']],
  ['build', ['npm', 'run', 'build']],
]
// Some of Microbig's tests fail by chance on unchanged code. One that is really broken fails twice; CI runs them all again.
const TWICE = 'test:unit'
const failedTests = tail => [...new Set([...tail.matchAll(/^\s*(?:✖|not ok \d+ -)\s+(.+?)(?:\s+\([\d.]+ms\))?\s*$/gm)].map(m => m[1]))]
  .filter(name => name !== 'failing tests:').slice(0, 3)
const MINUTES = { fix: 45, repair: 30, live: 10 }
// The second model has to end before review.py gives the job up, with time left for the checks.
const LATEST = { fix: 75, repair: 55, live: 22 }
const SITE = 'https://microbig-prototype.pages.dev/'

function config(env = process.env) {
  const state = env.MICROBIG_STATE || '/var/lib/microbig-review'
  return {
    jobs: join(state, 'jobs'),
    progressDir: join(state, 'progress', 'gd3'),
    usage: join(state, 'gd3-usage.jsonl'),
    models: env.MICROBIG_MODELS || join(state, 'decisions', MODELS),
    switches: join(state, 'decisions', SWITCHES),
    data: env.MICROBIG_DATA || '/data/agentfleet/microbig',
    tickets: env.GD2_TICKETS_ROOT || '',
    routes: env.MICROBIG_ROUTES || '/var/lib/agentfleet/tg/project-routes.json',
    sandbox: env.GD2_CODEX_BIN || '',
  }
}

const readJson = file => JSON.parse(readFileSync(file, 'utf8'))
function writeJson(file, value) {
  writeFileSync(file + '.tmp', JSON.stringify(value, null, 2) + '\n', { mode: 0o600 })
  renameSync(file + '.tmp', file)
}

/** Run one command in the same sandbox as the Agent. Only the end of its output is kept. */
export function sandboxed(sandbox, workdir, cwd, command, { signal, minutes = 15 } = {}) {
  return new Promise((resolve, reject) => {
    signal?.throwIfAborted()
    const child = spawn(sandbox, ['--run', cwd, ...command], {
      stdio: ['ignore', 'pipe', 'pipe'], env: { ...process.env, GD2_TICKET_DIR: workdir },
    })
    let tail = ''
    const keep = data => { tail = (tail + data).slice(-8000) }
    child.stdout.on('data', keep)
    child.stderr.on('data', keep)
    const stop = code => { child.kill('SIGTERM'); reject(new Refused(code, command.join(' '))) }
    const timer = setTimeout(() => stop('timeout'), minutes * 60000)
    signal?.addEventListener('abort', () => stop('cancelled'), { once: true })
    child.on('error', error => { clearTimeout(timer); reject(error) })
    child.on('close', code => { clearTimeout(timer); resolve({ code, tail }) })
  })
}

/** Width and height of a plausible PNG screenshot, or a refusal. */
export function pngSize(file) {
  if (!existsSync(file)) throw new Refused('evidence', 'thiếu ' + basename(file))
  const data = readFileSync(file)
  if (data.length < 1000 || data.length > 8 << 20 || data.toString('latin1', 0, 8) !== '\x89PNG\r\n\x1a\n'
    || data.toString('latin1', 12, 16) !== 'IHDR') throw new Refused('evidence', basename(file) + ' không phải ảnh PNG')
  const [width, height] = [data.readUInt32BE(16), data.readUInt32BE(20)]
  if (width < 200 || height < 200) throw new Refused('evidence', basename(file) + ' quá nhỏ')
  return { width, height, data }
}

function text(value, max) {
  const clean = typeof value === 'string' ? value.replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g, '').trim() : ''
  if (holdsSecret(clean)) throw new Refused('secret')
  return clean.slice(0, max)
}

export function readResult(work, kind) {
  let value
  try { value = readJson(join(work, 'RESULT.json')) } catch { throw new Refused('result', 'RESULT.json') }
  if (kind === 'live') {
    if (!['fixed', 'still', 'unsure'].includes(value?.status)) throw new Refused('result', 'status')
    return { status: value.status, note: text(value.note, 400) }
  }
  if (!['fixed', 'blocked', 'needs_scope'].includes(value?.status)) throw new Refused('result', 'status')
  if (value.status !== 'fixed') {
    const reason = text(value.reason, 600)
    if (!reason) throw new Refused('result', 'reason')
    const paths = Array.isArray(value.paths) ? value.paths.filter(p => typeof p === 'string').slice(0, 6) : []
    throw new Stopped(value.status, reason, paths)
  }
  const page = text(value.page, 200)
  if (kind === 'fix' && !/^\/[^\s\\]*$/.test(page)) throw new Refused('result', 'page')
  const steps = Array.isArray(value.steps) ? value.steps.slice(0, 12).map(s => text(s, 400)).filter(Boolean) : []
  return { status: 'fixed', cause: text(value.cause, 1200), change: text(value.change, 1200), page, steps, reply: text(value.reply, 200) }
}

/** The Agent stopped on purpose and says why. */
class Stopped extends Error {
  constructor(status, reason, paths) {
    super(reason)
    Object.assign(this, { code: status, reason, paths })
  }
}

// What the Agent has left so far tells which step it is on; it is never asked to report progress.
function agentStage(kind, work) {
  const has = name => existsSync(join(work, 'evidence', name))
  if (kind === 'live') return 'live'
  if (kind === 'fix' && !has('before.png')) return 'reproduce'
  return has('after.png') ? 'prove' : 'fix'
}

async function prepare(job, work, cfg, deps, { signal, guard }) {
  guard()
  const context = join(work, 'context')
  mkdirSync(join(work, 'evidence'), { recursive: true })
  mkdirSync(context, { recursive: true })
  // The GĐ2 folder: its report, its pictures and what the reporter sent.
  const gd2 = ['bug', 'task', 'feedback'].map(kind => join(cfg.tickets, kind, `ticket-${job.number}`)).find(existsSync)
  if (gd2) {
    for (const [from, to] of [['context/telegram', 'telegram'], ['context/request.md', 'request.md'], ['context/messages.md', 'messages.md'],
      ['context/owner.md', 'owner.md'],
      ['RESULT.md', 'gd2/RESULT.md'], ['evidence', 'gd2/evidence']]) {
      if (existsSync(join(gd2, from))) cpSync(join(gd2, from), join(context, to), { recursive: true })
    }
  }
  if (job.kind === 'live') {
    for (const name of ['before', 'after']) {
      const picture = join(cfg.jobs, `${job.source}-${name}.png`)
      if (JOB.test(job.source || '') && existsSync(picture)) copyFileSync(picture, join(context, name + '.png'))
    }
    writeFileSync(join(context, 'LIVE.json'), JSON.stringify({ page: job.page, steps: job.steps, change: job.change, cause: job.cause }, null, 2))
    return null
  }
  writeFileSync(join(context, 'APPROVED.json'), JSON.stringify({ title: job.title, ...job.plan, scope: job.scope }, null, 2))
  const mirror = join(cfg.data, 'main.git')
  await deps.sync({ mirror, token: deps.token(), signal })
  guard()
  const tree = await treeOf(mirror, job.main)
  const repo = join(work, 'repo')
  await exportTree(mirror, job.main, repo)
  await commitBaseline(repo)
  guard()
  if (job.kind === 'repair') {
    writeFiles(repo, job.files)
    writeFileSync(join(context, 'CI.json'), JSON.stringify(job.ci, null, 2))
  }
  const must = async (cwd, command, minutes) => {
    guard()
    const { code, tail } = await deps.run(work, cwd, command, { minutes, signal })
    guard()
    if (code !== 0) throw new Refused('prepare', `${command.join(' ')}: ${tail.trim().split('\n').at(-1)?.slice(0, 200) || code}`)
  }
  await dependencies({ cache: join(work, '..', 'deps'), dir: repo, install: folder => deps.install(work, folder, must) })
  await must(repo, ['node', 'scripts/prototype/media.mjs'], 15)
  return { repo, tree }
}

const PROMPTS = {
  fix: ['MICROBIG-GD3.md', 'Hãy tái hiện, sửa, chứng minh và ghi kết quả'],
  repair: ['MICROBIG-GD3.md', 'Hãy sửa theo CI (mục 6) và ghi kết quả'],
  live: ['MICROBIG-LIVE.md', 'Hãy kiểm tra website thật và ghi kết quả'],
}

function prompt(job, work) {
  const [guide, order] = PROMPTS[job.kind]
  const given = name => {
    const file = join(work, 'context', name)
    return existsSync(file) ? `\n## context/${name}\n` + readFileSync(file, 'utf8').trim() : ''
  }
  return [readFileSync(join(HERE, guide), 'utf8'), '\n---\n# Việc hiện tại', `- **Thư mục:** \`${work}\``,
    `- **Ticket:** \`${REPO}#${job.number}\`${job.title ? ' · ' + job.title : ''}`,
    given('request.md'), given('messages.md'), given('owner.md'),
    `\n${order} vào \`${join(work, 'RESULT.json')}\`.`].join('\n')
}

/** The pictures and the changes are handed over by now: only the logs and the result stay, for looking back. */
function tidy(work) {
  if (!existsSync(work)) return
  for (const name of readdirSync(work)) if (!['logs', 'RESULT.json'].includes(name)) rmSync(join(work, name), { recursive: true, force: true })
}

/** One line for each session that used a model, for the costs on Admin. A fix that was refused had its price too. */
function writeUsage(cfg, job, state, usage, startedAt, endedAt, model = job.model) {
  if (!cfg.usage || !(usage?.tokens_in || usage?.tokens_out)) return
  recordUsage({
    ts: Math.round(endedAt / 1000), stage: 'gd3', phase: 'gd3_' + job.kind, ticket_key: job.id, ticket_ref: `${REPO}#${job.number}`,
    intent: job.kind, ...splitModel(model), auth: usage.auth, latency_ms: Math.max(0, Math.round(endedAt - startedAt)), model_calls: usage.model_calls || 0,
    tokens_in: usage.tokens_in || 0, cache_hit_tokens: usage.cache_hit_tokens || 0, tokens_out: usage.tokens_out || 0,
    reasoning_tokens: usage.reasoning_tokens || 0, published: false, state,
  }, cfg.usage)
}

/** The first start with this log: take over what the kept results still say about earlier fixes. */
export function pastUsage(cfg) {
  if (existsSync(cfg.usage) || !existsSync(cfg.jobs)) return
  const past = []
  for (const name of readdirSync(cfg.jobs)) {
    const id = name.replace(/\.result$/, '')
    if (id === name || !JOB.test(id)) continue
    try {
      const at = ending => statSync(join(cfg.jobs, id + ending)).mtimeMs
      const { state, usage } = readJson(join(cfg.jobs, name))
      past.push([at('.result'), readJson(join(cfg.jobs, id + '.json')), state, usage, at('.started')])
    } catch {} // a job without its order or its start says nothing about the model
  }
  for (const [ended, job, state, usage, started] of past.sort((a, b) => a[0] - b[0])) writeUsage(cfg, job, state, usage, started, ended)
}

function cancelled(cfg, job) {
  return existsSync(join(cfg.jobs, job.id + '.cancel')) || Boolean(job.number && ticketCancelled(dirname(cfg.jobs), job.number))
}

export async function processJob(job, cfg, overrides = {}) {
  const deps = {
    agent: runAgent,
    sync: syncMirror,
    token: () => projectToken(cfg.routes),
    run: (work, cwd, command, extra) => sandboxed(cfg.sandbox, work, cwd, command, extra),
    install: (work, folder, must) => must(folder, ['npm', 'ci', '--no-audit', '--no-fund'], 15),
    upload: uploadEvidenceImages,
    ...overrides,
  }
  const work = join(cfg.data, 'work', job.id)
  const out = { schema: 1, id: job.id, number: job.number, kind: job.kind, state: 'failed', code: '', reason: '' }
  const task = { repo: REPO, issueNumber: job.number, intent: job.kind, revision: 1 }
  rmSync(work, { recursive: true, force: true })
  mkdirSync(join(work, 'logs'), { recursive: true })
  const began = Date.now()
  let model = job.model, since = began
  let used // the last count the Agent gave, also when it was stopped before its end
  const progress = createProgressTracker({ key: job.id, ticketDir: work, task }, began, cfg.progressDir, 'Chuẩn bị mã nguồn main và môi trường')
  progress.setStage('prepare', 'prepare', job.kind === 'live' ? 'Chuẩn bị kiểm tra website thật' : 'Chuẩn bị mã nguồn main và môi trường', splitModel(job.model))
  const watch = watchCancellation(() => cancelled(cfg, job))
  const { signal, guard } = watch
  try {
    let source = await prepare(job, work, cfg, deps, watch)
    guard()
    const ask = (choice, minutes) => deps.agent({
      ticketDir: work, prompt: prompt(job, work), model: choice.model, effort: choice.effort, storageState: null, staffSession: null,
      codexBin: cfg.sandbox, timeoutMs: minutes * 60000, signal,
      onProgress: event => {
        if (event.usage) used = event.usage
        progress.onAgentProgress({ ...event, stage: agentStage(job.kind, work) })
      },
    })
    let run
    try {
      run = await ask(job, MINUTES[job.kind])
    } catch (error) {
      guard()
      const spare = cfg.models ? stageModels(cfg.models, 'execution').fallback : null
      const minutes = Math.min(MINUTES[job.kind], LATEST[job.kind] - (Date.now() - began) / 60000)
      // Work that took all its time is too big, whoever does it.
      if (!helps(spare, job.model) || /_timeout$/.test(error.message) || minutes < MINUTES.live) throw error
      const next = splitModel(spare.model), name = vendorName(splitModel(job.model).provider)
      console.error(`[gd3-microbig] ${job.id}: ${name} failed (${error.message}), falling back to ${spare.model}`)
      writeUsage(cfg, job, 'failed', used, began, Date.now())
      used = undefined
      model = spare.model
      since = Date.now()
      progress.setStage('prepare', 'fallback', `${name} ${error.quota ? 'hết hạn mức' : 'lỗi'} → chuyển sang ${next.model}`, next)
      // It starts from a clean copy: what the first model left half done is nobody's work.
      for (const file of readdirSync(work)) if (file !== 'logs') rmSync(join(work, file), { recursive: true, force: true })
      source = await prepare(job, work, cfg, deps, watch)
      guard()
      run = await ask(spare, minutes)
    }
    if (run.usage) used = run.usage
    guard()
    const result = readResult(work, job.kind)
    const pictures = join(work, 'evidence')
    const keep = names => { for (const name of names) copyFileSync(join(pictures, name), join(cfg.jobs, `${job.id}-${name}`)) }
    if (job.kind === 'live') {
      pngSize(join(pictures, 'live.png'))
      keep(['live.png'])
      Object.assign(out, { state: 'done', result, evidence: ['live.png'] })
    } else {
      progress.setStage('check', 'check_changes', 'Đối chiếu thay đổi với phạm vi đã duyệt')
      const files = changedFiles(source.repo, source.tree, job.scope)
      if (Object.values(files).some(holdsSecret)) throw new Refused('secret')
      const names = job.kind === 'fix' ? ['before.png', 'after.png'] : readdirSync(pictures).filter(n => n === 'after.png')
      const sizes = names.map(name => pngSize(join(pictures, name)))
      if (job.kind === 'fix') {
        if (sizes[0].width !== sizes[1].width) throw new Refused('evidence', 'hai ảnh khác kích thước khung')
        if (sizes[0].data.equals(sizes[1].data)) throw new Refused('evidence', 'ảnh trước và sau giống hệt nhau')
      }
      const checks = []
      for (const [name, command] of CHECKS) {
        progress.setStage('check', name, 'npm run ' + name)
        const started = Date.now()
        guard()
        let { code, tail } = await deps.run(work, source.repo, command, { signal })
        guard()
        if (code !== 0 && name === TWICE) {
          writeFileSync(join(work, 'logs', 'check-test-unit-first.log'), tail)
          console.log(`[gd3-microbig] ${job.id} ${name} again: ${failedTests(tail).join('; ')}`)
          progress.setStage('check', name, 'npm run ' + name + ' (chạy lại một lần)')
          ;({ code, tail } = await deps.run(work, source.repo, command, { signal }))
          guard()
        }
        checks.push({ name, ok: code === 0, seconds: Math.round((Date.now() - started) / 1000) })
        if (code !== 0) {
          writeFileSync(join(work, 'logs', `check-${name.replace(':', '-')}.log`), tail)
          out.checks = checks
          const broken = failedTests(tail)
          throw new Refused('checks', `npm run ${name} không đạt` + (broken.length ? ': ' + broken.join('; ').slice(0, 400) : ''))
        }
      }
      // A check may write files too. What was tested has to be what is delivered.
      if (JSON.stringify(changedFiles(source.repo, source.tree, job.scope)) !== JSON.stringify(files)) throw new Refused('changed_by_checks')
      keep(names)
      let uploaded = []
      if (job.kind === 'fix') {
        progress.setStage('check', 'upload_evidence', 'Tải ảnh trước và sau lên GitHub')
        try {
          guard()
          uploaded = await deps.upload({ ticketDir: work, task, pngs: names, signal, guard })
        } catch (error) {
          guard()
          console.error(`[gd3-microbig] #${job.number} evidence not uploaded: ${error.message}`)
        }
      }
      guard()
      Object.assign(out, { state: 'done', files, checks, evidence: names, images: Object.fromEntries(uploaded.map(i => [i.name, i.url])), result })
    }
    out.usage = run.usage
    progress.finish('done', { stage: 'done', last_action: 'done', last_detail: 'Hoàn tất',
      verdict: job.kind !== 'live' ? 'Đã sửa và kiểm tra' : { fixed: 'Lỗi đã hết', still: 'Lỗi vẫn còn', unsure: 'Chưa đủ căn cứ' }[result.status],
      result_summary: (job.kind === 'live' ? result.note : result.change) || null })
  } catch (error) {
    // The abort can surface as any error of the step it interrupted.
    const code = signal.aborted || cancelled(cfg, job) ? 'cancelled' : error.code || error.message
    const known = error instanceof Refused || error instanceof Stopped
    Object.assign(out, { state: error instanceof Stopped ? 'stopped' : 'failed', code: String(code).slice(0, 40),
      reason: error.reason || (known ? error.detail : '') || '', ...(error.paths?.length ? { paths: error.paths } : {}) })
    if (!known) console.error(`[gd3-microbig] ${job.id}: ${error.message}`)
    progress.finish('failed', { error: out.reason || out.code, last_action: 'error', last_detail: out.reason || out.code })
  } finally {
    watch.close()
    tidy(work)
    writeUsage(cfg, job, out.state, used, since, Date.now(), model)
  }
  return out
}

/**
 * Try the models the Owner picked the way real work uses them: same CLI, login and sandbox, one shell command.
 * Another vendor is saved as soon as it is signed in, so here it also has to use the browser and leave a picture.
 * Admin has a sentence for `quota`, `login`, `timeout`, `result` and `picture`, see microbig_models.py.
 */
export async function processProbe(job, cfg, overrides = {}) {
  const agent = overrides.agent || runAgent
  const out = { schema: 1, id: job.id, number: job.number, kind: 'probe', state: 'failed', code: '', reason: '' }
  const abort = new AbortController()
  const watch = setInterval(() => { if (existsSync(join(cfg.jobs, job.id + '.cancel'))) abort.abort() }, 1000)
  const work = join(cfg.data, 'work', job.id)
  let tried, empty
  try {
    if (!Array.isArray(job.choices) || !job.choices.length || job.choices.length > 4) throw new Refused('job')
    for (const { model, effort } of job.choices) {
      const other = splitModel(model).provider !== 'codex'
      tried = model
      rmSync(work, { recursive: true, force: true })
      mkdirSync(join(work, 'evidence'), { recursive: true })
      try {
        await agent({ ticketDir: work, model, effort, codexBin: cfg.sandbox, timeoutMs: other ? 180000 : 120000, signal: abort.signal, prompt: other ? 'This is a check of your tools. Do exactly these two steps, then stop:\n1. Run one shell command that writes the word OK to RESULT.txt in the current folder.\n'
          + `2. With the Playwright browser tools open ${SITE} and save a screenshot as evidence/page.png.`
          : 'Availability check only. Run one shell command that writes the word OK to RESULT.txt in the current folder, then stop.' })
      } catch (error) {
        // Without quota it is still worth knowing whether the model behind it works.
        if (!error.quota) throw error
        empty ||= { error, model }
        continue
      }
      const file = join(work, 'RESULT.txt'), picture = join(work, 'evidence/page.png')
      if (!existsSync(file) || readFileSync(file, 'utf8').trim() !== 'OK') throw new Refused('result', model)
      if (other && !(existsSync(picture) && statSync(picture).size > 1000)) throw new Refused('picture', model)
    }
    if (empty) { tried = empty.model; throw empty.error }
    out.state = 'done'
  } catch (error) {
    out.code = abort.signal.aborted ? 'cancelled' : error.quota ? 'quota' : /_timeout$/.test(error.message) ? 'timeout'
      : isLoginError(error.reason) ? 'login' : String(error.code || error.message).slice(0, 40)
    out.model = tried
    console.error(`[gd3-microbig] ${job.id}: ${tried} ${holdsSecret(error.message) ? out.code : error.message}`)
  } finally {
    clearInterval(watch)
    rmSync(work, { recursive: true, force: true })
  }
  return out
}

/** One pass over the jobs of the Listener. A job is started once: a crash is reported, never repeated. */
export async function sweepJobs(cfg, overrides, wanted = () => true) {
  let ran = 0
  const tried = new Set()
  const list = () => inOrder(dirname(cfg.jobs), (existsSync(cfg.jobs) ? readdirSync(cfg.jobs).sort() : [])
    .filter(name => name.endsWith('.json') && JOB.test(name.slice(0, -5)) && !tried.has(name)), name => Number(name.split('-')[0]))
  for (let names = list(); names.length;) {
    const name = names.shift()
    tried.add(name)
    const id = name.replace(/\.json$/, '')
    if (!wanted(id.split('-')[1]) || existsSync(join(cfg.jobs, id + '.result'))) continue
    const base = { schema: 1, id, number: Number(id.split('-')[0]), kind: id.split('-')[1], state: 'failed', reason: '' }
    const result = join(cfg.jobs, id + '.result')
    const started = join(cfg.jobs, id + '.started')
    if (existsSync(started)) { tidy(join(cfg.data, 'work', id)); writeJson(result, { ...base, code: 'interrupted' }); continue }
    if (cancelled(cfg, base)) { writeJson(result, { ...base, code: 'cancelled' }); continue }
    // Switched off for this project: a new fix waits, and its time to start does not run out. What has begun is brought to its end.
    if (base.kind === 'fix' && cfg.switches && !stageOn(cfg.switches, PROJECT_ID, 'gd3')) { utimesSync(join(cfg.jobs, name), new Date(), new Date()); continue }
    writeFileSync(started, '', { mode: 0o600 })
    console.log(`[gd3-microbig] ${id}`)
    try {
      const job = readJson(join(cfg.jobs, name))
      if (job.id !== id || job.number !== base.number || job.kind !== base.kind) throw new Refused('job')
      const answer = await (job.kind === 'probe' ? processProbe : processJob)(job, cfg, overrides)
      writeJson(result, cancelled(cfg, job) ? { ...base, code: 'cancelled' } : answer)
    } catch (error) {
      console.error(`[gd3-microbig] ${id}: ${error.message}`)
      writeJson(result, { ...base, code: 'job' })
    }
    ran += 1
    names = list() // the Owner may have moved another ticket up while this one ran
  }
  return ran
}

function forget(cfg, days = 30) {
  for (const folder of [cfg.jobs, join(cfg.data, 'work')]) {
    if (!existsSync(folder)) continue
    for (const name of readdirSync(folder)) {
      const path = join(folder, name)
      if (JOB.test(name.split('.')[0].replace(/-(?:before|after|live)$/, '')) && Date.now() - statSync(path).mtimeMs > days * 86400000) rmSync(path, { recursive: true, force: true })
    }
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const cfg = config()
  console.log('[gd3-microbig] started')
  const loop = async wanted => {
    for (;;) {
      await sweepJobs(cfg, undefined, wanted)
      if (process.argv.includes('--once')) break
      forget(cfg)
      await new Promise(r => setTimeout(r, 5000))
    }
  }
  forget(cfg)
  pastUsage(cfg)
  // The Owner waits for a model check on Admin; a fix can take most of an hour.
  await Promise.all([loop(kind => kind === 'probe'), loop(kind => kind !== 'probe')])
}
