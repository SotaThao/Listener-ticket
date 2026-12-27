// Other Agent CLIs beside Codex: for Microbig's GĐ2 and GĐ3, and for Nexora's GĐ2 when Codex fails. Each vendor is one folder, made by add-vendor.sh:
//   vendor.json  how to call the CLI, what its events look like, its models and their efforts
//   program/     the CLI                     login/  its key or login files, read only by microbig-sandbox.sh
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { DEFAULT_BROWSERS, DEFAULT_NODE, listTelegramImages, runCli, runCodexAgent, splitModel, vendorName } from './codex-agent.mjs'
import { buildMcpArgs, prepareStorageState } from './mcp-client.mjs'

export const vendorsFolder = (env = process.env) => env.MICROBIG_VENDORS || '/data/agent-vendors'

/** The keys of the loaded vendors. The Agent can read its own, so no text it writes may leave with one. */
export function vendorKeys(folder = vendorsFolder()) {
  const files = existsSync(folder) ? readdirSync(folder).map(name => join(folder, name, 'login', 'env')).filter(existsSync) : []
  return files.flatMap(file => readFileSync(file, 'utf8').split('\n')).map(line => line.slice(line.indexOf('=') + 1).trim()).filter(key => key.length >= 12)
}

const SECRET = /\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{20,}|AIza[\w-]{35}|ya29\.[\w-]{20,}|1\/\/0[\w-]{30,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,})|\b\d{8,10}:[A-Za-z0-9_-]{30,}\b/
export const holdsSecret = text => SECRET.test(text) || vendorKeys().some(key => text.includes(key))

const started = item => ({ type: 'item.started', item })
const completed = item => ({ type: 'item.completed', item })
const said = (type, text) => text?.trim() ? [completed({ type, text })] : []
const ended = (item, text, bad, exit_code) => completed({ ...item, exit_code, aggregated_output: text, output: text,
  result: bad ? null : text, error: bad ? text || 'error' : null })
const finished = (input, cached, output, thinking, failure, reset_at) => [
  { type: 'turn.completed', usage: { input_tokens: input + cached, cached_input_tokens: cached, output_tokens: output, reasoning_output_tokens: thinking } },
  ...(failure ? [{ type: 'turn.failed', error: { message: failure, reset_at } }] : []),
]

/** Claude Code `--output-format stream-json`. Qwen Code writes the same events. */
function claude() {
  const calls = new Map()
  let back = null
  return event => {
    const parts = Array.isArray(event.message?.content) ? event.message.content : []
    if (event.type === 'assistant') return parts.flatMap(part => {
      if (part.type === 'text') return said('agent_message', part.text)
      if (part.type === 'thinking') return said('reasoning', part.thinking)
      if (part.type !== 'tool_use') return []
      const [, server, tool] = /^mcp__(.+?)__(.+)$/.exec(part.name) || []
      const item = ['Bash', 'run_shell_command'].includes(part.name) ? { type: 'command_execution', command: part.input?.command }
        : tool ? { type: 'mcp_tool_call', server, tool, arguments: part.input } : { type: part.name, arguments: part.input }
      calls.set(part.id, { ...item, id: part.id })
      return [started(calls.get(part.id))]
    })
    if (event.type === 'user') return parts.filter(part => calls.has(part.tool_use_id)).map(part => {
      const text = typeof part.content === 'string' ? part.content
        : (part.content || []).map(piece => piece.text ?? '[Ảnh]').join('\n')
      const bad = part.is_error === true
      return ended(calls.get(part.tool_use_id), text, bad, bad ? Number(/\bExit code:? (\d+)/i.exec(text)?.[1] || 1) : 0)
    })
    if (event.type === 'rate_limit_event' && event.rate_limit_info?.status === 'rejected') back = event.rate_limit_info.resetsAt * 1000
    if (event.type !== 'result') return []
    const u = event.usage || {}
    return finished((u.input_tokens || 0) + (u.cache_creation_input_tokens || 0), u.cache_read_input_tokens || 0, u.output_tokens || 0,
      u.output_tokens_details?.thinking_tokens || 0, event.is_error && String(event.result || event.error?.message || event.subtype), back)
  }
}

