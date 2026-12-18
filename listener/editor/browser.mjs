import bundle from 'playwright-core/lib/coreBundle'
// Thin per-ticket Playwright MCP runner. All behavioral guidance lives in Markdown.
// Launches Chromium with the assigned session, exposes all native Playwright MCP tools,
// returns viewport screenshots and accessibility snapshots, and seals the chosen before/after pair.
import { chromium } from 'playwright'
import { createHash } from 'node:crypto'
import { readFileSync, lstatSync, fstatSync } from 'node:fs'
import { createServer, connect, Socket } from 'node:net'
import { isDeepStrictEqual as same } from 'node:util'

const must = ok => { if (!ok) throw Error() }
const sha = data => createHash('sha256').update(data).digest('hex')
const web = 'https://nexoratouch.com'

export function pair(action, before, after) {
  return {
    sample: { role: action.role === 'staff' ? 'staff' : 'owner', action: action.action || 'scenario', safe: true, before: before.state, after: after.state },
    files: { '01-before.png': before.meta, '02-after.png': after.meta },
    frames: { '01-before.png': before.data.toString('base64'), '02-after.png': after.data.toString('base64') }
  }
}

async function screenshot(page) {
  const data = await page.screenshot({ type: 'png' })
  return {
    data,
    meta: { format: 'viewport-png-v1', sha256: sha(data), size: data.length, clip: { x: 0, y: 0, width: 1440, height: 1080 } }
  }
}

