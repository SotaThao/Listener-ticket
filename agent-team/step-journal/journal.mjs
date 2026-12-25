#!/usr/bin/env node
// Coordinator: init, open, serve, push, status.   Agent: step, resume, show, close. See Docs/02-engineering/step-journal-116_*.md
import { spawn } from 'node:child_process'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'
import { Refused } from './note.mjs'
import { restore, take } from './snapshot.mjs'

const SELF = fileURLToPath(import.meta.url)
const store = () => import('./store.mjs') // an Agent's machine does not need it

/** One request to the store, through the command the coordinator put into the session: ssh, or this program itself. */
export function ask(session, request) {
  return new Promise((resolve, reject) => {
    const [command, ...args] = session.store
    const lost = why => new Refused('unreachable', `Không gửi được đến nơi lưu nhật ký (${why}). Bước này CHƯA được lưu.`)
    const child = spawn(command, args, { stdio: ['pipe', 'pipe', 'inherit'], windowsHide: true })
    const out = []
    child.stdout.on('data', data => out.push(data))
    child.stdin.on('error', () => {})
    child.on('error', error => reject(lost(error.code)))
    child.on('close', code => {
      let reply
      try { reply = JSON.parse(Buffer.concat(out)) } catch { return reject(lost('mã ' + code)) }
      reply?.ok ? resolve(reply) : reject(new Refused(reply?.code || 'store', reply?.message || 'Nơi lưu trả lời không rõ.'))
    })
    child.stdin.end(JSON.stringify({ ...request, ticket: session.ticket, token: session.token }))
  })
}

async function readInput(limit) {
  const parts = []
  let size = 0
  for await (const part of process.stdin) {
    if ((size += part.length) > limit) return ''
    parts.push(part)
  }
  return Buffer.concat(parts).toString('utf8')
}

const COMMANDS = {
  async init({ home, project, remote, client }) {
    await (await store()).init({ home, project, remote, client: client && JSON.parse(client) })
    console.log(`Đã tạo nhật ký ${project} tại ${home}`)
  },
  async open({ home, ticket, title, year, base, machine, agent, model, out }) {
    const { open, configOf } = await store()
    if (!out) throw new Refused('usage', 'Thiếu --out: nơi ghi tệp phiên cho agent.')
    const { project, client } = configOf(home)
    const { buoc_moi_nhat, ...lease } = await open(home, { ticket: Number(ticket), title, year: year && Number(year), base, machine, agent, model })
    writeFileSync(out, JSON.stringify({ project, ...lease, store: client || [process.execPath, SELF, 'serve', '--home', home] }, null, 2) + '\n', { mode: 0o600 })
    console.log(`Ticket ${ticket}, lượt ${lease.luot}. ` + (buoc_moi_nhat ? `Làm tiếp sau bước ${buoc_moi_nhat}.` : 'Chưa có bước nào.'))
  },
  async serve({ home }) {
    const { answer, REQUEST_LIMIT } = await store()
    const reply = await answer(home, await readInput(REQUEST_LIMIT))
    process.stdout.write(JSON.stringify(reply) + '\n')
    // GitHub follows by itself. The Agent waits for this machine only.
    if (reply.buoc && !reply.lap_lai || reply.so_buoc) spawn(process.execPath, [SELF, 'push', '--home', home], { detached: true, stdio: 'ignore', windowsHide: true }).unref()
  },
  async push({ home }) {
    const { chua_day, error } = await (await store()).push(home)
    if (error) throw new Refused('push', `Còn ${chua_day} thay đổi chưa lên GitHub: ${error}`)
    console.log('GitHub đã có đủ nhật ký.')
  },
  async status({ home }) {
    console.log(JSON.stringify(await (await store()).status(home), null, 2))
  },

  async step({ session, note, result, error }) {
    if (!note) throw new Refused('usage', 'Thiếu --note: tệp nhật ký của bước.')
    const { cay, patch } = await take('.', session.base)
    const reply = await ask(session, { op: 'put', note: readFileSync(note, 'utf8'), trang_thai: result, loai_loi: error, cay, patch: patch.toString('base64') })
    console.log(`Đã lưu bước ${reply.buoc}.` + (reply.lap_lai ? ' Bước này đã được lưu từ lần trước.' : '') + ' Có thể làm bước tiếp theo.')
  },
  async resume({ session }) {
    const saved = await ask(session, { op: 'get' })
    if (!saved.buoc) return console.log('Ticket chưa có bước nào. Bắt đầu từ phiếu đã duyệt.')
    await restore('.', { ...saved, patch: Buffer.from(saved.patch, 'base64') })
    console.log(`${saved.tom_tat}\n---\nĐã dựng lại code đến hết bước ${saved.buoc}. Kiểm lại bước này, rồi lưu một bước với --result nhan-tiep trước khi làm tiếp.`)
  },
  async show({ session, step }) {
    const saved = await ask(session, { op: 'get', ...(step ? { buoc: Number(step) } : {}) })
    console.log(step ? saved.text : saved.tom_tat || 'Ticket chưa có bước nào.')
  },
  async close({ session, note, pr, keywords }) {
    if (!note) throw new Refused('usage', 'Thiếu --note: tệp kết luận.')
    const { so_buoc } = await ask(session, { op: 'close', note: readFileSync(note, 'utf8'), pr: pr ? Number(pr) : null, tu_khoa: (keywords || '').split(',').map(w => w.trim()).filter(Boolean) })
    console.log(`Đã lưu kết luận sau ${so_buoc} bước.`)
  },
}

async function main(argv) {
  const text = { type: 'string' }
  const { positionals: [name], values } = parseArgs({ args: argv, allowPositionals: true, options: Object.fromEntries(
    ['home', 'project', 'remote', 'client', 'ticket', 'title', 'year', 'base', 'machine', 'agent', 'model', 'out', 'session', 'note', 'result', 'error', 'step', 'pr', 'keywords'].map(key => [key, text])) })
  if (!Object.hasOwn(COMMANDS, name ?? '')) throw new Refused('usage', 'Lệnh: ' + Object.keys(COMMANDS).join(', '))
  values.home ||= process.env.STEP_JOURNAL_HOME || join(homedir(), '.step-journal')
  if (['step', 'resume', 'show', 'close'].includes(name)) {
    const file = values.session || process.env.STEP_JOURNAL_SESSION
    if (!file) throw new Refused('usage', 'Thiếu tệp phiên: --session hoặc STEP_JOURNAL_SESSION.')
    values.session = JSON.parse(readFileSync(file, 'utf8'))
  }
  await COMMANDS[name](values)
}

if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(SELF)) {
  main(process.argv.slice(2)).catch(error => {
    console.error(error instanceof Refused ? error.message : 'Lỗi: ' + error.message)
    process.exitCode = error.code === 'stale' || error.code === 'closed' ? 3 : 1 // 3: stop working on this ticket
  })
}
