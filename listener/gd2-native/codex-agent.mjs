import { spawn } from 'node:child_process'
import { existsSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { buildMcpArgs, prepareStorageState } from './mcp-client.mjs'

const DEFAULT_CODEX = process.env.GD2_CODEX_BIN || '/opt/codex-app/node_modules/.bin/codex'
export const DEFAULT_NODE = process.env.GD2_NODE || '/opt/agentfleet/gd2/node'
export const DEFAULT_BROWSERS = process.env.PLAYWRIGHT_BROWSERS_PATH || '/opt/agentfleet/gd2/browsers'

/** "claude:claude-opus-5-6" is a model of the vendor "claude". A name without a prefix is Codex's. */
export function splitModel(name) {
  const [, provider, model] = /^([a-z][a-z0-9-]{0,30}):(.+)$/.exec(name || '') || [null, 'codex', name]
  return { provider, model }
}

export const vendorName = provider => provider.replace(/(^|-)(\w)/g, (_, dash, first) => (dash && ' ') + first.toUpperCase())

/** A CLI's own words for an account that has nothing left: Codex (UsageLimitReachedError in its source), Claude, Gemini, OpenAI style APIs. */
export function isQuotaError(text) {
  return /usage limit|rate.?limit|quota (?:exceeded|reached)|exceeded .{0,30}quota|insufficient.{0,3}(?:quota|balance|credit)|out of credits|spend (?:limit|cap)|too many requests|hit your .{0,40}(?:limit|budget)|credit balance|resource.{0,10}exhausted|\b429\b/i.test(text || '')
}

/** ... and for a key or a sign-in the service does not take. */
export const isLoginError = text => /\b401\b|unauthori[sz]ed|authenticat|invalid.{0,20}(?:api.?key|token|credential)|incorrect api key|api.?key not valid|not (?:logged|signed) in|\/login\b/i.test(text || '')

/** When the quota is back, in ms. Codex: "try again at 9:05 PM" is today, "at Dec 25th, 2026 3:05 PM" is later. Antigravity: "Resets in 5h10m26s". */
export function quotaReset(text, now = new Date()) {
  const left = /resets in (?=\d)(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?/i.exec(text || '')
  if (left) return now.getTime() + left.slice(1).reduce((sum, part) => sum * 60 + Number(part || 0), 0) * 1000
  const said = /try again at (?:([A-Z][a-z]{2} \d{1,2})[a-z]{2}(, \d{4}) )?(\d{1,2}:\d{2} [AP]M)/.exec(text || '')
  return said && Date.parse(`${said[1] ? said[1] + said[2] : now.toDateString()} ${said[3]}`) || null
}

function clipText(value, max = 1400) {
  const s = String(value ?? '').trim()
  if (!s) return ''
  if (s.length <= max) return s
  return s.slice(0, max) + `\n… [cắt bớt ${s.length - max} ký tự]`
}

function firstLine(value, max = 160) {
  const s = String(value ?? '').replace(/\s+/g, ' ').trim()
  if (!s) return ''
  return s.length <= max ? s : s.slice(0, max - 1) + '…'
}

export function sanitizeArgs(value, maxStr = 600, maxKeys = 20) {
  if (value == null) return null
  if (typeof value === 'string') return clipText(value, maxStr)
  if (typeof value !== 'object') return value
  if (Array.isArray(value)) return value.slice(0, 12).map(v => sanitizeArgs(v, 300, 10))
  const out = {}
  const entries = Object.entries(value).slice(0, maxKeys)
  for (const [k, v] of entries) {
    if (typeof v === 'string') out[k] = clipText(v, maxStr)
    else if (v && typeof v === 'object') out[k] = sanitizeArgs(v, 300, 10)
    else out[k] = v
  }
  return out
}

function cleanShellHint(cmd) {
  let s = String(cmd || '').trim()
  s = s.replace(/^(?:\/usr)?\/bin\/(?:ba)?sh\s+-[a-z]*c\s+/i, '').trim()
  if ((s.startsWith("'") && s.endsWith("'")) || (s.startsWith('"') && s.endsWith('"'))) {
    s = s.slice(1, -1).trim()
  }
  return firstLine(s, 160)
}

function extractMcpResultText(result, error) {
  if (error) {
    if (typeof error === 'string') return clipText(error, 1200)
    return clipText(error.message || JSON.stringify(error), 1200)
  }
  if (result == null) return ''
  if (typeof result === 'string') return clipText(result, 1400)
  if (Array.isArray(result.content)) {
    const parts = []
    for (const block of result.content) {
      if (!block || typeof block !== 'object') continue
      if (block.type === 'text' && block.text) parts.push(String(block.text))
      else if (block.type === 'image') parts.push(`[Ảnh ${block.mimeType || 'image'}]`)
      else if (block.text) parts.push(String(block.text))
    }
    if (parts.length) return clipText(parts.join('\n'), 1400)
  }
  if (result.structured_content != null) {
    try { return clipText(JSON.stringify(result.structured_content, null, 2), 1400) } catch {}
  }
  try { return clipText(JSON.stringify(result), 1400) } catch { return '' }
}

function extractReasoningText(item) {
  const parts = []
  for (const key of ['summary', 'content', 'text']) {
    const val = item?.[key]
    if (typeof val === 'string' && val.trim()) parts.push(val.trim())
    else if (Array.isArray(val)) {
      for (const entry of val) {
        if (typeof entry === 'string' && entry.trim()) parts.push(entry.trim())
        else if (entry && typeof entry === 'object') {
          const txt = entry.text || entry.summary
          if (typeof txt === 'string' && txt.trim()) parts.push(txt.trim())
        }
      }
    }
  }
  return clipText([...new Set(parts)].join('\n'), 1800)
}

function toolSummaryFromArgs(tool, args) {
  if (!args || typeof args !== 'object') return ''
  const candidate = args.url || args.filename || args.path || args.element || args.ref
    || args.text || args.key || args.command || args.query || args.role || ''
  if (candidate) return firstLine(candidate, 160)
  try {
    const raw = JSON.stringify(args)
    return raw && raw !== '{}' ? firstLine(raw, 140) : ''
  } catch {
    return ''
  }
}

export function createCodexTraceParser({ now = () => Date.now() } = {}) {
  let round = 1
  let sawToolInRound = false
  let seq = 0
  let failure = '', resetAt = null
  const steps = []
  const byId = new Map()
  const startedAtById = new Map()
  const usage = { model_calls: 0, tokens_in: 0, cache_hit_tokens: 0, tokens_out: 0, reasoning_tokens: 0 }

  const upsertStep = (itemId, patch) => {
    const existing = itemId ? byId.get(itemId) : null
    if (existing) {
      Object.assign(existing, patch)
      return existing
    }
    seq += 1
    const entry = { seq, item_id: itemId || `step_${seq}`, ts: Math.round(now() / 1000), ...patch }
    steps.push(entry)
    if (itemId) byId.set(itemId, entry)
    return entry
  }

  const countStats = () => {
    let toolCalls = 0
    let thinking = 0
    for (const s of steps) {
      if (s.kind === 'tool') toolCalls += 1
      else if (s.kind === 'thinking' || s.kind === 'message') thinking += 1
    }
    return { round, tool_calls_count: toolCalls, thinking_count: thinking }
  }

  const feedEvent = ev => {
    if (!ev || typeof ev !== 'object') return null
    if (ev.type === 'turn.started') {
      return { action: 'thinking', detail: `Codex vòng ${round}`, ...countStats(), usage: { ...usage } }
    }
    if (ev.type === 'turn.completed' && ev.usage) {
      const u = ev.usage
      usage.model_calls += 1
      usage.tokens_in += Number(u.input_tokens || u.prompt_tokens || 0)
      usage.cache_hit_tokens += Number(u.cached_input_tokens || u.input_tokens_details?.cached_tokens || 0)
      usage.tokens_out += Number(u.output_tokens || u.completion_tokens || 0)
      usage.reasoning_tokens += Number(u.reasoning_output_tokens || u.output_tokens_details?.reasoning_tokens || 0)
      return { action: 'turn_completed', detail: `Hoàn tất (${round} vòng)`, ...countStats(), usage: { ...usage } }
    }
    if (ev.type === 'error' || ev.type === 'turn.failed') {
      failure = String(ev.message || ev.error?.message || failure)
      resetAt = ev.error?.reset_at || resetAt
    }
    if (ev.type !== 'item.started' && ev.type !== 'item.completed') return null
    const item = ev.item || {}
    const itemType = item.type || 'step'
    const itemId = item.id || null
    const isStart = ev.type === 'item.started'

    if (itemType === 'reasoning' || itemType === 'agent_message') {
      if (isStart) return null
      const text = itemType === 'reasoning' ? extractReasoningText(item) : clipText(item.text || '', 1800)
      if (!text) return null
      if (sawToolInRound) {
        round += 1
        sawToolInRound = false
      }
      const step = upsertStep(itemId, {
        round,
        kind: 'thinking',
        subtype: itemType,
        tool: null,
        status: 'completed',
        summary: firstLine(text, 160),
        text,
      })
      return { action: itemType === 'reasoning' ? 'thinking' : 'agent_message', detail: step.summary, step, ...countStats(), usage: { ...usage } }
    }

    if (itemType === 'mcp_tool_call') {
      const existing = itemId ? byId.get(itemId) : null
      const stepRound = existing ? existing.round : round
      sawToolInRound = true
      if (isStart && itemId) startedAtById.set(itemId, item.started_at || now())
      const fullTool = item.server && item.tool ? `${item.server}.${item.tool}` : (item.tool || item.name || 'mcp_tool')
      const args = sanitizeArgs(item.arguments)
      const errText = item.error ? extractMcpResultText(null, item.error) : null
      const status = isStart ? 'running' : (errText || item.status === 'failed' ? 'failed' : 'completed')
      const durationMs = !isStart && itemId && startedAtById.has(itemId) ? Math.max(0, now() - startedAtById.get(itemId)) : undefined
      const step = upsertStep(itemId, {
        round: stepRound,
        kind: 'tool',
        tool: fullTool,
        status,
        summary: toolSummaryFromArgs(fullTool, args),
        args,
        result: isStart ? '' : extractMcpResultText(item.result, null),
        error: errText || null,
        ...(durationMs != null ? { duration_ms: durationMs } : {}),
      })
      return { action: fullTool, detail: step.summary, step, ...countStats(), usage: { ...usage } }
    }

    if (itemType === 'command_execution') {
      const existing = itemId ? byId.get(itemId) : null
      const stepRound = existing ? existing.round : round
      sawToolInRound = true
      if (isStart && itemId) startedAtById.set(itemId, item.started_at || now())
      const cmd = String(item.command || '')
      const exitCode = item.exit_code != null ? Number(item.exit_code) : null
      const status = isStart ? 'running' : (item.status === 'failed' || (exitCode != null && exitCode !== 0) ? 'failed' : 'completed')
      const durationMs = !isStart && itemId && startedAtById.has(itemId) ? Math.max(0, now() - startedAtById.get(itemId)) : undefined
      const step = upsertStep(itemId, {
        round: stepRound,
        kind: 'tool',
        tool: 'shell',
        status,
        summary: cleanShellHint(cmd),
        args: { command: clipText(cmd, 800) },
        result: isStart ? '' : clipText(item.aggregated_output || '', 1400),
        exit_code: exitCode,
        error: status === 'failed' && exitCode != null ? `exit ${exitCode}` : null,
        ...(durationMs != null ? { duration_ms: durationMs } : {}),
      })
      return { action: 'shell', detail: step.summary, step, ...countStats(), usage: { ...usage } }
    }

    // Other Codex tool items (file_change, web_search, etc.)
    const existing = itemId ? byId.get(itemId) : null
    const stepRound = existing ? existing.round : round
    sawToolInRound = true
    if (isStart && itemId) startedAtById.set(itemId, item.started_at || now())
    const toolName = item.tool || item.name || itemType
    const args = sanitizeArgs(item.arguments || item.changes || item.query || null)
    const status = isStart ? 'running' : (item.error || item.status === 'failed' ? 'failed' : 'completed')
    const durationMs = !isStart && itemId && startedAtById.has(itemId) ? Math.max(0, now() - startedAtById.get(itemId)) : undefined
    const step = upsertStep(itemId, {
      round: stepRound,
      kind: 'tool',
      tool: toolName,
      status,
      summary: toolSummaryFromArgs(toolName, typeof args === 'object' ? args : { value: args }) || firstLine(item.text || '', 140),
      args,
      result: isStart ? '' : clipText(item.output || item.text || '', 1200),
      error: item.error ? firstLine(String(item.error), 300) : null,
      ...(durationMs != null ? { duration_ms: durationMs } : {}),
    })
    return { action: toolName, detail: step.summary, step, ...countStats(), usage: { ...usage } }
  }

  const feedLine = raw => {
    const line = String(raw || '').trim()
    if (!line.startsWith('{') || !line.endsWith('}')) return null
    try {
      return feedEvent(JSON.parse(line))
    } catch {
      return null
    }
  }

  const finalize = () => {
    const last = steps.at(-1)
    if (last && last.kind === 'thinking' && last.subtype === 'agent_message' && steps.length > 1) {
      last.kind = 'message'
    }
    return { ...countStats(), steps, failure, resetAt, usage: { ...usage } }
  }

  return { feedLine, feedEvent, finalize, getSteps: () => steps, getSummary: countStats }
}

export function parseCodexLog(text) {
  const parser = createCodexTraceParser()
  for (const line of String(text || '').split(/\r?\n/)) {
    parser.feedLine(line)
  }
  const result = parser.finalize()
  if (!result.usage.model_calls) {
    result.usage = parseCodexUsage(text)
  }
  return result
}

export function parseCodexUsage(text) {
  const usage = { model_calls: 0, tokens_in: 0, cache_hit_tokens: 0, tokens_out: 0, reasoning_tokens: 0 }
  if (!text) return usage
  let matchedJson = false
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim()
    if (!line.startsWith('{') || !line.endsWith('}')) continue
    try {
      const ev = JSON.parse(line)
      const u = ev?.usage || ev?.response?.usage
      if (!u || typeof u !== 'object') continue
      if (ev.type === 'turn.completed' || ev.type === 'response.completed' || u.input_tokens != null || u.output_tokens != null) {
        matchedJson = true
        usage.model_calls += 1
        usage.tokens_in += Number(u.input_tokens || u.prompt_tokens || 0)
        usage.cache_hit_tokens += Number(u.cached_input_tokens || u.input_tokens_details?.cached_tokens || u.prompt_tokens_details?.cached_tokens || 0)
        usage.tokens_out += Number(u.output_tokens || u.completion_tokens || 0)
        usage.reasoning_tokens += Number(u.reasoning_output_tokens || u.output_tokens_details?.reasoning_tokens || 0)
      }
    } catch {}
  }
  if (matchedJson) return usage

  let matchedDetailed = false
  for (const m of text.matchAll(/input_tokens["':=\s]+([0-9,]+)[\s\S]{0,120}?output_tokens["':=\s]+([0-9,]+)/gi)) {
    matchedDetailed = true
    usage.model_calls += 1
    usage.tokens_in += Number(m[1].replace(/,/g, '')) || 0
    usage.tokens_out += Number(m[2].replace(/,/g, '')) || 0
  }
  for (const m of text.matchAll(/cached_input_tokens["':=\s]+([0-9,]+)/gi)) {
    usage.cache_hit_tokens += Number(m[1].replace(/,/g, '')) || 0
  }
  if (!matchedDetailed) {
    const m = /tokens used\s*[\r\n]+\s*([0-9,]+)/i.exec(text)
    if (m) {
      usage.model_calls = 1
      usage.tokens_in = Number(m[1].replace(/,/g, '')) || 0
    }
  }
  return usage
}

export function listTelegramImages(ticketDir) {
  const dir = join(ticketDir, 'context', 'telegram')
  if (!existsSync(dir)) return []
  return readdirSync(dir)
    .filter(f => /\.(png|jpe?g|webp)$/i.test(f))
    .sort()
    .slice(0, 4)
    .map(f => join(dir, f))
}

/**
 * Start an Agent CLI, follow its events and judge its end. `translate` is for the other vendors: it turns one line
 * of theirs into Codex events, so progress, trace and Admin are the same for all of them.
 */
export async function runCli({ bin, args, input, env = {}, ticketDir, provider = 'codex', model, timeoutMs, onProgress, signal, translate }) {
  const evidenceDir = join(ticketDir, 'evidence')
  const logsDir = join(ticketDir, 'logs')
  mkdirSync(evidenceDir, { recursive: true })
  mkdirSync(logsDir, { recursive: true })
  return new Promise((resolve, reject) => {
    const child = spawn(bin, args, {
      cwd: ticketDir,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, ...env, GD2_TICKET_DIR: ticketDir, PLAYWRIGHT_BROWSERS_PATH: DEFAULT_BROWSERS },
    })
    let stdout = '', stderr = '', lineBuf = ''
    const parser = createCodexTraceParser()
    const feed = raw => {
      const events = translate?.(raw)
      for (const parsed of events ? events.map(parser.feedEvent) : [parser.feedLine(raw)]) {
        if (parsed) emit(parsed.action, parsed.detail, parsed)
      }
      if (events?.some(event => event.stop)) child.kill('SIGTERM') // it failed and would only wait
    }
    const emit = (action, detail = '', extra = {}) => {
      if (typeof onProgress !== 'function') return
      try {
        let evidenceCount = 0
        try {
          evidenceCount = readdirSync(evidenceDir).filter(f => /\.(png|jpe?g|webp)$/i.test(f)).length
        } catch {}
        const stats = parser.getSummary()
        onProgress({
          stage: 'codex',
          provider,
          model,
          turn: extra.round || stats.round || 1,
          tool_calls_count: extra.tool_calls_count ?? stats.tool_calls_count,
          thinking_count: extra.thinking_count ?? stats.thinking_count,
          action,
          detail: String(detail || '').slice(0, 160),
          evidence_count: evidenceCount,
          ...(extra.usage ? { usage: { ...extra.usage } } : {}),
          ...(extra.step ? { step: { ...extra.step } } : {}),
        })
      } catch {}
    }
    emit(`${provider}_start`, `Khởi chạy ${model}`)
    const timer = setTimeout(() => {
      child.kill('SIGTERM')
      reject(new Error(`${provider}_timeout`))
    }, timeoutMs)
    signal?.addEventListener('abort', () => {
      clearTimeout(timer)
      child.kill('SIGTERM')
      reject(new Error('cancelled'))
    }, { once: true })
    child.stdout.on('data', d => {
      const chunk = d.toString('utf8')
      stdout += chunk
      lineBuf += chunk
      const lines = lineBuf.split(/\r?\n/)
      lineBuf = lines.pop() || ''
      for (const raw of lines) feed(raw)
    })
    child.stderr.on('data', d => { stderr += d.toString('utf8') })
    child.on('error', err => { clearTimeout(timer); reject(err) })
    child.on('close', code => {
      clearTimeout(timer)
      if (lineBuf.trim()) feed(lineBuf)
      const trace = parser.finalize()
      // The other vendors repeat every picture they look at in their events.
      const kept = translate ? stdout.replace(/[A-Za-z0-9+/=]{4000,}/g, '…') : stdout
      // After a timeout, a cancel or a failed start the caller may already have removed the folder.
      try { writeFileSync(join(logsDir, `${provider}-native.log`), `exit=${code}\n--- STDOUT ---\n${kept}\n--- STDERR ---\n${stderr}\n`) } catch {}
      const combined = `${stdout}\n${stderr}`
      if (code !== 0 || (translate && trace.failure)) {
        // Only what the CLI reports as its own error: a page or a command may print the same words.
        const failure = trace.failure || (translate ? firstLine(stderr, 600) : '')
        const quota = isQuotaError(failure)
        const err = new Error(quota ? 'rate_limited' : translate && failure ? `${vendorName(provider)}: ${firstLine(failure, 200)}` : `${provider}_exit_${code}`)
        if (translate && !quota) err.reason = err.message
        err.quota = quota
        err.provider = provider
        err.resetAt = quota ? trace.resetAt || quotaReset(failure) : null
        err.output = combined.slice(-2000)
        reject(err)
        return
      }
      resolve({
        provider,
        model,
        stdout,
        stderr,
        usage: translate ? trace.usage : parseCodexUsage(combined),
        rounds: trace.round,
        tool_calls_count: trace.tool_calls_count,
        thinking_count: trace.thinking_count,
        trace_steps: trace.steps,
      })
    })
    child.stdin.on('error', () => {})
    child.stdin.write(input)
    child.stdin.end()
  })
}

export async function runCodexAgent({
  ticketDir,
  prompt,
  model = 'gpt-6.3-astra',
  effort = 'medium',
  storageState,
  staffSession,
  role = 'owner',
  proxyServer,
  codexBin = DEFAULT_CODEX,
  codexHome = process.env.CODEX_HOME || '/var/lib/tg-gd2/codex-home',
  timeoutMs = 900000,
  onProgress = null,
  signal = null,
}) {
  const evidenceDir = join(ticketDir, 'evidence')
  const ownerPrep = prepareStorageState(storageState, role)
  const staffPrep = staffSession ? prepareStorageState(staffSession, 'staff') : { path: null, cleanup: () => {} }
  const mcpArgs = buildMcpArgs({ storageState: ownerPrep.path, outputDir: evidenceDir, proxyServer })
  const images = listTelegramImages(ticketDir)

  const cliArgs = [
    'exec',
    '--json',
    '--skip-git-repo-check',
    '--dangerously-bypass-approvals-and-sandbox',
    '-m', model,
    '-c', `mcp_servers.playwright.command=${JSON.stringify(DEFAULT_NODE)}`,
    '-c', `mcp_servers.playwright.args=${JSON.stringify(mcpArgs)}`,
    '-c', `mcp_servers.playwright.env.PLAYWRIGHT_BROWSERS_PATH=${JSON.stringify(DEFAULT_BROWSERS)}`,
    '-C', ticketDir,
  ]
  if (staffPrep.path) {
    const staffArgs = buildMcpArgs({ storageState: staffPrep.path, outputDir: evidenceDir, proxyServer })
    cliArgs.push(
      '-c', `mcp_servers.playwright_staff.command=${JSON.stringify(DEFAULT_NODE)}`,
      '-c', `mcp_servers.playwright_staff.args=${JSON.stringify(staffArgs)}`,
      '-c', `mcp_servers.playwright_staff.env.PLAYWRIGHT_BROWSERS_PATH=${JSON.stringify(DEFAULT_BROWSERS)}`,
    )
  }
  if (effort) cliArgs.push('-c', `model_reasoning_effort=${JSON.stringify(effort)}`)
  for (const img of images) cliArgs.push('-i', img)
  cliArgs.push('-')

  try {
    return await runCli({ bin: codexBin, args: cliArgs, input: prompt, env: { CODEX_HOME: codexHome }, ticketDir, model, timeoutMs, onProgress, signal })
  } finally {
    ownerPrep.cleanup()
    staffPrep.cleanup()
  }
}
