import { execFile } from 'node:child_process'
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { promisify } from 'node:util'
import { PlaywrightMcpClient, compactMcpTools } from './mcp-client.mjs'
import { sanitizeArgs } from './codex-agent.mjs'

const execFileAsync = promisify(execFile)
const RECENT_MESSAGES_KEEP = Number(process.env.GD2_FLASH_KEEP_RECENT || 16)
const MAX_ACTIVE_SCREENSHOTS = Number(process.env.GD2_FLASH_KEEP_SCREENSHOTS || 2)
const COMPACT_TOOL_LIMIT = 500
const COMPACT_TOOL_HEAD = 350

const LOCAL_TOOLS = [
  {
    type: 'function',
    function: {
      name: 'read_file',
      description: 'Read UTF-8 text lines from a file (DOCS, Skills, source code, ticket files).',
      parameters: {
        type: 'object',
        properties: { path: { type: 'string' }, start_line: { type: 'integer' }, end_line: { type: 'integer' } },
        required: ['path'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'run_shell',
      description: 'Run a bash command in the ticket workspace (ls, rg, grep, git, curl, node, etc.).',
      parameters: { type: 'object', properties: { command: { type: 'string' } }, required: ['command'] },
    },
  },
  {
    type: 'function',
    function: {
      name: 'switch_browser_role',
      description: 'Restart Playwright MCP with the owner or staff QA session.',
      parameters: { type: 'object', properties: { role: { type: 'string', enum: ['owner', 'staff'] } }, required: ['role'] },
    },
  },
  {
    type: 'function',
    function: {
      name: 'write_result',
      description: 'Write the final Vietnamese QA report into RESULT.md and finish the ticket.',
      parameters: { type: 'object', properties: { markdown: { type: 'string' } }, required: ['markdown'] },
    },
  },
]

function truncateText(text, max = 8000) {
  if (!text || text.length <= max) return text || ''
  return text.slice(0, max) + `\n... [truncated ${text.length - max} chars]`
}

function firstLine(text, max = 160) {
  const s = String(text || '').replace(/\s+/g, ' ').trim()
  return s.length <= max ? s : s.slice(0, max - 1) + '…'
}

/**
 * Compact older tool outputs and drop stale viewport base64 screenshots from messages[]
 * while keeping system/initial prompt + Telegram images + recent turns 100% verbatim.
 */
export function compactMessages(messages, { keepRecent = RECENT_MESSAGES_KEEP, keepScreenshots = MAX_ACTIVE_SCREENSHOTS } = {}) {
  const cutoff = Math.max(2, messages.length - keepRecent)
  const screenshotIndices = []
  for (let i = 2; i < messages.length; i++) {
    const m = messages[i]
    if (m.role === 'user' && Array.isArray(m.content) && m.content.some(c => c.type === 'image_url')) {
      screenshotIndices.push(i)
    }
  }
  const staleScreens = new Set(screenshotIndices.slice(0, Math.max(0, screenshotIndices.length - keepScreenshots)))

  for (let i = 2; i < messages.length; i++) {
    const m = messages[i]
    if (staleScreens.has(i)) {
      messages[i] = { role: 'user', content: '[Earlier Playwright viewport screenshot already inspected]' }
      continue
    }
    if (i < cutoff && m.role === 'tool' && typeof m.content === 'string' && m.content.length > COMPACT_TOOL_LIMIT) {
      m.content = `${m.content.slice(0, COMPACT_TOOL_HEAD)}\n... [compacted from ${m.content.length} chars; re-run tool if needed]`
    }
  }
}

async function runLocalTool(name, args, ctx) {
  if (name === 'read_file') {
    const raw = readFileSync(resolve(ctx.ticketDir, args.path), 'utf8')
    const lines = raw.split('\n')
    const start = Math.max(1, Number(args.start_line) || 1)
    const end = Math.min(lines.length, Number(args.end_line) || start + 180)
    return truncateText(lines.slice(start - 1, end).map((l, i) => `${start + i}: ${l}`).join('\n'), 8000)
  }
  if (name === 'run_shell') {
    try {
      const { stdout, stderr } = await execFileAsync('/bin/bash', ['-lc', String(args.command)], {
        cwd: ctx.ticketDir,
        timeout: 30000,
        maxBuffer: 2 * 1024 * 1024,
        env: { ...process.env, GD2_TICKET_DIR: ctx.ticketDir },
      })
      return truncateText(`${stdout}${stderr ? '\nSTDERR:\n' + stderr : ''}`, 6000)
    } catch (err) {
      return truncateText(`exit=${err.code}\n${err.stdout || ''}\n${err.stderr || err.message}`, 4000)
    }
  }
  if (name === 'write_result') {
    writeFileSync(join(ctx.ticketDir, 'RESULT.md'), String(args.markdown || '').trim() + '\n', 'utf8')
    ctx.finished = true
    return 'RESULT.md written. Done.'
  }
  return `Unknown tool: ${name}`
}

export async function runFlashAgent({
  ticketDir,
  prompt,
  apiBase = 'https://api.deepseek.com/v1',
  apiKey,
  model = 'deepseek-flash',
  ownerSession,
  staffSession,
  proxyServer,
  maxTurns = Number(process.env.GD2_FLASH_MAX_TURNS || 0),
  timeoutMs = Number(process.env.GD2_FLASH_TIMEOUT_MS || 900000),
  onProgress = null,
}) {
  if (!apiKey) throw new Error('missing_deepseek_api_key')
  const evidenceDir = join(ticketDir, 'evidence')
  const logsDir = join(ticketDir, 'logs')
  mkdirSync(evidenceDir, { recursive: true })
  mkdirSync(logsDir, { recursive: true })

  let role = 'owner'
  let mcp = new PlaywrightMcpClient({ storageState: ownerSession, role: 'owner', outputDir: evidenceDir, proxyServer })
  await mcp.start()

  const trace = []
  const traceSteps = []
  let traceSeq = 0
  let toolCallsCount = 0
  let thinkingCount = 0
  const recordStep = (itemId, patch) => {
    const existing = itemId ? traceSteps.find(s => s.item_id === itemId) : null
    if (existing) {
      Object.assign(existing, patch)
      return existing
    }
    traceSeq += 1
    const entry = { seq: traceSeq, item_id: itemId || `flash_${traceSeq}`, ts: Math.round(Date.now() / 1000), ...patch }
    traceSteps.push(entry)
    if (entry.kind === 'tool') toolCallsCount += 1
    else if (entry.kind === 'thinking' || entry.kind === 'message') thinkingCount += 1
    return entry
  }
  const deadline = Date.now() + timeoutMs
  try {
    let tools = [...LOCAL_TOOLS, ...compactMcpTools(mcp.tools)]
    const userContent = [{ type: 'text', text: prompt }]
    const tgDir = join(ticketDir, 'context', 'telegram')
    if (existsSync(tgDir)) {
      for (const f of readdirSync(tgDir).filter(x => /\.(png|jpe?g|webp)$/i.test(x)).sort().slice(0, 4)) {
        const mime = f.toLowerCase().endsWith('.png') ? 'image/png' : 'image/jpeg'
        const b64 = readFileSync(join(tgDir, f)).toString('base64')
        userContent.push({ type: 'image_url', image_url: { url: `data:${mime};base64,${b64}` } })
      }
    }

    const messages = [
      { role: 'system', content: 'You are an autonomous GD2 QA Engineer and Code Analyst. Follow the Markdown guide, use local tools and native Playwright MCP tools freely, save evidence PNGs into evidence/, and call write_result to finish.' },
      { role: 'user', content: userContent },
    ]
    const ctx = { ticketDir, finished: false }
    const usage = {
      model_calls: 0,
      tokens_in: 0,
      cache_hit_tokens: 0,
      tokens_out: 0,
      reasoning_tokens: 0,
    }
    const addUsage = u => {
      if (!u || typeof u !== 'object') return
      usage.model_calls += 1
      usage.tokens_in += Number(u.prompt_tokens || 0)
      usage.cache_hit_tokens += Number(u.prompt_cache_hit_tokens || u.prompt_tokens_details?.cached_tokens || 0)
      usage.tokens_out += Number(u.completion_tokens || 0)
      usage.reasoning_tokens += Number(u.completion_tokens_details?.reasoning_tokens || 0)
    }
    const emitProgress = (turnNum, action, detail = '', step = null) => {
      if (typeof onProgress !== 'function') return
      try {
        let evidenceCount = 0
        try {
          evidenceCount = readdirSync(evidenceDir).filter(f => /\.(png|jpe?g|webp)$/i.test(f)).length
        } catch {}
        onProgress({
          stage: 'flash',
          provider: 'deepseek',
          model,
          turn: turnNum,
          tool_calls_count: toolCallsCount,
          thinking_count: thinkingCount,
          action,
          detail: String(detail || '').slice(0, 160),
          evidence_count: evidenceCount,
          usage: { ...usage },
          ...(step ? { step: { ...step } } : {}),
        })
      } catch {}
    }
    const wrapUpAt = deadline - Math.min(90000, Math.floor(timeoutMs * 0.15))

    for (let turn = 0; (maxTurns <= 0 || turn < maxTurns) && !ctx.finished && Date.now() < wrapUpAt; turn++) {
      emitProgress(turn + 1, 'thinking', `Gọi ${model} (lượt ${turn + 1})`)
      compactMessages(messages)
      const resp = await fetch(`${apiBase.replace(/\/$/, '')}/chat/completions`, {
        method: 'POST',
        headers: { 'content-type': 'application/json', authorization: `Bearer ${apiKey}` },
        body: JSON.stringify({ model, messages, tools, tool_choice: 'auto' }),
        signal: AbortSignal.timeout(120000),
      })
      if (!resp.ok) {
        const body = await resp.text().catch(() => '')
        throw new Error(`flash_http_${resp.status}: ${body.slice(0, 300)}`)
      }
      const data = await resp.json()
      addUsage(data.usage)
      const msg = data.choices?.[0]?.message
      if (!msg) throw new Error('flash_empty_choice')
      messages.push(msg)

      const calls = msg.tool_calls || []
      const roundNum = turn + 1
      if (typeof msg.reasoning_content === 'string' && msg.reasoning_content.trim()) {
        const text = truncateText(msg.reasoning_content.trim(), 1800)
        const step = recordStep(`flash_reason_${roundNum}`, {
          round: roundNum,
          kind: 'thinking',
          subtype: 'reasoning',
          tool: null,
          status: 'completed',
          summary: firstLine(text, 160),
          text,
        })
        emitProgress(roundNum, 'thinking', step.summary, step)
      }
      if (typeof msg.content === 'string' && msg.content.trim()) {
        const text = truncateText(msg.content.trim(), 1800)
        const step = recordStep(`flash_msg_${roundNum}`, {
          round: roundNum,
          kind: calls.length ? 'thinking' : 'message',
          subtype: 'agent_message',
          tool: null,
          status: 'completed',
          summary: firstLine(text, 160),
          text,
        })
        emitProgress(roundNum, calls.length ? 'agent_message' : 'message', step.summary, step)
      }
      if (!calls.length) {
        if (msg.content && !existsSync(join(ticketDir, 'RESULT.md'))) {
          writeFileSync(join(ticketDir, 'RESULT.md'), msg.content.trim() + '\n', 'utf8')
          ctx.finished = true
        }
        break
      }

      const pendingImages = []
      for (let callIdx = 0; callIdx < calls.length; callIdx++) {
        const call = calls[callIdx]
        const fn = call.function?.name
        let parsed = {}
        try { parsed = JSON.parse(call.function?.arguments || '{}') } catch {}
        trace.push(`${turn}:${fn}`)
        const argHint = firstLine(parsed.url || parsed.path || parsed.filename || parsed.element || parsed.command || parsed.role || '', 160)
        const itemId = call.id || `flash_tool_${roundNum}_${callIdx}`
        const startedTool = Date.now()
        const runningStep = recordStep(itemId, {
          round: roundNum,
          kind: 'tool',
          tool: fn,
          status: 'running',
          summary: argHint,
          args: sanitizeArgs(parsed),
          result: '',
          error: null,
        })
        emitProgress(roundNum, fn, argHint, runningStep)
        let outputText = ''
        let failed = false
        let errMsg = null
        try {
          if (fn === 'switch_browser_role') {
            role = parsed.role === 'staff' ? 'staff' : 'owner'
            await mcp.close()
            mcp = new PlaywrightMcpClient({ storageState: role === 'staff' ? staffSession : ownerSession, role, outputDir: evidenceDir, proxyServer })
            await mcp.start()
            tools = [...LOCAL_TOOLS, ...compactMcpTools(mcp.tools)]
            outputText = `Switched Playwright MCP to ${role} session (${mcp.tools.length} tools).`
          } else if (LOCAL_TOOLS.some(t => t.function.name === fn)) {
            outputText = await runLocalTool(fn, parsed, ctx)
          } else {
            const res = await mcp.callTool(fn, parsed)
            failed = Boolean(res.isError)
            outputText = truncateText(res.text || (res.isError ? 'MCP tool returned error' : 'ok'), 8000)
            if (failed) errMsg = firstLine(outputText, 240)
            for (const img of res.images) pendingImages.push(img)
          }
        } catch (err) {
          failed = true
          errMsg = firstLine(err.message, 240)
          outputText = `Tool error (${fn}): ${err.message}`
        }
        const doneStep = recordStep(itemId, {
          status: failed ? 'failed' : 'completed',
          result: truncateText(outputText, 1400),
          error: errMsg,
          duration_ms: Math.max(0, Date.now() - startedTool),
        })
        emitProgress(roundNum, fn, argHint, doneStep)
        messages.push({ role: 'tool', tool_call_id: call.id, content: outputText || 'ok' })
      }

      if (pendingImages.length) {
        const last = pendingImages.at(-1)
        messages.push({
          role: 'user',
          content: [
            { type: 'text', text: 'Latest Playwright MCP viewport screenshot:' },
            { type: 'image_url', image_url: { url: `data:${last.mimeType};base64,${last.data}` } },
          ],
        })
      }
    }

    if (!ctx.finished && !existsSync(join(ticketDir, 'RESULT.md'))) {
      emitProgress(usage.model_calls + 1, 'wrapup', 'Tổng hợp kết quả vào RESULT.md')
      compactMessages(messages)
      const writeOnlyTool = LOCAL_TOOLS.filter(t => t.function.name === 'write_result')
      messages.push({
        role: 'user',
        content: 'Đã gần hết thời gian xử lý. Hãy tổng hợp ngay toàn bộ kết quả kiểm chứng, đối chiếu mã nguồn/DOCS và bằng chứng đã thu thập vào công cụ write_result để ghi RESULT.md.',
      })
      const resp = await fetch(`${apiBase.replace(/\/$/, '')}/chat/completions`, {
        method: 'POST',
        headers: { 'content-type': 'application/json', authorization: `Bearer ${apiKey}` },
        body: JSON.stringify({ model, messages, tools: writeOnlyTool, tool_choice: { type: 'function', function: { name: 'write_result' } } }),
        signal: AbortSignal.timeout(90000),
      })
      if (resp.ok) {
        const data = await resp.json()
        addUsage(data.usage)
        const msg = data.choices?.[0]?.message
        const call = msg?.tool_calls?.find(c => c.function?.name === 'write_result')
        if (call) {
          let parsed = {}
          try { parsed = JSON.parse(call.function?.arguments || '{}') } catch {}
          trace.push('wrapup:write_result')
          await runLocalTool('write_result', parsed, ctx)
        } else if (msg?.content) {
          writeFileSync(join(ticketDir, 'RESULT.md'), msg.content.trim() + '\n', 'utf8')
          ctx.finished = true
          trace.push('wrapup:text')
        }
      }
    }

    writeFileSync(join(logsDir, 'flash-native.log'), `turns=${trace.length}\ntrace=${trace.join(', ')}\nusage=${JSON.stringify(usage)}\nfinished=${ctx.finished}\n`)
    return {
      provider: 'deepseek',
      model,
      turns: trace.length,
      rounds: Math.max(1, usage.model_calls),
      tool_calls_count: toolCallsCount,
      thinking_count: thinkingCount,
      trace,
      trace_steps: traceSteps,
      usage,
    }
  } finally {
    await mcp.close()
  }
}
