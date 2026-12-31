import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { isLoginError, parseCodexLog, runCodexAgent, splitModel, vendorName } from './codex-agent.mjs'
import { runFlashAgent } from './flash-agent.mjs'
import { parseTaskMd, publishTicketResult } from './publish.mjs'
import { MODELS, SETTINGS, stageModels, stageOn, SWITCHES } from './stage-settings.mjs'
import { holdsSecret, runAgent, vendorsFolder } from './vendor-agent.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const TICKETS_ROOT = process.env.GD2_TICKETS_ROOT || '/data/agentfleet/gd2'
const STATE_FILE = process.env.GD2_STATE_FILE || '/var/lib/tg-gd2/native-state.json'
const USAGE_FILE = process.env.GD2_USAGE_FILE || '/var/lib/tg-gd2/usage.jsonl'
const PROGRESS_DIR = process.env.GD2_PROGRESS_DIR || '/var/lib/tg-gd2/progress'
const SECRETS_DIR = process.env.GD2_SECRETS_DIR || '/etc/tg-triage/secrets'
const AGENT_MD = process.env.GD2_AGENT_MD || join(HERE, 'AGENT.md')
const OWNER_SESSION = process.env.GD2_OWNER_SESSION || '/run/tg-gd2/native-owner.json'
const STAFF_SESSION = process.env.GD2_STAFF_SESSION || '/run/tg-gd2/native-staff.json'
// What AGENT.md sends the Agent to. In the sandbox of a connected vendor nothing else of this machine is there.
const VENDOR_SEES = (process.env.GD2_VENDOR_SEES
  || '/data/repos/vlink-nexora:/data/repos/vlink-nexora-fe:/var/lib/tg-triage-codegraph:/opt/agentfleet/gd2-case-toolbox/skills').split(':')
const VENDOR_SANDBOX = process.env.GD2_VENDOR_SANDBOX || join(HERE, 'microbig-sandbox.sh')
const POLL_MS = Number(process.env.GD2_POLL_MS || 5000)
const MAX_ATTEMPTS = Number(process.env.GD2_MAX_ATTEMPTS || 2)
const RETRY_BACKOFF_MS = Number(process.env.GD2_RETRY_BACKOFF_MS || 60000)
// A try without quota ends in seconds and costs nothing. Credits or an early reset are noticed this way too.
const QUOTA_WAIT_MS = Number(process.env.GD2_QUOTA_WAIT_MS || 15 * 60000)

function loadState(stateFile = STATE_FILE) {
  if (!existsSync(stateFile)) return { done: {}, failed: {} }
  try {
    const parsed = JSON.parse(readFileSync(stateFile, 'utf8'))
    return {
      done: parsed && typeof parsed.done === 'object' ? parsed.done : {},
      failed: parsed && typeof parsed.failed === 'object' ? parsed.failed : {},
      ...(parsed?.quota ? { quota: parsed.quota } : {}),
    }
  } catch {
    return { done: {}, failed: {} }
  }
}

function saveState(state, stateFile = STATE_FILE) {
  mkdirSync(dirname(stateFile), { recursive: true })
  const tmp = `${stateFile}.tmp.${process.pid}`
  writeFileSync(tmp, JSON.stringify(state, null, 2) + '\n', { mode: 0o600 })
  renameSync(tmp, stateFile)
}

export function recordUsage(entry, usageFile = USAGE_FILE) {
  try {
    mkdirSync(dirname(usageFile), { recursive: true })
    appendFileSync(usageFile, JSON.stringify(entry) + '\n', { mode: 0o640 })
  } catch (err) {
    console.error(`[gd2-native] Failed to write usage log: ${err.message}`)
  }
}

function readModelRouting(secretsDir = SECRETS_DIR) {
  const p = join(secretsDir, 'assistant-models')
  if (existsSync(p)) {
    try { return JSON.parse(readFileSync(p, 'utf8')) } catch {}
  }
  return {
    primary: { connection: 'app_server', model: 'gpt-6.3-astra', effort: 'medium' },
    fallback: { connection: 'deepseek', model: 'deepseek-flash', effort: null },
  }
}

