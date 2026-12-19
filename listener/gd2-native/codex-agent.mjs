import { spawn } from 'node:child_process'
import { existsSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { buildMcpArgs, prepareStorageState } from './mcp-client.mjs'

const DEFAULT_CODEX = process.env.GD2_CODEX_BIN || '/opt/codex-app/node_modules/.bin/codex'
const DEFAULT_NODE = process.env.GD2_NODE || '/opt/agentfleet/gd2/node'
const DEFAULT_BROWSERS = process.env.PLAYWRIGHT_BROWSERS_PATH || '/opt/agentfleet/gd2/browsers'

export function isQuotaError(text) {
  return /rate.?limit|usage.?limit|weekly.?limit|quota|out of credits|too many requests|429|limit reached/i.test(text || '')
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

function listTelegramImages(ticketDir) {
  const dir = join(ticketDir, 'context', 'telegram')
  if (!existsSync(dir)) return []
  return readdirSync(dir)
    .filter(f => /\.(png|jpe?g|webp)$/i.test(f))
    .sort()
    .slice(0, 4)
    .map(f => join(dir, f))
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
}) {
  const evidenceDir = join(ticketDir, 'evidence')
  const logsDir = join(ticketDir, 'logs')
  mkdirSync(evidenceDir, { recursive: true })
  mkdirSync(logsDir, { recursive: true })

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
    return await new Promise((resolve, reject) => {
      const child = spawn(codexBin, cliArgs, {
        cwd: ticketDir,
        stdio: ['pipe', 'pipe', 'pipe'],
        env: {
          ...process.env,
          CODEX_HOME: codexHome,
          GD2_TICKET_DIR: ticketDir,
          PLAYWRIGHT_BROWSERS_PATH: DEFAULT_BROWSERS,
        },
      })
      let stdout = '', stderr = '', lineBuf = ''
      let liveTurn = 0
      const liveUsage = { model_calls: 0, tokens_in: 0, cache_hit_tokens: 0, tokens_out: 0, reasoning_tokens: 0 }
      const emit = (action, detail = '') => {
        if (typeof onProgress !== 'function') return
        try {
          let evidenceCount = 0
          try {
            evidenceCount = readdirSync(evidenceDir).filter(f => /\.(png|jpe?g|webp)$/i.test(f)).length
          } catch {}
          onProgress({
            stage: 'codex',
            provider: 'codex',
            model,
            turn: liveTurn || 1,
            action,
            detail: String(detail || '').slice(0, 140),
            evidence_count: evidenceCount,
            usage: { ...liveUsage },
          })
        } catch {}
      }
      emit('codex_start', `Khởi chạy ${model}`)
      const timer = setTimeout(() => {
        child.kill('SIGTERM')
        reject(new Error('codex_timeout'))
      }, timeoutMs)
      child.stdout.on('data', d => {
        const chunk = d.toString('utf8')
        stdout += chunk
        lineBuf += chunk
        const lines = lineBuf.split(/\r?\n/)
        lineBuf = lines.pop() || ''
        for (const raw of lines) {
          const line = raw.trim()
          if (!line.startsWith('{') || !line.endsWith('}')) continue
          try {
            const ev = JSON.parse(line)
            if (ev.type === 'turn.started') {
              liveTurn += 1
              emit('thinking', `Codex lượt ${liveTurn}`)
            } else if (ev.type === 'item.started' || ev.type === 'item.completed') {
              const item = ev.item || {}
              const kind = item.type || 'step'
              const name = item.tool || item.name || (kind === 'command_execution' ? 'shell' : kind)
              const detail = item.command || item.arguments?.url || item.arguments?.filename || item.text || ''
              emit(name, detail)
            } else if (ev.type === 'turn.completed' && ev.usage) {
              const u = ev.usage
              liveUsage.model_calls += 1
              liveUsage.tokens_in += Number(u.input_tokens || 0)
              liveUsage.cache_hit_tokens += Number(u.cached_input_tokens || 0)
              liveUsage.tokens_out += Number(u.output_tokens || 0)
              liveUsage.reasoning_tokens += Number(u.reasoning_output_tokens || 0)
              emit('turn_completed', `Hoàn tất lượt ${liveTurn || liveUsage.model_calls}`)
            }
          } catch {}
        }
      })
      child.stderr.on('data', d => { stderr += d.toString('utf8') })
      child.on('error', err => { clearTimeout(timer); reject(err) })
      child.on('close', code => {
        clearTimeout(timer)
        writeFileSync(join(logsDir, 'codex-native.log'), `exit=${code}\n--- STDOUT ---\n${stdout}\n--- STDERR ---\n${stderr}\n`)
        const combined = `${stdout}\n${stderr}`
        if (code !== 0) {
          const err = new Error(isQuotaError(combined) ? 'rate_limited' : `codex_exit_${code}`)
          err.quota = isQuotaError(combined)
          err.output = combined.slice(-2000)
          reject(err)
          return
        }
        resolve({ provider: 'codex', model, stdout, stderr, usage: parseCodexUsage(combined) })
      })
      child.stdin.on('error', () => {})
      child.stdin.write(prompt)
      child.stdin.end()
    })
  } finally {
    ownerPrep.cleanup()
    staffPrep.cleanup()
  }
}
