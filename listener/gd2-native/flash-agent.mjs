import { execFile } from 'node:child_process'
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { promisify } from 'node:util'
import { PlaywrightMcpClient, compactMcpTools } from './mcp-client.mjs'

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
    const emitProgress = (turnNum, action, detail = '') => {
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
          action,
          detail: String(detail || '').slice(0, 140),
          evidence_count: evidenceCount,
          usage: { ...usage },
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
      if (!calls.length) {
        if (msg.content && !existsSync(join(ticketDir, 'RESULT.md'))) {
          writeFileSync(join(ticketDir, 'RESULT.md'), msg.content.trim() + '\n', 'utf8')
          ctx.finished = true
        }
        break
      }

      const pendingImages = []
      for (const call of calls) {
        const fn = call.function?.name
        let parsed = {}
        try { parsed = JSON.parse(call.function?.arguments || '{}') } catch {}
        trace.push(`${turn}:${fn}`)
        const argHint = parsed.url || parsed.path || parsed.filename || parsed.element || parsed.command || parsed.role || ''
        emitProgress(turn + 1, fn, argHint)
        let outputText = ''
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
            outputText = truncateText(res.text || (res.isError ? 'MCP tool returned error' : 'ok'), 8000)
            for (const img of res.images) pendingImages.push(img)
          }
        } catch (err) {
          outputText = `Tool error (${fn}): ${err.message}`
        }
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
    return { provider: 'deepseek', model, turns: trace.length, trace, usage }
  } finally {
    await mcp.close()
  }
}