const modified = files => files.map(file => {
  try { return statSync(file, { throwIfNoEntry: false })?.mtimeMs } catch { return undefined }
}).join()

/** The GĐ2 of the first project. Its models and its switch are the ones of every project. */
export function options(env = process.env) {
  const settings = env.GD2_SETTINGS || SETTINGS, models = join(settings, MODELS)
  const secrets = env.GD2_SECRETS_DIR || SECRETS_DIR
  const connection = choice => choice && { connection: choice.model.includes(':') ? 'vendor' : 'app_server', ...choice }
  return {
    enabled: () => stageOn(join(settings, SWITCHES), 'legacy', 'gd2'),
    // Until the common models are saved once, this project keeps the ones of the Assistant.
    routing: () => {
      const { primary, fallback, shared } = stageModels(models, 'analysis')
      return shared ? { primary: connection(primary), fallback: connection(fallback), shared } : readModelRouting(secrets)
    },
    account: () => modified([env.CODEX_LOGIN || '/run/tg-gd2-codex/auth.json', models, join(secrets, 'assistant-models'), vendorsFolder(env)]),
  }
}

function readDeepSeekKey(secretsDir = SECRETS_DIR) {
  if (process.env.DEEPSEEK_API_KEY) return process.env.DEEPSEEK_API_KEY
  const p = join(secretsDir, 'model-key.json')
  if (!existsSync(p)) return ''
  try { return JSON.parse(readFileSync(p, 'utf8')).key || '' } catch { return '' }
}

function readGhToken(secretsDir = SECRETS_DIR) {
  if (process.env.GH_TOKEN) return process.env.GH_TOKEN
  const p = join(secretsDir, 'gh-token')
  return existsSync(p) ? readFileSync(p, 'utf8').trim() : ''
}

export function discoverTickets(root = TICKETS_ROOT) {
  const found = []
  for (const kind of ['bug', 'task', 'feedback']) {
    const dir = join(root, kind)
    if (!existsSync(dir)) continue
    for (const entry of readdirSync(dir).sort()) {
      const ticketDir = join(dir, entry)
      const taskFile = join(ticketDir, 'TASK.md')
      if (!existsSync(taskFile)) continue
      const task = parseTaskMd(readFileSync(taskFile, 'utf8'))
      if (!task) continue
      found.push({ key: `${kind}/${entry}`, ticketDir, task })
    }
  }
  return found
}

function buildPrompt(ticketDir, task, agentMd = AGENT_MD) {
  const guide = readFileSync(agentMd, 'utf8')
  const taskMd = readFileSync(join(ticketDir, 'TASK.md'), 'utf8')
  const reqPath = join(ticketDir, 'context', 'request.md')
  const reqMd = existsSync(reqPath) ? readFileSync(reqPath, 'utf8') : ''
  const msgPath = join(ticketDir, 'context', 'messages.md')
  const msgMd = existsSync(msgPath) ? readFileSync(msgPath, 'utf8') : ''
  const ownerPath = join(ticketDir, 'context', 'owner.md')
  const ownerMd = existsSync(ownerPath) ? readFileSync(ownerPath, 'utf8') : ''
  return [
    guide,
    '\n---\n# Ticket hiện tại',
    `- **Thư mục:** \`${ticketDir}\``,
    `- **Repo / Issue:** \`${task.repo}#${task.issueNumber}\` (${task.intent}, v${task.revision})`,
    '\n## TASK.md\n' + taskMd.trim(),
    reqMd ? '\n## context/request.md\n' + reqMd.trim() : '',
    msgMd ? '\n## context/messages.md\n' + msgMd.trim() : '',
    ownerMd ? '\n## context/owner.md\n' + ownerMd.trim() : '',
    '\nHãy thực hiện kiểm chứng và ghi kết quả cuối vào `' + join(ticketDir, 'RESULT.md') + '`.',
  ].join('\n')
}

