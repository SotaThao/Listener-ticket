import { spawn } from 'node:child_process'
import { existsSync, readFileSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { tmpdir } from 'node:os'

const DEFAULT_NODE = process.env.GD2_NODE || '/opt/agentfleet/gd2/node'
const DEFAULT_CLI = process.env.GD2_PLAYWRIGHT_CLI || '/opt/agentfleet/gd2/node_modules/playwright/cli.js'
const DEFAULT_BROWSERS = process.env.PLAYWRIGHT_BROWSERS_PATH || '/opt/agentfleet/gd2/browsers'
const SNAPSHOT_MAX_CHARS = Number(process.env.GD2_SNAPSHOT_MAX_CHARS || 6000)

export function prepareStorageState(sessionPath, role = 'owner') {
  if (!sessionPath || !existsSync(sessionPath)) return { path: null, cleanup: () => {} }
  if (role !== 'staff') return { path: sessionPath, cleanup: () => {} }
  const dir = mkdtempSync(join(tmpdir(), 'gd2-staff-'))
  const out = join(dir, 'staff-state.json')
  const parsed = JSON.parse(readFileSync(sessionPath, 'utf8'))
  const origin = parsed.origins?.[0]
  const prefix = 'nexora_active_storage_prefix'
  if (origin && !origin.localStorage?.some(item => item.name === prefix)) {
    origin.localStorage = [...(origin.localStorage || []), { name: prefix, value: 'nexora_v3_' }]
  }
  writeFileSync(out, JSON.stringify(parsed), { mode: 0o600 })
  return { path: out, cleanup: () => rmSync(dir, { recursive: true, force: true }) }
}

export function buildMcpArgs({ storageState, outputDir, proxyServer, viewport = '1440x1080', snapshotMode = 'incremental' } = {}) {
  const args = [DEFAULT_CLI, 'mcp', '--browser', 'chromium', '--headless', '--isolated', '--caps', 'vision', '--viewport-size', viewport, '--snapshot-mode', snapshotMode, '--image-responses', 'allow']
  if (storageState) args.push('--storage-state', storageState)
  if (outputDir) args.push('--output-dir', outputDir)
  if (proxyServer) args.push('--proxy-server', proxyServer)
  return args
}

function slimSchema(schema) {
  if (!schema || typeof schema !== 'object') return schema
  if (Array.isArray(schema)) return schema.map(slimSchema)
  const out = {}
  for (const [k, v] of Object.entries(schema)) {
    if (k === '$schema' || k === 'additionalProperties' || k === 'title') continue
    if (k === 'description' && typeof v === 'string') out[k] = v.slice(0, 120)
    else out[k] = slimSchema(v)
  }
  return out
}

export function compactMcpTools(mcpTools) {
  return (mcpTools || []).map(t => ({
    type: 'function',
    function: {
      name: t.name,
      description: (t.description || '').replace(/\s+/g, ' ').trim().slice(0, 140),
      parameters: slimSchema(t.inputSchema || { type: 'object', properties: {} }),
    },
  }))
}

export class PlaywrightMcpClient {
  constructor(options = {}) {
    this.options = options
    this.proc = null
    this.seq = 0
    this.pending = new Map()
    this.tools = []
    this.cleanupState = () => {}
    this.stderr = ''
  }

  async start() {
    const { path: statePath, cleanup } = prepareStorageState(this.options.storageState, this.options.role)
    this.cleanupState = cleanup
    const args = buildMcpArgs({
      storageState: statePath,
      outputDir: this.options.outputDir,
      proxyServer: this.options.proxyServer,
      viewport: this.options.viewport || '1440x1080',
      snapshotMode: this.options.snapshotMode || 'incremental',
    })
    this.proc = spawn(this.options.nodeBin || DEFAULT_NODE, args, {
      cwd: this.options.outputDir || process.cwd(),
      stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, PLAYWRIGHT_BROWSERS_PATH: this.options.browsersPath || DEFAULT_BROWSERS },
    })
    this.proc.stdin.on('error', () => {})
    let buf = ''
    this.proc.stdout.on('data', chunk => {
      buf += chunk.toString('utf8')
      let nl
      while ((nl = buf.indexOf('\n')) !== -1) {
        const line = buf.slice(0, nl).trim()
        buf = buf.slice(nl + 1)
        if (!line) continue
        try {
          const msg = JSON.parse(line)
          if (msg.id != null && this.pending.has(msg.id)) {
            const { resolve, reject, timer } = this.pending.get(msg.id)
            clearTimeout(timer)
            this.pending.delete(msg.id)
            if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)))
            else resolve(msg.result)
          }
        } catch {}
      }
    })
    this.proc.stderr.on('data', chunk => {
      this.stderr = (this.stderr + chunk.toString('utf8')).slice(-4000)
    })
    this.proc.on('exit', code => {
      for (const { reject, timer } of this.pending.values()) {
        clearTimeout(timer)
        reject(new Error(`Playwright MCP exited (${code})`))
      }
      this.pending.clear()
    })

    await this.rpc('initialize', {
      protocolVersion: '2025-06-18',
      capabilities: {},
      clientInfo: { name: 'gd2-native', version: '1.0.0' },
    })
    this.notify('notifications/initialized')
    const listed = await this.rpc('tools/list', {})
    this.tools = listed.tools || []
    return this.tools
  }

  notify(method, params) {
    const payload = { jsonrpc: '2.0', method }
    if (params !== undefined) payload.params = params
    this.proc.stdin.write(JSON.stringify(payload) + '\n')
  }

  rpc(method, params, timeoutMs = 45000) {
    const id = ++this.seq
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id)
        reject(new Error(`MCP timeout calling ${method}`))
      }, timeoutMs)
      this.pending.set(id, { resolve, reject, timer })
      this.proc.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n')
    })
  }

  async callTool(name, args = {}) {
    const result = await this.rpc('tools/call', { name, arguments: args })
    const content = result?.content || []
    const texts = []
    const images = []
    for (const item of content) {
      if (item?.type === 'text' && typeof item.text === 'string') texts.push(item.text)
      else if (item?.type === 'image' && typeof item.data === 'string') {
        images.push({ mimeType: item.mimeType || 'image/png', data: item.data })
      }
    }
    let combined = texts.join('\n')
    const baseDir = this.options.outputDir || process.cwd()
    const snapMatch = combined.match(/- \[Snapshot\]\(([^)]+\.yml)\)/)
    if (snapMatch) {
      const snapPath = resolve(baseDir, snapMatch[1])
      if (existsSync(snapPath)) {
        const raw = readFileSync(snapPath, 'utf8')
        combined += '\n\n### Snapshot YAML\n' + raw.slice(0, SNAPSHOT_MAX_CHARS) +
          (raw.length > SNAPSHOT_MAX_CHARS ? `\n... [truncated ${raw.length - SNAPSHOT_MAX_CHARS} chars; use read_file on ${snapMatch[1]} if needed]` : '')
      }
    }
    if (!images.length) {
      const imgMatch = combined.match(/\]\(([^)]+\.(?:png|jpe?g|webp))\)/i)
      if (imgMatch) {
        const imgPath = resolve(baseDir, imgMatch[1])
        if (existsSync(imgPath)) {
          const mime = imgPath.toLowerCase().endsWith('.png') ? 'image/png' : 'image/jpeg'
          images.push({ mimeType: mime, data: readFileSync(imgPath).toString('base64') })
        }
      }
    }
    return { isError: Boolean(result?.isError), text: combined, images }
  }

  async close() {
    try { this.proc?.kill() } catch {}
    this.proc = null
    this.cleanupState()
  }
}