// Single-use, in-process Playwright 1.62.1 MCP connection exposing all native tools.
async function connectMcp(ctx) {
  const server = await bundle.tools.createConnection({
    capabilities: ['vision'],
    codegen: 'none',
    snapshot: { mode: 'none' },
    timeouts: { action: 10000, navigation: 30000 }
  }, async () => ctx)
  let seq = 0, answer
  const transport = {
    async start() {},
    async close() { this.onclose?.() },
    async send(message) {
      if (message.id === seq) answer(message)
    }
  }
  await server.connect(transport)
  const rpc = async (method, params) => {
    const reply = new Promise(resolve => { answer = resolve })
    transport.onmessage({ jsonrpc: '2.0', id: ++seq, method, params })
    const { result, error } = await reply
    if (error) return { isError: true, content: [{ type: 'text', text: String(error.message || 'mcp_error') }] }
    return result
  }
  await rpc('initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'gd2', version: '2' } })
  transport.onmessage({ jsonrpc: '2.0', method: 'notifications/initialized' })
  const { tools = [] } = await rpc('tools/list', {})
  return { tools, call: (name, args) => rpc('tools/call', { name, arguments: args }), close: () => server.close() }
}

function extractText(result) {
  const chunks = (result?.content || []).filter(c => c && c.type === 'text' && typeof c.text === 'string').map(c => c.text)
  let raw = chunks.join('\n')
  if (chunks.length === 1) {
    try {
      const parsed = JSON.parse(chunks[0])
      if (parsed && typeof parsed === 'object' && typeof parsed.snapshot === 'string') {
        raw = parsed.snapshot
      }
    } catch {}
  }
  const data = Buffer.from(raw)
  let end = Math.min(data.length, 16000)
  while (end && (data[end] & 192) === 128) end--
  return { text: data.toString('utf8', 0, end), truncated: end < data.length }
}

async function activePage(ctx, fallback) {
  const open = ctx.pages().filter(p => !p.isClosed())
  return open.length ? open.at(-1) : fallback
}

async function settle(page) {
  await page.waitForTimeout(250).catch(() => {})
  await page.waitForLoadState('networkidle', { timeout: 6000 }).catch(() => {})
}

async function interactive(ctx, page, action, channel) {
  const mcp = await connectMcp(ctx)
  try {
    const available = new Map(mcp.tools.map(t => [t.name, t.inputSchema || {}]))
    const tools = [...available.keys(), 'browser_reload']
    const signatures = Object.fromEntries([...available].map(([key, schema]) => [
      key,
      Object.keys(schema.properties || {}).map(k => (schema.required || []).includes(k) ? k : k + '?')
    ]))
    signatures.browser_reload = []
    const invoke = (op, args) => mcp.call(op, { ...(args || {}), _meta: { json: true } })
    const steps = []
    let before, error, lastResult, describe = false

    for (;;) {
      channel.stage?.('snapshot_failed')
      const current = await activePage(ctx, page)
      const aria = lastResult ?? await invoke('browser_snapshot', {})
      lastResult = undefined
      const snapshot = {
        tools,
        url: current.url(),
        tabs: ctx.pages().filter(p => !p.isClosed()).length,
        ...extractText(aria)
      }
      if (describe) snapshot.signatures = signatures
      describe = false
      const frame = await screenshot(current)
      before ??= frame
      const packet = { snapshot, screenshot: frame.data.toString('base64') }
      if (error) packet.error = error
      error = undefined
      await channel.send(packet)

      const { op, ...args } = await channel.next()
      if (op === 'tools') {
        describe = true
        continue
      }
      if (op === 'conclude') {
        const outcome = args.outcome === 'not_observed' ? 'not_observed' : 'observed'
        const result = pair(action, { ...before, state: { ready: true, subject: true } },
          { ...frame, state: { ready: true, subject: outcome === 'observed' } })
        await channel.send({ proposal: { ...action, steps, check: { label: 'page', state: outcome } } })
        const ack = await channel.next()
        must(ack.op === 'commit' && /^[a-f0-9]{64}$/.test(ack.scenario_sha))
        channel.stage?.('capture_failed')
        Object.assign(result.sample, { scenario_sha: ack.scenario_sha, steps: steps.map(s => s.op), write: 'none' })
        return result
      }
      if (op === 'mark') {
        before = frame
        steps.push({ op, label: 'page', value: '' })
        continue
      }
      try {
        if (op === 'browser_reload') {
          const cur = await activePage(ctx, page)
          await cur.reload({ waitUntil: 'domcontentloaded', timeout: 25000 })
          await settle(cur)
        } else {
          if (op === 'browser_navigate' && typeof args.url === 'string' && !/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(args.url)) {
            const cur = await activePage(ctx, page)
            args.url = new URL(args.url, cur.url().startsWith('http') ? cur.url() : web).href
          }
          const result = await invoke(op, args)
          if (result?.isError) {
            error = extractText(result).text || 'interaction_failed'
            continue
          }
          if (op === 'browser_snapshot' || op === 'browser_console_messages' || op === 'browser_network_requests' || op === 'browser_evaluate') {
            lastResult = result
          } else {
            const cur = await activePage(ctx, page)
            await settle(cur)
          }
        }
        steps.push({ op, label: 'page', value: '' })
      } catch (err) {
        error = String(err?.message || 'interaction_failed').slice(0, 300)
      }
    }
  } finally {
    await mcp.close()
  }
}

export async function openPage(ctx, page, view, deadline, fetchRoute = null, channel = null) {
  const rawPath = view.url || view.path || '/'
  const targetUrl = /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(rawPath) ? rawPath : new URL(rawPath, web).href
  if (fetchRoute) {
    // Only used by offline test fixtures to serve local mock HTTP responses without blocking any method or origin.
    await ctx.route('**/*', async route => {
      try {
        const response = await fetchRoute(route, { maxRedirects: 0, maxRetries: 0, timeout: 10000 })
        await route.fulfill({ response })
      } catch {
        await route.abort().catch(() => {})
      }
    })
  }
  const open = async () => {
    channel?.stage?.('navigation_failed')
    await page.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 25000 })
    channel?.stage?.('page_not_ready')
    await settle(page)
  }
  return { open, staff: view.slot === 'staff' }
}

export async function dynamicCapture(ctx, page, view, deadline, fetchRoute = null, channel = null) {
  const { action } = view
  channel?.stage?.('session_invalid')
  const { open, staff } = await openPage(ctx, page, view, deadline, fetchRoute, channel)
  await open()
  if (channel) {
    const result = await interactive(ctx, page, action, channel)
    if (staff) result.sample.role = 'staff'
    return result
  }
  const snap = { ...await screenshot(page), state: { ready: true, subject: true } }
  const result = pair(action, snap, snap)
  Object.assign(result.sample, { scenario_sha: view.scenario_sha, steps: [], write: 'none' })
  return result
}

async function* commands(stream) {
  const utf8 = new TextDecoder('utf-8', { fatal: true })
  let parts = [], bytes = 0
  for await (const chunk of stream) {
    const end = chunk.indexOf(10)
    must(end < 0 || end === chunk.length - 1)
    bytes += chunk.length
    must(bytes <= 4 * 1024 * 1024 + 1)
    parts.push(chunk)
    if (end < 0) continue
    const packet = JSON.parse(utf8.decode(Buffer.concat(parts, bytes)))
    must(packet && typeof packet === 'object' && !Array.isArray(packet))
    parts = []
    bytes = 0
    yield packet
  }
  must(bytes === 0)
}