function clipAtBoundary(text, max = 450) {
  const clean = String(text || '').trim()
  if (clean.length <= max) return clean
  const cut = clean.slice(0, max)
  const sent = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('! '), cut.lastIndexOf('? '))
  if (sent >= Math.floor(max * 0.35)) return cut.slice(0, sent + 1).trim()
  const semi = cut.lastIndexOf('; ')
  if (semi >= Math.floor(max * 0.35)) return cut.slice(0, semi).trim() + '.'
  const space = cut.lastIndexOf(' ')
  return (space > 40 ? cut.slice(0, space) : cut).replace(/[,;:\-–—]+$/, '').trim() + '…'
}

function extractResultSummary(ticketDir) {
  try {
    const p = join(ticketDir, 'RESULT.md')
    if (!existsSync(p)) return { verdict: null, summary: null }
    const raw = readFileSync(p, 'utf8')
    const vm = /Trạng thái GĐ2:\s*([^\r\n]+)/i.exec(raw)
    const verdict = vm ? vm[1].replace(/\*+/g, '').trim() : null
    const sec = /(?:^|\r?\n)#{1,4}\s*1\.\s*Tóm tắt\s*\r?\n([\s\S]*?)(?=\r?\n#{1,4}\s*2\.|\r?\n---|$)/i.exec(raw)
    const lines = (sec ? sec[1] : raw)
      .split(/\r?\n/)
      .map(l => l.trim())
      .filter(l => l && !/^#{1,6}\s/.test(l) && !/^[-*•]?\s*\*?\*?Trạng thái GĐ2\s*:?/i.test(l))
      .slice(0, 2)
      .map(l => clipAtBoundary(l, 450))
    const summary = lines.join('\n') || null
    return { verdict, summary }
  } catch {
    return { verdict: null, summary: null }
  }
}

function writeJsonAtomic(file, data) {
  try {
    mkdirSync(dirname(file), { recursive: true })
    const tmp = `${file}.tmp.${process.pid}`
    writeFileSync(tmp, JSON.stringify(data, null, 2) + '\n', { mode: 0o640 })
    renameSync(tmp, file)
  } catch {}
}

function writeProgress(ticketDir, snapshot, progressDir = PROGRESS_DIR) {
  writeJsonAtomic(join(ticketDir, 'logs', 'progress.json'), snapshot)
  if (progressDir && snapshot.issue_number) {
    writeJsonAtomic(join(progressDir, `ticket-${snapshot.issue_number}.json`), snapshot)
  }
}

export function createProgressTracker(item, startedAt, progressDir = PROGRESS_DIR, detail = 'Bắt đầu phiên GĐ2') {
  const { ticketDir, task } = item
  const state = {
    ticket_key: item.key,
    ticket_ref: `${task.repo}#${task.issueNumber}`,
    issue_number: task.issueNumber,
    intent: task.intent || null,
    revision: task.revision || null,
    ...(task.answers ? { answers: task.answers.length } : {}),
    status: 'running',
    stage: 'start',
    provider: null,
    model: null,
    started_at: Math.round(startedAt / 1000),
    updated_at: Math.round(startedAt / 1000),
    finished_at: null,
    turn: 0,
    tool_calls_count: 0,
    thinking_count: 0,
    last_action: 'start',
    last_detail: detail,
    evidence_count: 0,
    recent_steps: [],
    trace_steps: [],
    usage: { model_calls: 0, tokens_in: 0, cache_hit_tokens: 0, tokens_out: 0, reasoning_tokens: 0 },
    publish: null,
    verdict: null,
    result_summary: null,
    error: null,
  }
  const MAX_TRACE_STEPS = 150
  const flush = () => writeProgress(ticketDir, state, progressDir)
  const upsertTraceStep = step => {
    if (!step || typeof step !== 'object') return
    const idx = step.item_id ? state.trace_steps.findIndex(s => s.item_id === step.item_id) : -1
    if (idx >= 0) {
      state.trace_steps[idx] = { ...state.trace_steps[idx], ...step }
    } else {
      state.trace_steps.push({ ...step })
      if (state.trace_steps.length > MAX_TRACE_STEPS) {
        state.trace_steps = state.trace_steps.slice(-MAX_TRACE_STEPS)
      }
    }
  }
  const recordStep = (action, detail) => {
    const ts = Math.round(Date.now() / 1000)
    const label = String(action || 'step')
    const info = String(detail || '').slice(0, 160)
    const last = state.recent_steps.at(-1)
    if (!last || last.action !== label || last.detail !== info) {
      state.recent_steps.push({ ts, turn: state.turn, action: label, detail: info })
      if (state.recent_steps.length > 25) state.recent_steps = state.recent_steps.slice(-25)
    }
    state.updated_at = ts
    state.last_action = label
    state.last_detail = info
    flush()
  }
  flush()
  return {
    onAgentProgress(ev) {
      if (ev.stage) state.stage = ev.stage
      if (ev.provider && ev.provider !== state.provider) { state.provider = ev.provider; delete state.auth }
      if (ev.auth === 'login' || ev.auth === 'key') state.auth = ev.auth
      if (ev.model) state.model = ev.model
      if (ev.turn != null) state.turn = Number(ev.turn) || state.turn
      if (ev.tool_calls_count != null) state.tool_calls_count = Number(ev.tool_calls_count) || 0
      if (ev.thinking_count != null) state.thinking_count = Number(ev.thinking_count) || 0
      if (ev.evidence_count != null) state.evidence_count = Number(ev.evidence_count) || 0
      if (ev.usage) state.usage = { ...state.usage, ...ev.usage }
      if (ev.step) upsertTraceStep(ev.step)
      recordStep(ev.action, ev.detail)
    },
    setStage(stage, action, detail, extra = {}) {
      if (extra.provider && extra.provider !== state.provider) delete state.auth
      state.stage = stage
      Object.assign(state, extra)
      recordStep(action, detail)
    },
    finish(status, extra = {}) {
      const ts = Math.round(Date.now() / 1000)
      state.status = status
      state.finished_at = ts
      state.updated_at = ts
      Object.assign(state, extra)
      flush()
    },
  }
}

const two = n => String(n).padStart(2, '0')
function quotaText(resetAt, provider = 'codex') {
  const at = resetAt && new Date(resetAt)
  return `Hết hạn mức ${vendorName(provider)}${at ? `, dùng lại được từ ${two(at.getHours())}:${two(at.getMinutes())} ngày ${at.getDate()}/${at.getMonth() + 1}` : ''}. `
    + 'GĐ2 tự chạy lại khi có hạn mức hoặc khi bạn đổi tài khoản, đổi model.'
}
const showWaiting = (progress, { resetAt, provider }) => progress.finish('queued', { last_action: 'quota', last_detail: quotaText(resetAt, provider) })

/** Abort a running step, and check again at handoffs that could beat the next poll. */
export function watchCancellation(cancelled) {
  const controller = new AbortController()
  const poll = () => { if (cancelled?.()) controller.abort(new Error('cancelled')) }
  const timer = cancelled && setInterval(poll, 500)
  return {
    signal: cancelled ? controller.signal : undefined,
    guard() { poll(); controller.signal.throwIfAborted() },
    close() { clearInterval(timer) },
  }
}

export async function processTicket(item, opts = {}) {
  const watch = watchCancellation(opts.cancelled && (() => opts.cancelled(item)))
  try {
    watch.guard()
    return await runTicket(item, opts, watch)
  } finally { watch.close() }
}

async function runTicket(item, opts, { signal, guard }) {
  const { ticketDir, task } = item
  // Other projects check the ticket and prepare its source here.
  if (opts.beforeTicket) await opts.beforeTicket(item, signal)
  guard()
  const prompt = buildPrompt(ticketDir, task, opts.agentMd || AGENT_MD) + (item.extraPrompt || '')
  const routing = (typeof opts.routing === 'function' ? opts.routing() : opts.routing) || readModelRouting(opts.secretsDir || SECRETS_DIR)
  const ownerSession = opts.ownerSession ?? (existsSync(OWNER_SESSION) ? OWNER_SESSION : null)
  const staffSession = opts.staffSession ?? (existsSync(STAFF_SESSION) ? STAFF_SESSION : null)
  const proxyServer = opts.proxyServer ?? process.env.GD2_PROXY_SERVER ?? null

  const startedAt = Date.now()
  const progress = createProgressTracker(item, startedAt, opts.progressDir || PROGRESS_DIR)
  let runResult
  try {
    const flash = choice => {
      const model = choice?.model || 'deepseek-flash'
      return { provider: 'deepseek', model, stage: 'flash', run: () => runFlashAgent({
        ticketDir,
        prompt,
        apiBase: opts.flashApiBase || process.env.GD2_FLASH_API_BASE || 'https://api.deepseek.com/v1',
        apiKey: opts.flashApiKey ?? readDeepSeekKey(opts.secretsDir || SECRETS_DIR),
        model,
        ownerSession,
        staffSession,
        proxyServer,
        onProgress: ev => progress.onAgentProgress(ev),
      }) }
    }
    const codex = choice => {
      const chosen = choice.model || 'gpt-6.3-astra'
      return { ...splitModel(chosen), stage: 'codex', run: () => (opts.agent || runCodexAgent)({
        ticketDir,
        prompt,
        model: chosen,
        effort: choice.effort || 'medium',
        storageState: ownerSession,
        staffSession,
        proxyServer,
        codexBin: opts.codexBin,
        codexHome: opts.codexHome,
        signal,
        onProgress: ev => progress.onAgentProgress(ev),
      }) }
    }
    const vendor = choice => ({ ...splitModel(choice.model), stage: 'vendor', run: async () => {
      const root = opts.ticketsRoot || TICKETS_ROOT
      const done = await runAgent({
        ticketDir,
        prompt,
        model: choice.model,
        effort: choice.effort,
        storageState: ownerSession,
        staffSession,
        proxyServer,
        see: VENDOR_SEES,
        signal,
        codexBin: opts.vendorSandbox || VENDOR_SANDBOX,
        // The sandbox only takes a ticket folder below this root, and shows no other ticket.
        env: { GD2_TICKETS_ROOT: root, MICROBIG_DATA: root },
        onProgress: ev => progress.onAgentProgress(ev),
      })
      const result = join(ticketDir, 'RESULT.md')
      if (existsSync(result) && holdsSecret(readFileSync(result, 'utf8'))) throw new Error('RESULT.md có khóa hoặc token nên không đăng')
      return done
    } })
    // Both slots take any choice of Admin. DeepSeek Flash with the bot's own key runs its tools in this process, outside any sandbox.
    const use = choice => (choice?.connection === 'app_server' ? codex : choice?.connection === 'vendor' ? vendor : flash)(choice)
    const first = opts.forceFlash ? flash(routing.primary || routing.fallback) : use(routing.primary || routing.fallback)
    progress.setStage(first.stage, `start_${first.stage === 'flash' ? 'flash' : first.provider}`, `Khởi chạy ${first.model}`, { provider: first.provider, model: first.model })
    try {
      guard()
      runResult = await first.run()
    } catch (err) {
      guard()
      // Common models without a second one: the ticket waits or fails. Only the old setting had Flash as its default.
      const next = routing.shared && !routing.fallback ? null : use(routing.fallback)
      if (!next || first.stage === 'flash' || (next.provider === first.provider && next.model === first.model)) throw err
      const tailLines = err.output ? String(err.output).split('\n').map(l => l.trim()).filter(Boolean).slice(-2).join(' | ') : ''
      const detail = tailLines ? ` :: ${tailLines.slice(0, 220)}` : ''
      const name = vendorName(first.provider)
      console.error(`[gd2-native] ${name} failed (${err.message}${detail}), falling back to ${next.provider}:${next.model}`)
      progress.setStage(`fallback_${next.stage}`, 'fallback', `${name} lỗi (${err.message}) → chuyển sang ${next.model}`, { provider: next.provider, model: next.model })
      // What the first model left half done must not pass for the work of the second.
      for (const file of ['PLAN.json', 'RESULT.md']) rmSync(join(ticketDir, file), { force: true })
      if (item.taskSha) rmSync(join(ticketDir, 'plan-meta.json'), { force: true })
      try {
        guard()
        runResult = await next.run()
      } catch (second) {
        // Neither can work now. That is not the ticket's fault, so it waits for whichever is back first.
        if (!err.quota || !(second.quota || isLoginError(second.reason || second.message))) throw second
        throw second.quota && second.resetAt && !(err.resetAt <= second.resetAt && err.resetAt) ? second : err
      }
    }

    guard()
    if (opts.checkResult) await opts.checkResult(item)
    guard()
    let pub = { skipped: true, reason: 'no_publish' }
    if (!opts.skipPublish) {
      progress.setStage('publish', 'publish_github', 'Tải ảnh evidence và cập nhật GitHub Issue', { status: 'publishing' })
      pub = await publishTicketResult({
        signal, guard,
        receipt: item.taskSha,
        ticketDir,
        task,
        ghToken: (typeof opts.ghToken === 'function' ? opts.ghToken() : opts.ghToken) ?? readGhToken(opts.secretsDir || SECRETS_DIR),
        githubApiBase: opts.githubApiBase || process.env.GD2_GITHUB_API_BASE || 'https://api.github.com',
        provider: `${runResult.provider}:${runResult.model}`,
        ...(opts.evidenceNote ? { evidenceNote: opts.evidenceNote } : {}),
        ...(opts.requireUpload != null ? { requireUpload: opts.requireUpload } : {}),
      })
    }
    guard()
    const finishedAt = Date.now()
    const usage = runResult.usage || {}
    recordUsage({
      ts: Math.round(finishedAt / 1000),
      stage: 'gd2',
      phase: 'gd2_qa',
      ticket_key: item.key,
      ticket_ref: `${task.repo}#${task.issueNumber}`,
      intent: task.intent || null,
      revision: task.revision || null,
      provider: runResult.provider,
      auth: usage.auth,
      model: runResult.model,
      model_calls: Number(usage.model_calls || runResult.turns || 0),
      latency_ms: Math.max(0, finishedAt - startedAt),
      tokens_in: Number(usage.tokens_in || 0),
      cache_hit_tokens: Number(usage.cache_hit_tokens || 0),
      tokens_out: Number(usage.tokens_out || 0),
      reasoning_tokens: Number(usage.reasoning_tokens || 0),
      published: Boolean(pub && !pub.skipped),
    }, opts.usageFile || USAGE_FILE)
    const { verdict, summary } = extractResultSummary(ticketDir)
    const finalTrace = Array.isArray(runResult.trace_steps) && runResult.trace_steps.length
      ? runResult.trace_steps.slice(-150)
      : undefined
    progress.finish(pub && !pub.skipped ? 'published' : 'done', {
      stage: 'done',
      provider: runResult.provider,
      auth: usage.auth,
      model: runResult.model,
      ...(runResult.rounds ? { turn: runResult.rounds } : {}),
      ...(runResult.tool_calls_count != null ? { tool_calls_count: runResult.tool_calls_count } : {}),
      ...(runResult.thinking_count != null ? { thinking_count: runResult.thinking_count } : {}),
      ...(finalTrace ? { trace_steps: finalTrace } : {}),
      usage,
      publish: pub,
      ...(item.planProblem ? {plan_problem:item.planProblem} : {}),
      verdict,
      result_summary: summary,
      last_action: 'done',
      last_detail: verdict || (pub && !pub.skipped ? 'Đã đăng kết quả & ảnh lên GitHub' : 'Hoàn tất kiểm chứng'),
    })
    return { runResult, publish: pub }
  } catch (err) {
    if (signal?.aborted || opts.cancelled?.(item)) progress.finish('failed', { last_action: 'cancelled', last_detail: 'Đã dừng theo yêu cầu hủy ticket.' })
    else if (err.quota) showWaiting(progress, err)
    else progress.finish('failed', {
      stage: 'failed',
      error: err.message,
      last_action: 'error',
      last_detail: err.message,
    })
    throw err
  }
}

export async function sweepOnce(opts = {}) {
  const stateFile = opts.stateFile || STATE_FILE
  const maxAttempts = opts.maxAttempts ?? MAX_ATTEMPTS
  const retryBackoffMs = opts.retryBackoffMs ?? RETRY_BACKOFF_MS
  const state = loadState(stateFile)
  const list = () => { const found = discoverTickets(opts.ticketsRoot || TICKETS_ROOT); return opts.order ? opts.order(found) : found }
  const tried = new Set()
  let tickets = list()
  const account = () => opts.account?.() ?? ''
  let processed = 0
  while (tickets.length && (opts.enabled?.() ?? true)) {
    const item = tickets.shift()
    tried.add(item.key)
    if (opts.cancelled?.(item)) continue
    if (opts.revise) {
      try { opts.revise(item) } catch (err) { console.error(`[gd2-native] Skipped ${item.key}: ${err.message}`); continue }
    }
    if (state.done[item.key] === item.task.revSha) continue
    const prevFail = state.failed[item.key]
    if (prevFail && prevFail.revSha === item.task.revSha) {
      if (prevFail.attempts >= maxAttempts) continue
      if (Date.now() < (prevFail.nextRetryAt || 0)) continue
    }
    const used = account()
    // All tickets run on one account, so without quota none of them can start. Another account or model may have some.
    if (state.quota && state.quota.account === used && Date.now() < state.quota.nextTryAt) {
      if (state.quota.told[item.key] === item.task.revSha) continue
      showWaiting(createProgressTracker(item, Date.now(), opts.progressDir || PROGRESS_DIR), state.quota)
      state.quota.told[item.key] = item.task.revSha
      saveState(state, stateFile)
      continue
    }
    console.log(`[gd2-native] Processing ${item.key} (#${item.task.issueNumber} v${item.task.revision})`)
    try {
      const outcome = await processTicket(item, opts)
      state.done[item.key] = item.task.revSha
      delete state.failed[item.key]
      delete state.quota
      saveState(state, stateFile)
      processed++
      console.log(`[gd2-native] Done ${item.key}: provider=${outcome.runResult.provider} publish=${JSON.stringify(outcome.publish)}`)
    } catch (err) {
      if (opts.cancelled?.(item)) {
        // The installer pairs each Processing line with a terminal status before restarting an idle loop.
        console.log(`[gd2-native] Done ${item.key}: cancelled`)
      } else if (err.skipped) {
        state.done[item.key] = item.task.revSha
        delete state.failed[item.key]
        saveState(state, stateFile)
        console.log(`[gd2-native] Done ${item.key}: skipped (${err.code || err.message})`)
      } else if (err.quota) {
        // Not the ticket's fault: it keeps its attempts and starts again later.
        const now = Date.now(), wait = opts.quotaWaitMs ?? QUOTA_WAIT_MS
        const soon = err.resetAt > now + 60000 && err.resetAt < now + wait
        state.quota = { account: used, provider: err.provider, resetAt: err.resetAt, nextTryAt: soon ? err.resetAt + 30000 : now + wait,
          told: { [item.key]: item.task.revSha } }
        saveState(state, stateFile)
        console.error(`[gd2-native] Out of quota at ${item.key}, next try ${new Date(state.quota.nextTryAt).toISOString()}`)
        continue
      } else {
        const attempts = (prevFail && prevFail.revSha === item.task.revSha ? prevFail.attempts : 0) + 1
        state.failed[item.key] = {
          revSha: item.task.revSha,
          attempts,
          lastError: err.message,
          failedAt: new Date().toISOString(),
          nextRetryAt: attempts < maxAttempts ? Date.now() + retryBackoffMs : null,
        }
        saveState(state, stateFile)
        console.error(`[gd2-native] Error ${item.key} (attempt ${attempts}/${maxAttempts}): ${err.message}`)
      }
    }
    // A ticket takes minutes. Whoever was moved up meanwhile is next, not whoever stood there before.
    if (opts.order) tickets = list().filter(next => !tried.has(next.key))
  }
  return processed
}

export function backfillCodexProgress({ ticketsRoot = TICKETS_ROOT, progressDir = PROGRESS_DIR } = {}) {
  const updated = []
  for (const item of discoverTickets(ticketsRoot)) {
    const codexLog = join(item.ticketDir, 'logs', 'codex-native.log')
    if (!existsSync(codexLog)) continue
    const parsed = parseCodexLog(readFileSync(codexLog, 'utf8'))
    if (!parsed.steps.length) continue
    const progFile = join(progressDir, `ticket-${item.task.issueNumber}.json`)
    const localFile = join(item.ticketDir, 'logs', 'progress.json')
    let existing = {}
    for (const candidate of [progFile, localFile]) {
      if (existsSync(candidate)) {
        try { existing = JSON.parse(readFileSync(candidate, 'utf8')); break } catch {}
      }
    }
    const { verdict, summary } = extractResultSummary(item.ticketDir)
    const evDir = join(item.ticketDir, 'evidence')
    let evidenceCount = Number(existing.evidence_count || 0)
    if (existsSync(evDir)) {
      try {
        evidenceCount = Math.max(evidenceCount, readdirSync(evDir).filter(f => /\.(png|jpe?g|webp)$/i.test(f)).length)
      } catch {}
    }
    const merged = {
      ...existing,
      ticket_key: existing.ticket_key || item.key,
      ticket_ref: existing.ticket_ref || `${item.task.repo}#${item.task.issueNumber}`,
      issue_number: existing.issue_number || item.task.issueNumber,
      intent: existing.intent || item.task.intent || null,
      provider: existing.provider || 'codex',
      model: existing.model || 'gpt-6.3-astra',
      status: existing.status || 'published',
      stage: existing.stage || 'done',
      turn: parsed.round,
      tool_calls_count: parsed.tool_calls_count,
      thinking_count: parsed.thinking_count,
      evidence_count: evidenceCount,
      trace_steps: parsed.steps.slice(-150),
      usage: existing.usage?.tokens_in ? existing.usage : parsed.usage,
      verdict: existing.verdict || verdict,
      result_summary: existing.result_summary || summary,
    }
    writeProgress(item.ticketDir, merged, progressDir)
    updated.push({ issue: item.task.issueNumber, rounds: parsed.round, tools: parsed.tool_calls_count, thinking: parsed.thinking_count })
  }
  return updated
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  if (process.argv.includes('--backfill-progress')) {
    const res = backfillCodexProgress()
    console.log(`[gd2-native] Backfilled ${res.length} ticket progress traces:`, JSON.stringify(res))
    process.exit(0)
  }
  if (process.argv.includes('--seed-existing')) {
    const state = loadState()
    const tickets = discoverTickets()
    for (const item of tickets) {
      state.done[item.key] = item.task.revSha
      delete state.failed[item.key]
    }
    saveState(state)
    console.log(`[gd2-native] Seeded ${tickets.length} existing tickets into ${STATE_FILE}`)
    process.exit(0)
  }
  const opts = options()
  if (process.env.NEXORA_PLAN === '1') Object.assign(opts, (await import('./nexora.mjs')).planHooks())
  if (process.argv.includes('--once')) {
    await sweepOnce(opts)
    process.exit(0)
  }
  console.log(`[gd2-native] Python-free GD2 runner started (root=${TICKETS_ROOT}, poll=${POLL_MS}ms)`)
  for (;;) {
    await sweepOnce(opts)
    await new Promise(r => setTimeout(r, POLL_MS))
  }
}