/** Antigravity `agy --output-format stream-json`. */
function antigravity() {
  let text = ''
  return event => {
    const step = event.step_update
    if (step?.step_type === 'agent_response') {
      text += step.text_delta || ''
      if (step.state !== 'DONE') return []
      const whole = text
      text = ''
      return said('agent_message', whole)
    }
    if (step?.step_type === 'tool') {
      const { parameters: given = {}, output = '', error } = step.tool_info || {}
      const shell = step.tool_name === 'run_command'
      const item = { id: 'step-' + step.step_index, ...(shell ? { type: 'command_execution', command: given.CommandLine }
        : step.tool_name === 'call_mcp_tool' ? { type: 'mcp_tool_call', server: given.ServerName, tool: given.ToolName, arguments: given.Arguments }
        : { type: step.tool_name, arguments: given }) }
      if (step.state === 'ACTIVE') return [started(item)]
      const code = Number(shell && /^Command exited with code (-?\d+)/.exec(output)?.[1] || 0)
      return [ended(item, error?.message || output.replace(/^Command exited with code -?\d+\.\s*(?:Command output:\n)?/, ''), step.state !== 'DONE' || code !== 0, code)]
    }
    if (!event.result) return []
    const { status, error, usage: u = {} } = event.result
    return finished(u.input_tokens || 0, u.cache_read_tokens || 0, u.output_tokens || 0, u.thinking_tokens || 0, status !== 'SUCCESS' && (error || status))
  }
}

/** OpenCode `run --format json`: a tool is told once, when it is done, and the tokens after every answer of the model. */
function opencode() {
  const sum = [0, 0, 0, 0]
  return ({ type, part = {}, error = {}, attempt, nextRetryAt }) => {
    if (type === 'text') return said('agent_message', part.text)
    if (type === 'reasoning') return said('reasoning', part.text)
    // It would try again without end, and wait a quarter of an hour when the service says so.
    const long = type === 'retry' && nextRetryAt - Date.now() > 120000
    if (type === 'error' || long || type === 'retry' && attempt >= 8) {
      const kind = /quota|rate-limit/.test(error.type) ? 'Rate limit: ' : /auth/.test(error.type) ? 'Unauthorized: ' : ''
      const message = kind + (error.message || error.type || 'error')
      return [{ type: 'turn.failed', stop: true, error: { message, reset_at: long ? nextRetryAt : null } }]
    }
    if (type === 'tool_use') {
      const { status, input = {}, output = '', error: wrong, metadata, time } = part.state
      const [, server, tool] = /^(playwright(?:_staff)?)_(.+)$/.exec(part.tool) || []
      const item = { id: part.id, ...(part.tool === 'shell' ? { type: 'command_execution', command: input.command }
        : tool ? { type: 'mcp_tool_call', server, tool, arguments: input } : { type: part.tool, arguments: input }) }
      const code = Number(metadata?.metadata?.exit || 0)
      return [started({ ...item, started_at: time?.start }), ended(item, wrong?.replace(/^### Error\n/, '') || output, status !== 'completed' || code !== 0, code)]
    }
    if (type !== 'step_finish') return []
    const { input = 0, output = 0, reasoning = 0, cache = {} } = part.tokens || {}
    for (const [index, count] of [input, cache.read || 0, output + reasoning, reasoning].entries()) sum[index] += count
    return part.reason === 'tool-calls' ? [] : finished(...sum, false)
  }
}

// `text` is any other CLI: Admin shows that it runs and what it leaves, not its steps.
const OUTPUTS = { claude, antigravity, opencode, codex: () => event => [event], text: () => () => [] }

/** Reads the events of one run, line by line, as Codex events. */
export function reader(output) {
  const convert = OUTPUTS[output]()
  return line => {
    let event
    try { event = JSON.parse(line) } catch { return [] }
    return event && typeof event === 'object' ? convert(event) : []
  }
}

export const fill = (value, known) => typeof value === 'string' ? value.replace(/\{(\w+)\}/g, (all, key) => known[key] ?? all)
  : Array.isArray(value) ? value.map(item => fill(item, known))
  : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, fill(item, known)])) : value

// Capture how this run was paid at dispatch. A later reconnect must never reclassify it.
export function authOf(vendor, variable) {
  if (vendor.auth === 'login' || vendor.auth === 'key') return vendor.auth
  const login = !!vendor.login?.command, key = !!Object.keys(vendor.login?.keys || {}).length
  if (login && key && variable) {
    if (Object.hasOwn(vendor.login.token || {}, variable)) return 'login'
    if (Object.hasOwn(vendor.login.keys, variable)) return 'key'
  }
  return login === key ? undefined : login ? 'login' : 'key'
}

