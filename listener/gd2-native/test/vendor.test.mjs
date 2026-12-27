// The Agent CLIs beside Codex. The events are the ones the real CLIs wrote on the server against a local API.
import assert from 'node:assert/strict'
import { chmodSync, existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, utimesSync, writeFileSync } from 'node:fs'
import { connect, createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { after, describe, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createCodexTraceParser, isLoginError, isQuotaError, quotaReset, splitModel } from '../codex-agent.mjs'
import { sweepOnce } from '../gd2-runner.mjs'
import { options } from '../microbig-gd2.mjs'
import { processJob } from '../microbig-gd3.mjs'
import { authOf, holdsSecret, reader, runAgent } from '../vendor-agent.mjs'
import { answer, failure, serve } from '../vendor-chat.mjs'
import { agent, fakes, fixture, job, place } from './support.mjs'

const vendors = process.env.MICROBIG_VENDORS = mkdtempSync(join(tmpdir(), 'vendors-'))
after(() => rmSync(vendors, { recursive: true, force: true }))
const linux = { skip: process.platform === 'win32' && 'the CLIs run on the server' }

test('record the actual payment method, leaving an old mixed connection unknown', () => {
  const login = { command: ['sign-in'], keys: { KEY: '', SIGN_IN: '' }, token: { SIGN_IN: 'pattern' } }
  assert.equal(authOf({ login, auth: 'key' }), 'key')
  assert.equal(authOf({ login, auth: 'login' }), 'login')
  assert.equal(authOf({ login }), undefined)
  assert.equal(authOf({ login }, 'SIGN_IN'), 'login')
  assert.equal(authOf({ login }, 'KEY'), 'key')
  assert.equal(authOf({ login }, 'OTHER'), undefined)
  assert.equal(authOf({ login: { command: ['sign-in'] } }), 'login')
  assert.equal(authOf({ login: { keys: { KEY: '' } } }), 'key')
})

const steps = (output, events) => {
  const parser = createCodexTraceParser(), read = reader(output)
  for (const line of ['không phải JSON', 'null', '7', ...events.map(e => JSON.stringify(e))]) read(line).forEach(parser.feedEvent)
  const { steps, failure, resetAt, usage } = parser.finalize()
  return { failure, resetAt, usage: [usage.tokens_in, usage.cache_hit_tokens, usage.tokens_out], steps: steps.map(s => [s.kind, s.tool, s.status, s.summary, s.error ?? null]) }
}
const claude = (type, ...content) => ({ type, message: { content } })
const call = (id, name, input) => claude('assistant', { type: 'tool_use', id, name, input })
const back = (tool_use_id, content, is_error) => claude('user', { type: 'tool_result', tool_use_id, content, ...(is_error === undefined ? {} : { is_error }) })
const agy = (step_index, state, tool_name, parameters, more = {}) => ({ event: 'step_update', step_update: { step_index, state, step_type: 'tool', tool_name, tool_info: { name: tool_name, parameters, ...more } } })
const say = (state, text_delta) => ({ event: 'step_update', step_update: { step_index: 9, state, step_type: 'agent_response', text_delta } })
const code_ = (type, part, more = {}) => ({ type, timestamp: 1, part, ...more })
const used = (id, tool, input, state) => code_('tool_use', { id, tool, state: { status: 'completed', input, time: { start: 1, end: 2 }, ...state } })
const page = { url: 'https://x.test/' }

describe('vendors', { concurrency: 6 }, () => {
test('every CLI shows the same steps on Admin', () => {
  const browser = '### Page\n- Page URL: https://x.test/'
  const seen = [['thinking', null, 'completed', 'Xem trang trước', null], ['tool', 'shell', 'completed', 'cat a', null], ['tool', 'shell', 'failed', 'ls /x', 'exit 2'],
    ['tool', 'playwright.browser_navigate', 'completed', 'https://x.test/', null], ['message', null, 'completed', 'Xong', null]]
  const usage = [1050, 1000, 140]
  assert.deepEqual(steps('claude', [{ type: 'system', subtype: 'init' }, claude('assistant', { type: 'thinking', thinking: 'Xem trang trước' }),
    call('t0', 'Bash', { command: 'cat a' }), back('t0', 'OK', false), call('t1', 'Bash', { command: 'ls /x' }), back('t1', 'Exit code 2\nls: no', true),
    call('t2', 'mcp__playwright__browser_navigate', page), back('t2', [{ type: 'text', text: browser }]), claude('assistant', { type: 'text', text: 'Xong' }),
    { type: 'result', is_error: false, result: 'Xong', usage: { input_tokens: 0, cache_creation_input_tokens: 50, cache_read_input_tokens: 1000, output_tokens: 140 } }]),
  { failure: '', resetAt: null, usage, steps: seen })
  // Qwen Code writes Claude's events with its own names and wording.
  assert.deepEqual(steps('claude', [call('t1', 'run_shell_command', { command: 'ls /x' }), back('t1', 'Directory: (root)\nExit Code: 2\nSignal: (none)', true)]).steps, [seen[2]])
  assert.deepEqual(steps('antigravity', [{ event: 'init', init: {} }, agy(2, 'ACTIVE', 'run_command', { CommandLine: 'cat a' }),
    agy(2, 'DONE', 'run_command', { CommandLine: 'cat a' }, { output: 'Command exited with code 0.\n\nCommand output:\nOK\r\n' }), agy(4, 'ACTIVE', 'run_command', { CommandLine: 'ls /x' }),
    agy(4, 'DONE', 'run_command', { CommandLine: 'ls /x' }, { output: 'Command exited with code 2.\n\nCommand output:\nls: no\r\n' }),
    agy(6, 'ACTIVE', 'call_mcp_tool', { ServerName: 'playwright', ToolName: 'browser_navigate', Arguments: page }),
    agy(6, 'DONE', 'call_mcp_tool', { ServerName: 'playwright', ToolName: 'browser_navigate', Arguments: page }, { output: browser }), say('ACTIVE', 'Xo'), say('DONE', 'ng'),
    { event: 'result', result: { status: 'SUCCESS', usage: { input_tokens: 50, cache_read_tokens: 1000, output_tokens: 140 } } }]),
  { failure: '', resetAt: null, usage, steps: seen.slice(1) })
  assert.deepEqual(steps('opencode', [code_('step_start', {}), code_('reasoning', { text: 'Xem trang trước' }), used('c0', 'shell', { command: 'cat a' }, { output: 'OK', metadata: { metadata: { exit: 0 } } }),
    code_('step_finish', { reason: 'tool-calls', tokens: { input: 20, output: 90, reasoning: 10, cache: { read: 400 } } }),
    used('c1', 'shell', { command: 'ls /x' }, { output: 'ls: no', metadata: { metadata: { exit: 2 } } }), used('c2', 'playwright_browser_navigate', page, { output: browser }),
    code_('text', { text: 'Xong' }), code_('step_finish', { reason: 'stop', tokens: { input: 30, output: 40, cache: { read: 600 } } })]), { failure: '', resetAt: null, usage, steps: seen })
  assert.deepEqual(steps('opencode', [used('c3', 'playwright_browser_click', { target: 'e9' }, { status: 'error', error: '### Error\nError: Ref e9 not found' })]).steps,
    [['tool', 'playwright.browser_click', 'failed', '{"target":"e9"}', 'Error: Ref e9 not found']])
  assert.equal(steps('opencode', [used('c4', 'playwright_staff_browser_navigate', page, { output: browser })]).steps[0][1], 'playwright_staff.browser_navigate')
  const refused = steps('antigravity', [agy(8, 'ACTIVE', 'call_mcp_tool', { ServerName: 'playwright', ToolName: 'browser_click', Arguments: {} }),
    agy(8, 'ERROR', 'call_mcp_tool', { ServerName: 'playwright', ToolName: 'browser_click', Arguments: {} }, { error: { type: 'TOOL_ERROR', message: 'invalid arguments' } })])
  assert.deepEqual(refused.steps.map(s => [s[1], s[2], s[4]]), [['playwright.browser_click', 'failed', 'invalid arguments']], 'a step that failed is not still running')
})

test('the end of a run and its quota are told by the CLI itself', () => {
  const end = (output, ...events) => { const { failure, resetAt } = steps(output, events); return [failure, resetAt] }
  assert.deepEqual(end('claude', { type: 'rate_limit_event', rate_limit_info: { status: 'rejected', resetsAt: 1798117571 } }, { type: 'result', is_error: true, result: "You've hit your 5-hour limit · resets 8:06pm" }),
    ["You've hit your 5-hour limit · resets 8:06pm", 1798117571000])
  assert.deepEqual(end('claude', { type: 'result', subtype: 'error_during_execution', is_error: true, error: { message: '[API Error: 401 Incorrect API key provided.]' } }), ['[API Error: 401 Incorrect API key provided.]', null])
  assert.deepEqual(end('antigravity', { event: 'result', result: { status: 'ERROR', error: 'authentication failed or timed out' } }), ['authentication failed or timed out', null])
  const wrong = (type, message, more) => ({ type: 'error', error: { type, message }, ...more }), later = Date.now() + 900000
  assert.deepEqual(end('opencode', wrong('provider.auth', 'Your api key: ****7890 is invalid')), ['Unauthorized: Your api key: ****7890 is invalid', null])
  assert.ok(isQuotaError(end('opencode', wrong('provider.quota', 'This request requires more credits, or fewer max_tokens.'))[0]), 'its kind says it, not its words')
  assert.deepEqual(end('opencode', wrong('provider.rate-limit', 'Try later', { type: 'retry', attempt: 2, nextRetryAt: later })), ['Rate limit: Try later', later])
  assert.deepEqual(end('opencode', wrong('provider.internal', 'overloaded', { type: 'retry', attempt: 7, nextRetryAt: Date.now() + 9000 })), ['', null], 'a short trouble passes by itself')
  assert.deepEqual(end('opencode', wrong('provider.internal', 'overloaded', { type: 'retry', attempt: 8, nextRetryAt: Date.now() + 9000 })), ['overloaded', null])
  for (const words of ["You've hit your 5-hour limit · resets 8:06pm", "API Error: Request rejected (429) · This request would exceed your account's rate limit.", 'Credit balance is too low',
    'RESOURCE_EXHAUSTED (code 429): Individual quota reached. Resets in 5h10m26s.', 'You exceeded your current quota, please check your plan and billing details.', '402 Insufficient Balance']) assert.ok(isQuotaError(words), words)
  for (const words of ['Invalid API key · Fix external API key', 'authentication failed or timed out', 'model x is not recognized', '']) assert.ok(!isQuotaError(words), words)
  for (const words of ['Invalid API key · Fix external API key', 'authentication failed or timed out', 'Unauthorized: Your api key: ****7890 is invalid', 'Failed to authenticate. API Error: 401 OAuth token has expired', 'Not logged in · Please run /login'])
    assert.ok(isLoginError(words) && !isQuotaError(words), words)
  for (const words of ['model x is not recognized', 'Credit balance is too low', 'max_tokens is 4010 too large', '', undefined]) assert.ok(!isLoginError(words), words)
  const now = new Date(2026, 11, 24, 17, 0)
  assert.deepEqual(['Resets in 5h10m26s.', 'Resets in 45s', 'resets 8:06pm'].map(words => quotaReset(words, now)), [now.getTime() + 18626000, now.getTime() + 45000, null])
  assert.deepEqual(['claude:claude-opus-5-6', 'gpt-6.3-astra', undefined].map(splitModel).map(m => [m.provider, m.model]), [['claude', 'claude-opus-5-6'], ['codex', 'gpt-6.3-astra'], ['codex', undefined]])
})

test('every description we ship can be loaded and chosen', () => {
  const folder = join(dirname(fileURLToPath(import.meta.url)), '..', 'vendors')
  assert.deepEqual(readdirSync(folder).sort(), ['antigravity.json', 'claude.json'])
  const others = JSON.parse(readFileSync(join(folder, '../providers.json'), 'utf8')), ids = Object.keys(others.providers)
  assert.ok(ids.length > 200 && ids.includes('deepseek') && ids.every(id => /^[a-z][a-z0-9-]{0,30}$/.test(id) && !['codex', 'claude', 'antigravity'].includes(id)))
  for (const [label, key] of Object.values(others.providers)) assert.ok(label && label.length < 60 && !/[<>\n]/.test(label) && /^[A-Z][A-Z0-9_]{3,60}$/.test(key), label)
  for (const [file, description] of [['providers.json', { ...others.description, login: { keys: {} } }], ...readdirSync(folder).map(name => [name, JSON.parse(readFileSync(join(folder, name), 'utf8'))])]) {
    const { version, download, checksum, login, command, output, list, catalog, models = {} } = description
    assert.ok(download.startsWith('https://') && download.includes(version) && /^sha(256:[0-9a-f]{64}|512:[0-9a-f]{128})$/.test(checksum), file)
    assert.ok(reader(output) && command.some(part => part.includes('{model}')) && command.some(part => part.startsWith('{program}/')) && (login.keys || login.command), file)
    assert.ok(list?.some(part => part.startsWith('{program}/')) || catalog?.startsWith('https://') || Object.keys(models).length, file)
    for (const [model, efforts] of Object.entries(models)) assert.ok(/^[A-Za-z0-9._-]{1,90}$/.test(model) && efforts.length && efforts.every(e => ['low', 'medium', 'high'].includes(e)), model)
  }
})

/** Stands in for microbig-sandbox.sh: notes how it was called, then runs what comes after "--". */
const sandbox = f => {
  place(f.root, { 'sandbox.sh': `#!/bin/sh\nfor a; do printf '%s\\0' "$a"; done > '${f.root}/args'\nwhile [ "$1" != -- ]; do shift; done; shift\nexec "$@"\n` })
  chmodSync(join(f.root, 'sandbox.sh'), 0o755)
  return join(f.root, 'sandbox.sh')
}
const load = (name, script, more = {}) => {
  place(join(vendors, name), { 'program/cli': `#!/bin/sh\n${script}\n`, 'login/env': 'KEY=khoa-rieng-' + name,
    'vendor.json': JSON.stringify({ command: ['{program}/cli', '{model}', '{effort}'], output: 'claude', models: { m: ['low'] }, ...more }) })
  chmodSync(join(vendors, name, 'program/cli'), 0o755)
}
const using = (name, body) => test(name, linux, async () => { const f = fixture(); try { await body(f) } finally { f.close() } })
const line = event => `echo '${JSON.stringify(event).replaceAll("'", '’')}'`

using('a vendor is called the way its description says, always inside the sandbox', async f => {
  load('mau', `cat > in.txt; echo "$1 $2" > model.txt; ${line(claude('assistant', { type: 'text', text: 'Xong' }))}; ${line({ type: 'result', usage: { output_tokens: 3 } })}`,
    { login: { command: ['sign-in'], keys: { KEY: '' } }, files: { '.mau/mcp.json': '{"retries":1,"mcpServers":{servers}}' }, stdin: { hỏi: '{prompt}', ở: '{work}' } })
  place(f.root, { 'context/telegram/01.png': 'x' })
  const seen = []
  const out = await runAgent({ ticketDir: f.root, prompt: 'Sửa "ảnh" {này}', model: 'mau:lon-1', effort: 'low', codexBin: sandbox(f), onProgress: e => seen.push([e.provider, e.model, e.action, e.auth]) })
  assert.deepEqual([out.provider, out.model, out.usage.tokens_out, out.usage.auth, seen[0]], ['mau', 'lon-1', 3, 'key', ['mau', 'lon-1', 'mau_start', 'key']])
  const args = readFileSync(join(f.root, 'args'), 'utf8').split('\0').slice(0, -1)
  assert.deepEqual([args.slice(0, 4), args.slice(5)], [['--vendor', 'mau', '--put', '.mau/mcp.json'], ['--', join(vendors, 'mau', 'program/cli'), 'lon-1', 'low']])
  const { retries, mcpServers: { playwright } } = JSON.parse(args[4])
  assert.equal(retries, 1)
  assert.ok(playwright.args.some(a => a.includes(join(f.root, 'evidence'))) && playwright.env.PLAYWRIGHT_BROWSERS_PATH)
  const asked = JSON.parse(readFileSync(join(f.root, 'in.txt'), 'utf8'))
  assert.ok(asked.hỏi.startsWith('Sửa "ảnh" {này}\n') && asked.hỏi.includes(join('context', 'telegram', '01.png')) && asked.ở === f.root, 'the words stay as they are and the pictures are named')
  assert.equal(readFileSync(join(f.root, 'model.txt'), 'utf8'), 'lon-1 low\n')
  assert.ok(!args.join().includes('khoa-rieng'), 'a key is never an argument')
  // A model with no efforts of its own refuses one.
  load('muc', 'echo "$1" >> muc.txt', { command: ['{program}/cli', '{provider}/{model}{variant}'], models: { 'a/b:c': [], d: ['low'] }, output: 'text' })
  for (const model of ['muc:a/b:c', 'muc:d']) await runAgent({ ticketDir: f.root, prompt: 'x', model, effort: 'low', codexBin: sandbox(f) })
  assert.equal(readFileSync(join(f.root, 'muc.txt'), 'utf8'), 'muc/a/b:c\nmuc/d#low\n')
  const old = process.env.GD2_CODEX_BIN
  delete process.env.GD2_CODEX_BIN
  try { await assert.rejects(runAgent({ ticketDir: f.root, prompt: 'x', model: 'mau:m', effort: 'low' }), /no_sandbox/) } finally { if (old) process.env.GD2_CODEX_BIN = old }
})

using('what went wrong is said in the words of the vendor', async f => {
  const run = async (name, script, more) => {
    if (script) load(name, script, more)
    return runAgent({ ticketDir: f.root, prompt: 'x', model: name + ':m', effort: 'low', codexBin: sandbox(f) }).then(() => null, e => [e.message, e.reason, Boolean(e.quota), e.provider])
  }
  assert.deepEqual(await run('la'), ['Chưa nạp La trên máy chủ', 'Chưa nạp La trên máy chủ', false, undefined])
  assert.deepEqual(await run('hong', 'echo "Error: máy chủ bảo trì" >&2; exit 3', { output: 'text' }), ['Hong: Error: máy chủ bảo trì', 'Hong: Error: máy chủ bảo trì', false, 'hong'])
  assert.deepEqual(await run('im', 'exit 3', { output: 'text' }), ['im_exit_3', 'im_exit_3', false, 'im'])
  assert.deepEqual(await run('loi', line({ type: 'result', is_error: true, result: 'Invalid API key' })), ['Loi: Invalid API key', 'Loi: Invalid API key', false, 'loi'], 'also when it leaves with 0')
  assert.deepEqual(await run('het', line({ type: 'result', is_error: true, result: "You've hit your weekly limit" })), ['rate_limited', undefined, true, 'het'])
  const later = Date.now() + 900000, start = Date.now()
  assert.deepEqual(await run('cho-lau', `${line({ type: 'retry', attempt: 2, nextRetryAt: later, error: { type: 'provider.rate-limit', message: 'Rate limit reached' } })}; exec sleep 30`, { output: 'opencode' }),
    ['rate_limited', undefined, true, 'cho-lau'])
  assert.ok(Date.now() - start < 15000, 'a CLI that would only wait is stopped')
  assert.deepEqual(await run('trang', `${line(call('t', 'Bash', { command: 'curl' }))}; ${line(back('t', 'HTTP 429 quota exceeded', true))}; exit 1`), ['trang_exit_1', 'trang_exit_1', false, 'trang'], 'a page may print the same words')
})

// One answer for GĐ1, see vendor-chat.mjs. The words of a person must not reach a tool, and nothing of them may stay.
// The tests run side by side in one folder of vendors, so each has a vendor of its own.
const ask = (f, more) => answer({ model: 'noi:m', effort: 'low', prompt: 'Phân loại "tin" {này}', ...more }, { data: f.root, sandbox: sandbox(f), signal: new AbortController().signal })
const picture = `data:image/png;base64,${Buffer.from('ảnh').toString('base64')}`

using('GĐ1 gets one whole answer, the pictures go the way the vendor takes them', async f => {
  const long = 'x'.repeat(9000), said = [line(claude('assistant', { type: 'thinking', thinking: 'Nghĩ' })), line(claude('assistant', { type: 'text', text: long })), line({ type: 'result', usage: { input_tokens: 7, output_tokens: 3 } })].join('; ')
  const args = () => readFileSync(join(f.root, 'args'), 'utf8').split('\0').slice(0, -1)
  const chat = (pictures, more) => ({ command: ['{program}/cli', 'chat', '{model}', '{effort}'], stdin: { hỏi: '{prompt}' }, ...(pictures && { pictures }), ...more })
  const script = `cat > '${f.root}/in.txt'; for a; do case "$a" in *.png) cat "$a" > '${f.root}/seen.txt';; esac; done; ${said}`
  load('noi', script, { chat: chat('files', { files: { '.noi.json': '{}' } }) })
  const out = await ask(f, { images: [picture] })
  assert.deepEqual([out.text, out.thinking, out.usage.tokens_in, out.usage.tokens_out], [long, 'Nghĩ', 7, 3], 'not the shortened words of the Admin page')
  assert.deepEqual([args().slice(0, 8).join(' '), args()[8]], [`--vendor noi --put .noi.json {} -- ${join(vendors, 'noi', 'program/cli')} chat`, 'm'])
  assert.match(args().slice(-2).join(' '), /^--file .+\/work\/chat-\w+\/picture-1\.png$/)
  assert.equal(readFileSync(join(f.root, 'seen.txt'), 'utf8'), 'ảnh')
  assert.deepEqual(JSON.parse(readFileSync(join(f.root, 'in.txt'), 'utf8')), { hỏi: 'Phân loại "tin" {này}' })
  load('noi', script, { chat: chat('read') })
  await ask(f, { images: [picture, picture] })
  assert.match(JSON.parse(readFileSync(join(f.root, 'in.txt'), 'utf8')).hỏi, /read_file[^\n]*\n\S+picture-1\.png\n\S+picture-2\.png$/)
  load('noi', script, { chat: chat('blocks', { stdin: { message: { content: [{ type: 'text', text: '{prompt}' }] } } }) })
  await ask(f, { images: [picture] })
  assert.deepEqual(JSON.parse(readFileSync(join(f.root, 'in.txt'), 'utf8')).message.content.map(part => [part.type, part.source?.media_type]), [['image', 'image/png'], ['text', undefined]])
  assert.deepEqual(readdirSync(join(f.root, 'work')), [], 'no folder is left')
})

using('GĐ1 is told what it can act on, and a client that leaves stops the vendor', async f => {
  const reason = async (script, more, asked) => {
    if (script !== null) load('bao', script, { chat: { command: ['{program}/cli'] }, ...more })
    return ask(f, { model: 'bao:m', ...asked }).then(() => null, error => failure(error).error)
  }
  assert.equal(await reason(line({ type: 'result', is_error: true, result: "You've hit your weekly limit" })), 'rate_limited')
  assert.equal(await reason(line({ type: 'result', is_error: true, result: 'Invalid API key' })), 'auth')
  assert.equal(await reason('exit 3'), 'transient')
  assert.equal(await reason(line({ type: 'result' })), 'transient', 'no words at all')
  for (const asked of [{ model: 'bao:khac' }, { effort: 'high' }, { images: ['https://x.test/a.png'] }, { images: ['data:text/html;base64,AAAA'] }]) assert.equal(await reason('exit 0', {}, asked), 'unsupported')
  assert.equal(await reason('exit 0', { chat: undefined }), 'unsupported', 'a CLI without a way to answer without tools is not used')
  load('bao', `echo $$ > '${f.root}/pid'; exec sleep 30`, { chat: { command: ['{program}/cli'] } })
  const door = createServer({ allowHalfOpen: true }, socket => serve(socket, { data: f.root, sandbox: sandbox(f) })), path = join(f.root, 'chat.sock')
  await new Promise(done => door.listen(path, done))
  try {
    const client = connect(path)
    client.write(JSON.stringify({ model: 'bao:m', effort: 'low', prompt: 'x', seconds: 30 }) + '\n')
    const until = async check => { for (let i = 0; i < 200; i++) { if (check()) return true; await new Promise(r => setTimeout(r, 25)) } return false }
    assert.ok(await until(() => existsSync(join(f.root, 'pid')) && readFileSync(join(f.root, 'pid'), 'utf8').trim()), 'started')
    const pid = Number(readFileSync(join(f.root, 'pid'), 'utf8')), alive = () => { try { process.kill(pid, 0); return true } catch { return false } }
    client.destroy()
    assert.ok(await until(() => !alive() && !readdirSync(join(f.root, 'work')).length), 'stopped and cleaned')
    const other = connect(path), words = []
    other.on('data', part => words.push(part))
    other.write('không phải JSON\n')
    await new Promise(done => other.on('close', done))
    assert.deepEqual(JSON.parse(Buffer.concat(words)), { error: 'transient' })
  } finally { door.close() }
})

const PLAN = { status: 'ready', summary: 's', findings: [], proposed: [], checks: [], questions: [] }
using('GĐ2 waits for the quota of the chosen vendor and goes on when it is loaded again', async f => {
  const ticket = join(f.cfg.tickets, 'bug/ticket-101'), models = join(f.root, 'models.json'), started = []
  place(ticket, { 'TASK.md': `# PersonalProjectJob/microbig · bug · #101 · v1\n\n<!-- ${'a'.repeat(64)} -->\n` })
  writeFileSync(models, JSON.stringify({ selected: { analysis: { model: 'cho:m', effort: 'low' } } }))
  const reset = Date.now() / 1000 + 7200
  load('cho', `${line({ type: 'rate_limit_event', rate_limit_info: { status: 'rejected', resetsAt: reset } })}; ${line({ type: 'result', is_error: true, result: "You've hit your 5-hour limit" })}`)
  const opts = { ...options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_STATE: f.root, MICROBIG_MODELS: models, MICROBIG_VENDORS: vendors, CODEX_LOGIN: join(f.root, 'auth.json') }),
    ticketsRoot: f.cfg.tickets, stateFile: join(f.root, 's.json'), usageFile: join(f.root, 'u.jsonl'), progressDir: join(f.root, 'gd2'), skipPublish: true, codexBin: sandbox(f), retryBackoffMs: 0,
    beforeTicket: () => { started.push(1) } }
  // Another test of this file may load a vendor at any time, which also ends a wait.
  const at = () => { utimesSync(vendors, 1000, 1000) }
  const shown = () => { const p = JSON.parse(readFileSync(join(f.root, 'gd2/ticket-101.json'), 'utf8')); return [p.status, p.provider, p.last_detail] }
  at(); await sweepOnce(opts); at(); await sweepOnce(opts)
  const back = new Date(reset * 1000), two = n => String(n).padStart(2, '0')
  assert.equal(shown()[0], 'queued')
  assert.equal(shown()[2], `Hết hạn mức Cho, dùng lại được từ ${two(back.getHours())}:${two(back.getMinutes())} ngày ${back.getDate()}/${back.getMonth() + 1}. GĐ2 tự chạy lại khi có hạn mức hoặc khi bạn đổi tài khoản, đổi model.`)
  assert.equal(started.length, 1, 'it does not try again before that')
  load('cho', `cat > /dev/null; echo '${JSON.stringify(PLAN)}' > PLAN.json; printf '### 1. Tóm tắt\\nxong\\n' > RESULT.md; ${line({ type: 'result' })}`)
  utimesSync(vendors, 2000, 2000)
  assert.equal(await sweepOnce(opts), 1)
  assert.deepEqual([started.length, shown()[0], shown()[1]], [2, 'done', 'cho'])
})

using('the GĐ2 of Nexora gives the ticket to the chosen vendor when Codex fails', async f => {
  const ticket = join(f.cfg.tickets, 'bug/ticket-7'), at = name => join(f.root, name), state = JSON.stringify({ origins: [{ origin: 'https://x.test', localStorage: [] }] })
  place(ticket, { 'TASK.md': `# vlink/nexora · bug · #7 · v1\n\n<!-- ${'b'.repeat(64)} -->\n` })
  place(f.root, { 'owner.json': state, 'staff.json': state, 'AGENT.md': 'Vai trò' })
  const opts = { ticketsRoot: f.cfg.tickets, stateFile: at('s.json'), usageFile: at('u.jsonl'), progressDir: at('gd2'), agentMd: at('AGENT.md'), skipPublish: true, maxAttempts: 1,
    ownerSession: at('owner.json'), staffSession: at('staff.json'), proxyServer: 'http://127.0.0.1:9', vendorSandbox: sandbox(f), agent: async () => { throw new Error('rate_limited') },
    routing: { primary: { connection: 'app_server', model: 'gpt-6.3-astra', effort: 'medium' }, fallback: { connection: 'vendor', model: 'the:m', effort: 'low' } } }
  const works = text => `cat > /dev/null; echo "$MICROBIG_DATA $GD2_TICKETS_ROOT" > '${at('env')}'; printf '### 1. Tóm tắt\\n${text}\\n' > RESULT.md; ${line({ type: 'result', usage: { output_tokens: 3 } })}`
  load('the', works('xong'), { files: { 'mcp.json': '{mcp}', 'local.json': '{local}' } })
  assert.equal(await sweepOnce(opts), 1)
  const shown = () => { const p = JSON.parse(readFileSync(at('gd2/ticket-7.json'), 'utf8')); return [p.status, p.provider, p.model, p.error] }
  assert.deepEqual(shown(), ['done', 'the', 'm', null])
  const args = readFileSync(at('args'), 'utf8').split('\0'), after = (flag, name) => args[args.findIndex((a, i) => a === flag && args[i + 1] === name) + 2]
  const servers = JSON.parse(after('--put', 'mcp.json')).mcpServers, local = JSON.parse(after('--put', 'local.json'))
  assert.deepEqual([Object.keys(servers), Object.keys(local)], [['playwright', 'playwright_staff'], ['playwright', 'playwright_staff']])
  for (const [server, file] of [['playwright', 'owner-session.json'], ['playwright_staff', 'staff-session.json']]) {
    assert.equal(servers[server].args[servers[server].args.indexOf('--storage-state') + 1], '/home/agent/' + file)
    assert.ok(servers[server].args.includes('http://127.0.0.1:9') && local[server].command.includes('/home/agent/' + file))
  }
  assert.equal(after('--pass', 'owner-session.json'), at('owner.json'))
  assert.ok(!existsSync(after('--pass', 'staff-session.json')), 'the prepared copy is gone')
  assert.deepEqual(args.flatMap((a, i) => a === '--see' ? [args[i + 1]] : []), ['/data/repos/vlink-nexora', '/data/repos/vlink-nexora-fe', '/var/lib/tg-triage-codegraph', '/opt/agentfleet/gd2-case-toolbox/skills'])
  assert.equal(readFileSync(at('env'), 'utf8').trim(), `${f.cfg.tickets} ${f.cfg.tickets}`)
  // A vendor may also come first, with Codex or another vendor behind it.
  const first = { connection: 'vendor', model: 'the:m', effort: 'low' }, codex = { connection: 'app_server', model: 'gpt-6.3-astra', effort: 'high' }, asked = []
  const agent = async o => { asked.push([o.model, o.effort]); writeFileSync(join(o.ticketDir, 'RESULT.md'), '### 1. Tóm tắt\nxong\n'); return { provider: 'codex', model: o.model } }
  const again = async routing => { rmSync(at('s.json')); const n = await sweepOnce({ ...opts, agent, routing }); return [n, ...shown().slice(0, 3)] }
  assert.deepEqual([await again({ primary: first, fallback: codex }), asked], [[1, 'done', 'the', 'm'], []])
  load('the', 'cat > /dev/null; exit 3')
  assert.deepEqual([await again({ primary: first, fallback: codex }), asked], [[1, 'done', 'codex', 'gpt-6.3-astra'], [['gpt-6.3-astra', 'high']]])
  load('kia', works('xong'))
  assert.deepEqual(await again({ primary: first, fallback: { ...first, model: 'kia:n' } }), [1, 'done', 'kia', 'n'])
  assert.deepEqual((await again({ primary: first, fallback: first })).slice(0, 2), [0, 'failed'])
  // Its key may not reach GitHub.
  load('the', works('khoa-rieng-the'))
  rmSync(at('s.json'))
  assert.equal(await sweepOnce(opts), 0)
  assert.deepEqual([shown()[0], shown()[3]], ['failed', 'RESULT.md có khóa hoặc token nên không đăng'])
})

using('GĐ3 gives the job to the vendor of its proposal and names it on Admin', async f => {
  const inner = agent(), asked = []
  const out = await processJob(job(f.main, { model: 'claude:claude-opus-5-6' }), f.cfg, fakes(f, { agent: o => { asked.push([o.model, o.effort]); return inner({ ...o, onProgress() {} }) } }))
  const progress = JSON.parse(readFileSync(join(f.cfg.progressDir, 'ticket-101.json'), 'utf8'))
  assert.deepEqual([out.state, asked, progress.provider, progress.model], ['done', [['claude:claude-opus-5-6', 'high']], 'claude', 'claude-opus-5-6'])
})

test('no text may leave with the key of a vendor, whatever it looks like', () => {
  place(join(vendors, 'khoa'), { 'login/env': 'LA_KEY=Zz9.khoa=la/hoan+toan\nNGAN=abc\n' })
  assert.ok(holdsSecret('khóa là Zz9.khoa=la/hoan+toan đó') && holdsSecret('AIza' + 'x'.repeat(35)) && holdsSecret('sk-ant-oat01-' + 'a1'.repeat(20)))
  assert.ok(!holdsSecret('bảng chữ cái abc, không có khóa'))
  assert.ok(existsSync(join(vendors, 'khoa')))
})
})