async function sendLine(stream, packet) {
  const line = JSON.stringify(packet) + '\n'
  must(Buffer.byteLength(line) <= 17 * 1024 * 1024)
  await new Promise((resolve, reject) => stream.write(line, error => error ? reject(error) : resolve()))
}

export async function runDirect(execute) {
  const control = commands(process.stdin)
  const closed = Symbol('peer closed')
  let socket, proposed = false, failed, stage = 'transport_failed'
  const notify = packet => sendLine(process.stdout, packet)
  const receive = async () => {
    const { value, done } = await control.next()
    must(!done)
    return value
  }
  const authorize = async packet => {
    await notify(packet)
    must(same(await receive(), { ok: true }))
  }
  process.stdout.on('error', () => {})
  try {
    const { deadline, view, directFd } = await receive()
    must(Number.isSafeInteger(deadline) && deadline * 1000 > Date.now())
    must(Number.isSafeInteger(directFd) && directFd > 2 && fstatSync(directFd).isSocket())
    socket = new Socket({ fd: directFd, readable: true, writable: true })
    socket.on('error', () => {})
    const client = commands(socket)
    const channel = {
      stage(value) { stage = value },
      fail(value) { failed ??= value },
      async send(packet) {
        stage = 'transport_failed'
        must(!proposed)
        if (packet.proposal) {
          await authorize(packet)
          proposed = true
        }
        await sendLine(socket, packet)
      },
      async next() {
        stage = 'transport_failed'
        if (proposed) return await receive()
        const { done, value } = await client.next()
        if (done) throw closed
        must(typeof value.op === 'string' && value.op !== 'commit')
        await authorize({ check: true })
        stage = 'action_failed'
        return value
      }
    }
    stage = 'session_invalid'
    const capture = await execute(channel, deadline, view)
    must(proposed && !failed)
    stage = 'transport_failed'
    await notify(capture)
  } catch (error) {
    if (error === closed) {
      await notify({ closed: true }).catch(() => {})
      return
    }
    const packet = { failure: failed || stage }
    await notify(packet).catch(() => {})
    if (socket?.writable && !proposed) await sendLine(socket, packet).catch(() => {})
    process.exitCode = 1
  } finally {
    socket?.destroy()
    process.stdin.pause()
  }
}

async function run(channel, deadline, view) {
  let relay
  const launchOpts = { headless: true }
  try {
    if (lstatSync('/nexora.sock').isSocket()) {
      relay = createServer(c => {
        const p = connect('/nexora.sock')
        c.on('error', () => p.destroy())
        p.on('error', () => c.destroy())
        c.pipe(p).pipe(c)
      })
      await new Promise((ok, no) => relay.once('error', no).listen(17894, '127.0.0.1', ok))
      launchOpts.proxy = { server: 'http://127.0.0.1:17894' }
    }
  } catch {}

  let browser
  try {
    channel?.stage?.('launch_failed')
    browser = await chromium.launch(launchOpts)
    channel?.stage?.('session_invalid')
    let storageState
    try {
      if (lstatSync('/nexora.json').isFile()) {
        storageState = '/nexora.json'
        if (view.slot === 'staff') {
          const parsed = JSON.parse(readFileSync(storageState, 'utf8'))
          const origin = parsed.origins?.[0]
          const prefix = 'nexora_active_storage_prefix'
          if (origin && !origin.localStorage?.some(item => item.name === prefix)) {
            origin.localStorage = [...(origin.localStorage || []), { name: prefix, value: 'nexora_v3_' }]
          }
          storageState = parsed
        }
      }
    } catch {}
    const ctxOpts = { viewport: { width: 1440, height: 1080 }, deviceScaleFactor: 1 }
    if (storageState) ctxOpts.storageState = storageState
    const ctx = await browser.newContext(ctxOpts)
    const page = await ctx.newPage()
    return await dynamicCapture(ctx, page, view, deadline, null, channel)
  } finally {
    await browser?.close()
    relay?.close()
  }
}

if (process.argv[1] && new URL(import.meta.url).pathname === process.argv[1]) {
  if (process.argv.includes('--interactive')) {
    await runDirect(run)
  } else {
    const chunks = []
    for await (const chunk of process.stdin) chunks.push(chunk)
    const { deadline, view } = JSON.parse(Buffer.concat(chunks).toString('utf8'))
    const result = await run(null, deadline, view)
    process.stdout.write(JSON.stringify(result) + '\n')
  }
}
