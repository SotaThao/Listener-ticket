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
      let stdout = '', stderr = ''
      const timer = setTimeout(() => {
        child.kill('SIGTERM')
        reject(new Error('codex_timeout'))
      }, timeoutMs)
      child.stdout.on('data', d => { stdout += d.toString('utf8') })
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
        resolve({ provider: 'codex', model, stdout, stderr })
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
