import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runCodexAgent } from './codex-agent.mjs'
import { runFlashAgent } from './flash-agent.mjs'
import { parseTaskMd, publishTicketResult } from './publish.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const TICKETS_ROOT = process.env.GD2_TICKETS_ROOT || '/data/agentfleet/gd2'
const STATE_FILE = process.env.GD2_STATE_FILE || '/var/lib/tg-gd2/native-state.json'
const USAGE_FILE = process.env.GD2_USAGE_FILE || '/var/lib/tg-gd2/usage.jsonl'
const SECRETS_DIR = process.env.GD2_SECRETS_DIR || '/etc/tg-triage/secrets'
const AGENT_MD = process.env.GD2_AGENT_MD || join(HERE, 'AGENT.md')
const OWNER_SESSION = process.env.GD2_OWNER_SESSION || '/run/tg-gd2/native-owner.json'
const STAFF_SESSION = process.env.GD2_STAFF_SESSION || '/run/tg-gd2/native-staff.json'
const POLL_MS = Number(process.env.GD2_POLL_MS || 5000)
const MAX_ATTEMPTS = Number(process.env.GD2_MAX_ATTEMPTS || 2)
const RETRY_BACKOFF_MS = Number(process.env.GD2_RETRY_BACKOFF_MS || 60000)

function loadState(stateFile = STATE_FILE) {
  if (!existsSync(stateFile)) return { done: {}, failed: {} }
  try {
    const parsed = JSON.parse(readFileSync(stateFile, 'utf8'))
    return {
      done: parsed && typeof parsed.done === 'object' ? parsed.done : {},
      failed: parsed && typeof parsed.failed === 'object' ? parsed.failed : {},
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

function recordUsage(entry, usageFile = USAGE_FILE) {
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
  return [
    guide,
    '\n---\n# Ticket hiện tại',
    `- **Thư mục:** \`${ticketDir}\``,
    `- **Repo / Issue:** \`${task.repo}#${task.issueNumber}\` (${task.intent}, v${task.revision})`,
    '\n## TASK.md\n' + taskMd.trim(),
    reqMd ? '\n## context/request.md\n' + reqMd.trim() : '',
    '\nHãy thực hiện kiểm chứng và ghi kết quả cuối vào `' + join(ticketDir, 'RESULT.md') + '`.',
  ].join('\n')
}

export async function processTicket(item, opts = {}) {
  const { ticketDir, task } = item
  const prompt = buildPrompt(ticketDir, task, opts.agentMd || AGENT_MD)
  const routing = opts.routing || readModelRouting(opts.secretsDir || SECRETS_DIR)
  const ownerSession = opts.ownerSession ?? (existsSync(OWNER_SESSION) ? OWNER_SESSION : null)
  const staffSession = opts.staffSession ?? (existsSync(STAFF_SESSION) ? STAFF_SESSION : null)
  const proxyServer = opts.proxyServer ?? process.env.GD2_PROXY_SERVER ?? null

  const startedAt = Date.now()
  let runResult
  const primaryConn = routing.primary?.connection
  if (primaryConn === 'app_server' && !opts.forceFlash) {
    try {
      runResult = await runCodexAgent({
        ticketDir,
        prompt,
        model: routing.primary?.model || 'gpt-6.3-astra',
        effort: routing.primary?.effort || 'medium',
        storageState: ownerSession,
        staffSession,
        proxyServer,
        codexBin: opts.codexBin,
        codexHome: opts.codexHome,
      })
    } catch (err) {
      const tailLines = err.output ? String(err.output).split('\n').map(l => l.trim()).filter(Boolean).slice(-2).join(' | ') : ''
      const detail = tailLines ? ` :: ${tailLines.slice(0, 220)}` : ''
      console.error(`[gd2-native] Codex failed (${err.message}${detail}), falling back to DeepSeek Flash`)
      runResult = await runFlashAgent({
        ticketDir,
        prompt,
        apiBase: opts.flashApiBase || process.env.GD2_FLASH_API_BASE || 'https://api.deepseek.com/v1',
        apiKey: opts.flashApiKey ?? readDeepSeekKey(opts.secretsDir || SECRETS_DIR),
        model: routing.fallback?.model || 'deepseek-flash',
        ownerSession,
        staffSession,
        proxyServer,
      })
    }
  } else {
    runResult = await runFlashAgent({
      ticketDir,
      prompt,
      apiBase: opts.flashApiBase || process.env.GD2_FLASH_API_BASE || 'https://api.deepseek.com/v1',
      apiKey: opts.flashApiKey ?? readDeepSeekKey(opts.secretsDir || SECRETS_DIR),
      model: routing.primary?.model || routing.fallback?.model || 'deepseek-flash',
      ownerSession,
      staffSession,
      proxyServer,
    })
  }

  let pub = { skipped: true, reason: 'no_publish' }
  if (!opts.skipPublish) {
    pub = await publishTicketResult({
      ticketDir,
      task,
      ghToken: opts.ghToken ?? readGhToken(opts.secretsDir || SECRETS_DIR),
      githubApiBase: opts.githubApiBase || process.env.GD2_GITHUB_API_BASE || 'https://api.github.com',
      provider: `${runResult.provider}:${runResult.model}`,
    })
  }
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
    model: runResult.model,
    model_calls: Number(usage.model_calls || runResult.turns || 0),
    latency_ms: Math.max(0, finishedAt - startedAt),
    tokens_in: Number(usage.tokens_in || 0),
    cache_hit_tokens: Number(usage.cache_hit_tokens || 0),
    tokens_out: Number(usage.tokens_out || 0),
    reasoning_tokens: Number(usage.reasoning_tokens || 0),
    published: Boolean(pub && !pub.skipped),
  }, opts.usageFile || USAGE_FILE)
  return { runResult, publish: pub }
}

export async function sweepOnce(opts = {}) {
  const stateFile = opts.stateFile || STATE_FILE
  const maxAttempts = opts.maxAttempts ?? MAX_ATTEMPTS
  const retryBackoffMs = opts.retryBackoffMs ?? RETRY_BACKOFF_MS
  const state = loadState(stateFile)
  const tickets = discoverTickets(opts.ticketsRoot || TICKETS_ROOT)
  let processed = 0
  for (const item of tickets) {
    if (state.done[item.key] === item.task.revSha) continue
    const prevFail = state.failed[item.key]
    if (prevFail && prevFail.revSha === item.task.revSha) {
      if (prevFail.attempts >= maxAttempts) continue
      if (Date.now() < (prevFail.nextRetryAt || 0)) continue
    }
    console.log(`[gd2-native] Processing ${item.key} (#${item.task.issueNumber} v${item.task.revision})`)
    try {
      const outcome = await processTicket(item, opts)
      state.done[item.key] = item.task.revSha
      delete state.failed[item.key]
      saveState(state, stateFile)
      processed++
      console.log(`[gd2-native] Done ${item.key}: provider=${outcome.runResult.provider} publish=${JSON.stringify(outcome.publish)}`)
    } catch (err) {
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
  return processed
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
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
  if (process.argv.includes('--once')) {
    await sweepOnce()
    process.exit(0)
  }
  console.log(`[gd2-native] Python-free GD2 runner started (root=${TICKETS_ROOT}, poll=${POLL_MS}ms)`)
  for (;;) {
    await sweepOnce()
    await new Promise(r => setTimeout(r, POLL_MS))
  }
}
