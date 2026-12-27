// One answer of a connected vendor, without any tool: what GĐ1 asks when Codex has no quota left.
// systemd starts it for every connection to /run/tg-vendor-chat/chat.sock, see tg-vendor-chat@.service. One line each way:
//   {"model":"claude:claude-opus-5-6","effort":"high","prompt":"…","images":["data:image/png;base64,…"],"seconds":90}
//   {"text":"…","thinking":"…","usage":{…}}   or   {"error":"rate_limited|auth|unsupported|transient"}
// The client leaves to cancel. Nothing of the message stays here.
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { Socket } from 'node:net'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { isLoginError, runCli, splitModel } from './codex-agent.mjs'
import { authOf, chatOf, describe, fill, reader, vendorsFolder } from './vendor-agent.mjs'

const MAX_REQUEST = 48 * 1024 * 1024
const PICTURE = /^data:image\/(png|jpeg|webp|gif);base64,([A-Za-z0-9+/]+={0,2})$/

const LOOK = 'Các ảnh theo đúng thứ tự nằm ở những tệp dưới đây. Mở từng ảnh bằng read_file rồi mới trả lời:'

export async function answer({ model: name, effort = null, prompt, images = [], seconds = 90 }, { data, sandbox, signal }) {
  const { provider, model } = splitModel(name)
  const vendor = describe(provider)
  const chat = chatOf(provider, vendor)
  const efforts = vendor.models?.[model]
  if (!chat || !efforts || (efforts.length && !efforts.includes(effort))) throw Object.assign(new Error('unsupported'), { kind: 'unsupported' })
  mkdirSync(join(data, 'work'), { recursive: true })
  const work = mkdtempSync(join(data, 'work', 'chat-'))
  try {
    const pictures = images.map((url, index) => {
      const [, type, content] = PICTURE.exec(url) || []
      if (!type) throw Object.assign(new Error('unsupported'), { kind: 'unsupported' })
      const path = join(work, `picture-${index + 1}.${type}`)
      writeFileSync(path, Buffer.from(content, 'base64'), { mode: 0o600 })
      return { type: 'image/' + type, content, path }
    })
    const known = { provider, model, effort, work, program: join(vendorsFolder(), provider, 'program'), variant: efforts.length ? '#' + effort : '',
      prompt: chat.pictures === 'read' && pictures.length ? `${prompt}\n\n${LOOK}\n${pictures.map(({ path }) => path).join('\n')}` : prompt }
    const input = fill(chat.stdin ?? '{prompt}', known)
    if (chat.pictures === 'blocks') input.message.content.unshift(...pictures.map(({ type, content }) => ({ type: 'image', source: { type: 'base64', media_type: type, data: content } })))
    const files = Object.entries(chat.files || {}).flatMap(([path, text]) => ['--put', path, fill(text, known)])
    const command = [...fill(chat.command, known), ...(chat.pictures === 'files' ? pictures.flatMap(({ path }) => ['--file', path]) : [])]
    // The trace of runCli is shortened for Admin, so the whole answer is taken from the events.
    const said = { agent_message: '', reasoning: '' }
    const read = reader(vendor.output)
    const translate = line => {
      const events = read(line)
      for (const { type, item } of events) if (type === 'item.completed' && item.type in said) said[item.type] = item.text
      return events
    }
    const { usage } = await runCli({ bin: sandbox, args: ['--vendor', provider, ...files, '--', ...command],
      input: typeof input === 'string' ? input : JSON.stringify(input) + '\n', ticketDir: work, provider, model, timeoutMs: seconds * 1000, signal, translate })
    if (!said.agent_message) throw new Error('empty')
    return { text: said.agent_message, thinking: said.reasoning || null, usage, auth: authOf(vendor) }
  } finally {
    rmSync(work, { recursive: true, force: true })
  }
}

/** What GĐ1 can act on. The words of the CLI go to the journal: they may tell the person why. */
export function failure(error) {
  console.error('vendor-chat:', error.message, error.quota ? '' : String(error.output || '').slice(-600))
  return { error: error.quota ? 'rate_limited' : error.kind || (isLoginError(error.message) ? 'auth' : 'transient') }
}

export function serve(socket, options) {
  const stop = new AbortController()
  let body = '', asked = false
  const leave = () => { stop.abort(); if (!asked) socket.destroy() }
  socket.setEncoding('utf8').on('error', leave).on('close', leave).on('end', leave).on('data', async chunk => {
    if (asked) return
    body += chunk
    if (body.length > MAX_REQUEST) return leave()
    if (!body.includes('\n')) return
    asked = true
    let result
    try { result = await answer(JSON.parse(body.slice(0, body.indexOf('\n'))), { ...options, signal: stop.signal }) } catch (error) { result = failure(error) }
    socket.end(JSON.stringify(result) + '\n', () => socket.destroy()) // the client may stay; this process is done
  })
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  serve(new Socket({ fd: 0, readable: true, writable: true }), {
    data: process.env.MICROBIG_DATA, sandbox: join(dirname(fileURLToPath(import.meta.url)), 'microbig-sandbox.sh') })
}
