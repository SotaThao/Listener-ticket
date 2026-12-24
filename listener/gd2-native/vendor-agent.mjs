// Other Agent CLIs for Microbig's GĐ2 and GĐ3, beside Codex. Each vendor is one folder, made by add-vendor.sh:
//   vendor.json  how to call the CLI, what its events look like, its models and their efforts
//   program/     the CLI                     login/  its key or login files, read only by microbig-sandbox.sh
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DEFAULT_BROWSERS, DEFAULT_NODE, listTelegramImages, runCli, runCodexAgent, splitModel, vendorName } from './codex-agent.mjs'
import { buildMcpArgs } from './mcp-client.mjs'

export const vendorsFolder = (env = process.env) => env.MICROBIG_VENDORS || '/data/agent-vendors'

/** The keys of the loaded vendors. The Agent can read its own, so no text it writes may leave with one. */
export function vendorKeys(folder = vendorsFolder()) {
  const files = existsSync(folder) ? readdirSync(folder).map(name => join(folder, name, 'login', 'env')).filter(existsSync) : []
  return files.flatMap(file => readFileSync(file, 'utf8').split('\n')).map(line => line.slice(line.indexOf('=') + 1).trim()).filter(key => key.length >= 12)
}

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

// `text` is any other CLI: Admin shows that it runs and what it leaves, not its steps.
const OUTPUTS = { claude, antigravity, codex: () => event => [event], text: () => () => [] }

/** Reads the events of one run, line by line, as Codex events. */
export function reader(output) {
  const convert = OUTPUTS[output]()
  return line => {
    let event
    try { event = JSON.parse(line) } catch { return [] }
    return event && typeof event === 'object' ? convert(event) : []
  }
}

const fill = (value, known) => typeof value === 'string' ? value.replace(/\{(\w+)\}/g, (all, key) => known[key] ?? all)
  : Array.isArray(value) ? value.map(item => fill(item, known))
  : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, fill(item, known)])) : value

function describe(provider) {
  const file = join(vendorsFolder(), provider, 'vendor.json')
  if (!existsSync(file)) throw Object.assign(new Error(`Chưa nạp ${vendorName(provider)} trên máy chủ`), { reason: `Chưa nạp ${vendorName(provider)} trên máy chủ` })
  return JSON.parse(readFileSync(file, 'utf8'))
}

/** Run the Agent of the chosen model. It takes what runCodexAgent takes and answers the same way. */
export async function runAgent(options) {
  const { provider, model } = splitModel(options.model)
  if (provider === 'codex') return runCodexAgent(options)
  const vendor = describe(provider)
  // These CLIs are told to approve everything, so they start inside the sandbox or not at all.
  const sandbox = options.codexBin || process.env.GD2_CODEX_BIN
  if (!sandbox) throw new Error('no_sandbox')
  const { ticketDir, effort, timeoutMs = 900000, onProgress, signal } = options
  const pictures = listTelegramImages(ticketDir)
  const servers = { playwright: { command: DEFAULT_NODE, args: buildMcpArgs({ outputDir: join(ticketDir, 'evidence') }), env: { PLAYWRIGHT_BROWSERS_PATH: DEFAULT_BROWSERS } } }
  const known = {
    model, effort, work: ticketDir, program: join(vendorsFolder(), provider, 'program'),
    prompt: options.prompt + (pictures.length ? `\n\nẢnh người phản ánh gửi, mở xem trước khi làm:\n${pictures.join('\n')}` : ''),
    servers: JSON.stringify(servers), mcp: JSON.stringify({ mcpServers: servers }),
  }
  const files = Object.entries(vendor.files || {}).flatMap(([path, text]) => ['--put', path, fill(text, known)])
  const input = fill(vendor.stdin ?? '{prompt}', known)
  return runCli({ bin: sandbox, args: ['--vendor', provider, ...files, '--', ...fill(vendor.command, known)],
    input: typeof input === 'string' ? input : JSON.stringify(input) + '\n', ticketDir, provider, model, timeoutMs, onProgress, signal, translate: reader(vendor.output) })
}

/** One real run before a vendor is offered on Admin: its login, a command, the browser and a picture. */
async function tryOut(provider, dir) {
  const { models, trial } = describe(provider)
  const model = models[trial] ? trial : Object.keys(models)[0]
  rmSync(dir, { recursive: true, force: true })
  mkdirSync(join(dir, 'evidence'), { recursive: true })
  try {
    await runAgent({ ticketDir: dir, model: `${provider}:${model}`, effort: ['low', 'medium', 'high'].find(effort => models[model].includes(effort)), timeoutMs: 240000,
      prompt: 'This is a check of your tools. Do exactly these two steps, then stop:\n1. Run one shell command that writes the word OK to RESULT.txt in the current folder.\n'
        + '2. With the Playwright browser tools open https://microbig-prototype.pages.dev/ and save a screenshot as evidence/page.png.' })
    const wrote = existsSync(join(dir, 'RESULT.txt')) && readFileSync(join(dir, 'RESULT.txt'), 'utf8').trim() === 'OK'
    const picture = readdirSync(join(dir, 'evidence')).some(name => name.endsWith('.png') && statSync(join(dir, 'evidence', name)).size > 1000)
    if (!wrote || !picture) throw new Error(wrote ? 'Agent chạy được lệnh nhưng chưa chụp được ảnh trang web' : 'Agent chưa chạy được lệnh')
    console.log(`Chạy thử đạt: ${vendorName(provider)} · ${model} chạy được lệnh, trình duyệt và ảnh.`)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  await tryOut(process.argv[2], process.argv[3]).catch(error => {
    console.error('Chạy thử chưa đạt: ' + (error.quota ? 'tài khoản đang hết hạn mức' : error.message))
    process.exitCode = 1
  })
}