export function describe(provider) {
  const file = join(vendorsFolder(), provider, 'vendor.json')
  if (!existsSync(file)) throw Object.assign(new Error(`Chưa nạp ${vendorName(provider)} trên máy chủ`), { reason: `Chưa nạp ${vendorName(provider)} trên máy chủ` })
  const vendor = JSON.parse(readFileSync(file, 'utf8'))
  // Older mixed installations did not mark the method. Only the CLI runner can see the
  // configured variable. Record just its type on new runs, never reclassify old ones.
  if (!authOf(vendor) && vendor.login?.command && vendor.login?.keys) {
    try {
      const variable = readFileSync(join(vendorsFolder(), provider, 'login', 'env'), 'utf8').split('=', 1)[0]
      vendor.auth = authOf(vendor, variable)
    } catch { /* no reliable type */ }
  }
  return vendor
}

/** How the vendor answers without tools, see vendor-chat.mjs. The newest description wins: a vendor may have been connected long ago. */
export function chatOf(provider, vendor) {
  const read = url => JSON.parse(readFileSync(url, 'utf8'))
  const own = new URL(`vendors/${provider}.json`, import.meta.url)
  if (existsSync(own)) return read(own).chat
  const { description, providers } = read(new URL('providers.json', import.meta.url))
  return providers[provider] && vendor.output === description.output ? description.chat : vendor.chat
}

const HOME = '/home/agent' // in the sandbox

/**
 * Run the Agent of the chosen model. It takes what runCodexAgent takes and answers the same way. A vendor sees only
 * its ticket folder, so the browser sessions are handed over as files and `see` names what else it may read.
 */
export async function runAgent(options) {
  const { provider, model } = splitModel(options.model)
  if (provider === 'codex') return runCodexAgent(options)
  const vendor = describe(provider)
  // These CLIs are told to approve everything, so they start inside the sandbox or not at all.
  const sandbox = options.codexBin || process.env.GD2_CODEX_BIN
  if (!sandbox) throw new Error('no_sandbox')
  const { ticketDir, effort, storageState, staffSession, proxyServer, see = [], env, timeoutMs = 900000, onProgress, signal } = options
  const pictures = listTelegramImages(ticketDir)
  const owner = prepareStorageState(storageState), staff = prepareStorageState(staffSession, 'staff')
  const passed = []
  const browser = (session, name) => {
    if (session.path) passed.push('--pass', name, session.path)
    return { command: DEFAULT_NODE, env: { PLAYWRIGHT_BROWSERS_PATH: DEFAULT_BROWSERS },
      args: buildMcpArgs({ storageState: session.path && `${HOME}/${name}`, outputDir: join(ticketDir, 'evidence'), proxyServer }) }
  }
  const servers = { playwright: browser(owner, 'owner-session.json'), ...(staff.path ? { playwright_staff: browser(staff, 'staff-session.json') } : {}) }
  const known = {
    provider, model, effort, work: ticketDir, program: join(vendorsFolder(), provider, 'program'),
    variant: vendor.models?.[model]?.length ? '#' + effort : '', // a model without efforts refuses one
    local: JSON.stringify(Object.fromEntries(Object.entries(servers).map(([name, { command, args, env: environment }]) =>
      [name, { type: 'local', command: [command, ...args], environment, codemode: false }]))),
    prompt: options.prompt + (pictures.length ? `\n\nẢnh người phản ánh gửi, mở xem trước khi làm:\n${pictures.join('\n')}` : ''),
    servers: JSON.stringify(servers), mcp: JSON.stringify({ mcpServers: servers }),
  }
  const files = Object.entries(vendor.files || {}).flatMap(([path, text]) => ['--put', path, fill(text, known)])
  const input = fill(vendor.stdin ?? '{prompt}', known)
  const auth = authOf(vendor)
  const report = auth && onProgress ? event => onProgress({ ...event, auth }) : onProgress
  try {
    const result = await runCli({ bin: sandbox, args: ['--vendor', provider, ...files, ...passed, ...see.flatMap(path => ['--see', path]), '--', ...fill(vendor.command, known)],
      input: typeof input === 'string' ? input : JSON.stringify(input) + '\n', env, ticketDir, provider, model, timeoutMs, onProgress: report, signal, translate: reader(vendor.output) })
    if (result.usage && auth) result.usage.auth = auth
    return result
  } finally {
    owner.cleanup()
    staff.cleanup()
  }
}
