// The gate for the machines. It is the only place they talk to, and they always call it, never the other way round. It is a
// process of its own: Listener and the other bots go on when it stands still. No GitHub key, no queue and no journal is
// ever sent to a machine (MM-52); it gets the folder of one job and gives back the files the Agent left in it.
import { execFile } from 'node:child_process'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { Refused } from '../step-journal/note.mjs'
import { decode, encode, file, look, put, versionOf } from './pack.mjs'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..')
// What a machine needs to work. All of it is in the public repository.
const PROGRAM = ['agent-team/machines/worker.mjs', 'agent-team/machines/checks.mjs', 'agent-team/machines/autostart.mjs', 'agent-team/machines/pack.mjs', 'agent-team/machines/orca.mjs', 'agent-team/machines/orca-cli.mjs', 'agent-team/machines/accounts.mjs', 'agent-team/machines/browser.mjs', 'agent-team/step-journal/note.mjs',
  'listener/gd2-native/codex-agent.mjs', 'listener/gd2-native/mcp-client.mjs', 'listener/gd2-native/microbig-workspace.mjs']
const SMALL = 256 << 10
const HANDED = 5 // a machine that breaks down again and again over the same job
const GIT = process.env.MICROBIG_GIT || 'git'

export function program() {
  const tep = PROGRAM.map(path => file(ROOT, path))
  return { ban: versionOf(tep), tep }
}
export const installer = () => readFileSync(join(ROOT, 'agent-team/machines/install.mjs'))

/** The files of a job a machine may send back. The rest of the folder is ours. */
export function returns(bo_qua) {
  const skip = new RegExp(bo_qua)
  return path => path === 'RESULT.json' || /^journal\/buoc-\d{1,3}\.md$/.test(path) || /^(?:evidence|logs)\/[^/]+$/.test(path)
    || (path.startsWith('repo/') && !path.slice(5).split('/').some((_, i, parts) => skip.test(parts.slice(0, i + 1).join('/'))))
}
/** The files a machine is given. */
const gives = bo_qua => {
  const skip = new RegExp(bo_qua)
  return path => !path.startsWith('logs') && !/\.dang-ghi$/.test(path) && !(path.startsWith('repo/') && skip.test(path.slice(5)))
}

/** The version the changes in the copy are compared with: [path, base64, runs] of every file that was changed or deleted, and
 *  [path, null] of one of `given` that is new. Our own .git, which no machine can write to. */
async function originals(repo, tep, allowed, chay) {
  if (!existsSync(join(repo, '.git'))) return []
  const git = async args => (await promisify(execFile)(GIT, ['-c', 'core.fsmonitor=false', '-c', 'core.quotepath=false', ...args], { cwd: repo, encoding: 'buffer', maxBuffer: 64 << 20 })).stdout
  const lines = async args => (await git(args)).toString('utf8').split('\0').filter(Boolean)
  const known = new Map((await lines(['ls-tree', '-r', '-z', 'HEAD'])).map(line => [line.slice(line.indexOf('\t') + 1), line.slice(0, 6)]))
  const list = [], mode = path => Number(chay ? chay.has(path) : known.get(path) === '100755')
  for (const item of tep) {
    if (!item[0].startsWith('repo/')) continue
    const path = item[0].slice(5)
    if (!known.has(path)) list.push([path, null])
    else if (item[2] === null) item[2] = mode(path)
  }
  for (const path of await lines(['diff', '--name-only', '--no-renames', '-z', 'HEAD'])) {
    if (allowed('repo/' + path) && ['100644', '100755'].includes(known.get(path))) list.push([path, (await git(['show', 'HEAD:' + path])).toString('base64'), mode(path)])
  }
  return list
}

/** Windows PowerShell puts a mark at the start of a file it writes (EF BB BF, in base64 always the first four signs). The reader of
 *  the result refuses it, although nothing is wrong with the answer. */
const plain = item => Array.isArray(item) && item[0] === 'RESULT.json' && String(item[1]).startsWith('77u/') ? [item[0], item[1].slice(4), item[2]] : item

/** The jobs that machines work on now. Only in memory: after a restart the ticket starts again from its last saved step. */
export function desk({ machines, log = () => {} }) {
  const jobs = new Map()
  const end = (ten, id, answer) => {
    const job = jobs.get(ten)
    if (!job || job.id !== id) return
    jobs.delete(ten)
    try { machines.working(ten, null) } catch (error) { log(error.message) }
    job.answer(answer)
  }
  return {
    /** `job`: { id, ten, dir, model, effort, prompt, cai_dat, chuan_bi, bo_qua }. `events` and `answer` tell the one who gave it. */
    give(ten, job, { events, answer }) {
      if (jobs.has(ten)) return answer({ loi: { message: 'machine_busy' } })
      jobs.set(ten, { ...job, chay: job.chay && new Set(job.chay), events, answer, handed: 0, marks: new Set(), saved: 0, told: 0, allowed: returns(job.bo_qua) })
    },
    /** Nobody wants it any more. The one who gave it hears that too: it may still wait for an answer. */
    drop(ten, id) { const job = jobs.get(ten); if (job && (id === undefined || job.id === id)) end(ten, job.id, { huy: true }) },
    has: ten => jobs.has(ten),
    of: ten => { const job = jobs.get(ten); return job ? { id: job.id, saved: job.saved } : null },

    /** The whole folder as it is now, so a machine that was switched off goes on with what had arrived. */
    async hand(ten, id) {
      const job = jobs.get(ten)
      if (job?.id !== id) throw new Refused('gone', 'Việc này không còn.')
      if (++job.handed > HANDED) { end(ten, id, { loi: { message: 'machine_failed', reason: `Máy ${ten} dừng giữa chừng ${HANDED} lần ở cùng một việc.` } }); throw new Refused('gone', 'Việc này không còn.') }
      const luot = job.handed, wanted = gives(job.bo_qua), tep = [...look(job.dir, wanted, undefined, { last: true }).keys()].map(path => file(job.dir, path))
      const { ten: name, model, effort, prompt, cai_dat, chuan_bi, bo_qua, dir } = job
      // `luot`: which start of this job it is. Two programs on one machine, or an old one that comes back, must not mix their files.
      const goc = await originals(join(dir, 'repo'), tep, job.allowed, job.chay)
      if (jobs.get(ten) !== job || job.handed !== luot) throw new Refused('gone', 'Việc này không còn.')
      return { id, luot, ten: name, dir, model, effort, prompt, cai_dat, chuan_bi, bo_qua, tep, goc }
    },

    /** What the Agent has done since. The code arrives before the note about it, so a step is saved with its own code. */
    take(ten, id, { luot, dau = [], su_kien = [], tep = [], xoa = [], xong }) {
      const job = jobs.get(ten)
      if (job?.id !== id || !job.handed || luot !== job.handed) throw new Refused('gone', 'Việc này không còn.')
      if (!Array.isArray(tep) || !tep.every(item => Array.isArray(item) && typeof item[0] === 'string') ||
          !Array.isArray(dau) || !dau.every(item => Array.isArray(item) && item.length === 2)) throw new Refused('pack', 'Gói dữ liệu sai dạng.')
      // On Windows a later inspection of the files cannot detect a chmod from another machine.
      if (process.platform === 'win32' && job.chay) for (const [path, , runs] of tep) {
        if (path.startsWith('repo/') && runs != null && Boolean(runs) !== job.chay.has(path.slice(5))) throw new Refused('pack', 'Bản sửa không thể đổi quyền chạy của ' + path.slice(5, 85))
      }
      const note = path => path.startsWith('journal/'), sorted = { tep: tep.map(plain).sort((a, b) => note(a[0]) - note(b[0])), xoa }
      put(job.dir, sorted, job.allowed)
      const events = Array.isArray(su_kien) ? su_kien.filter(event => event && typeof event === 'object').slice(0, 500) : []
      if (events.length) {
        job.events(events)
        if (Date.now() - job.told > 3000) { job.told = Date.now(); machines.working(ten, { viec: job.id, chi_tiet: String(events.at(-1).detail || events.at(-1).action || '').slice(0, 160), luc: job.told }) }
      }
      if (xong) {
        const { loi, ket_qua } = xong, text = value => typeof value === 'string' ? value.slice(0, 2000) : undefined
        const usage = Object.fromEntries(['model_calls', 'tokens_in', 'cache_hit_tokens', 'tokens_out', 'reasoning_tokens'].map(name => [name, Math.max(0, Number(ket_qua?.usage?.[name]) || 0)]))
        end(ten, id, loi ? { loi: { message: text(loi.message) || 'machine_error', reason: text(loi.reason), quota: loi.quota === true, resetAt: Number(loi.resetAt) || null } } : { ket_qua: { usage } })
        return { tep: [] }
      }
      return { tep: this.answers(job, new Map(dau)) }
    },
    /** What our journal wrote next to a note: saved, or what has to be corrected. `there`: what the machine says it has. An
     *  answer that got lost is given again, because the Agent waits for it. */
    answers(job, there) {
      const folder = join(job.dir, 'journal'), found = []
      for (const name of existsSync(folder) ? readdirSync(folder) : []) {
        if (!/^buoc-\d{1,3}\.(?:ok|sua)$/.test(name)) continue
        const [, data] = file(folder, name)
        if (name.endsWith('.ok') && !job.marks.has(name + data)) { job.marks.add(name + data); job.saved++ }
        if (there.get('journal/' + name) !== data) found.push(['journal/' + name, data, 0])
      }
      return found
    },
  }
}

const body = async (request, limit) => {
  const parts = []
  let size = 0
  for await (const part of request) { size += part.length; if (size > limit) throw new Refused('pack', 'Gói dữ liệu quá lớn.'); parts.push(part) }
  return size ? decode(Buffer.concat(parts), limit === SMALL ? SMALL * 8 : undefined) : {}
}
const clean = (value, max = 120) => typeof value === 'string' ? value.replace(/[\p{Cc}\p{Cf}]/gu, ' ').trim().slice(0, max) : ''
/** What a machine says about itself is shown to the Owner as text, never more than this. */
const about = value => ({ ten_may: clean(value?.ten_may, 80) || 'không rõ', he: clean(value?.he, 20), he_dieu_hanh: clean(value?.he_dieu_hanh) || 'không rõ', tai_khoan: clean(value?.tai_khoan, 80), dia_con: Number.isFinite(value?.dia_con) ? value.dia_con : null, orca: clean(value?.orca, 40), ai: clean(value?.ai, 80), ban: clean(value?.ban, 20) })
const results = value => (Array.isArray(value) ? value.slice(0, 20) : []).map(item => ({ ma: clean(item?.ma, 30), ten: clean(item?.ten, 60), dat: typeof item?.dat === 'boolean' ? item.dat : null, bat_buoc: item?.bat_buoc === true, ghi_chu: clean(item?.ghi_chu, 300) })).filter(item => item.ma)

/** The sign-ins of a machine: what the Owner has to know to choose, already shortened there. */
const signIns = value => (Array.isArray(value) ? value.slice(0, 40) : []).map(item => ({ hang: clean(item?.hang, 20), id: clean(item?.id, 60), ten: clean(item?.ten, 40), goi: clean(item?.goi, 40),
  dung: Number.isFinite(item?.dung) ? Math.max(0, Math.min(100, Math.round(item.dung))) : null, moi: Number.isFinite(item?.moi) ? item.moi : null, chon: item?.chon === true })).filter(item => item.hang && item.id)

export function gateServer({ machines, desk, log = console.error }) {
  const code = program(), answers = {
    'POST /ghi-ten': async request => {
      const { ma, khoa, that, kiem } = await body(request, SMALL)
      return { ten: machines.enrol({ ma, khoa, that: about(that), kiem: results(kiem) }) }
    },
    'POST /nhip': async (request, machine) => {
      const { kiem, that, viec, tai_khoan } = await body(request, SMALL), job = desk.of(machine.ten)
      const now = machines.seen(machine.ten, { ...(kiem ? { kiem: results(kiem) } : {}), ...(that ? { that: about(that) } : {}), ...(tai_khoan ? { tai_khoan: signIns(tai_khoan) } : {}) })
      // A machine is only checked again when it has nothing to do: its Agent uses the same disk and the same login.
      return { trang_thai: now.trang_thai, kiem_lai: now.kiem_lai === 1 && !job, viec: job && viec !== job.id ? job.id : null, ban: code.ban, tat: now.tat || [] }
    },
  }
  const server = createServer(async (request, response) => {
    const reply = async (status, value, type = 'application/octet-stream') => { const data = Buffer.isBuffer(value) ? value : await encode(value); response.writeHead(status, { 'Content-Type': type, 'Content-Length': data.length, 'Cache-Control': 'no-store' }); response.end(data) }
    try {
      const path = new URL(request.url, 'http://gate').pathname, name = `${request.method} ${path}`
      if (name === 'GET /cai.mjs') return await reply(200, installer(), 'text/javascript; charset=utf-8')
      if (name === 'GET /chuong-trinh') return await reply(200, code)
      if (name === 'POST /ghi-ten') return await reply(200, await answers[name](request))
      const machine = machines.byKey(/^Bearer ([\w-]+)$/.exec(request.headers.authorization || '')?.[1])
      if (!machine) return await reply(401, { loi: 'Máy này không còn quyền kết nối.' })
      const [, id] = /^\/viec\/([\w-]{1,40})$/.exec(path) || []
      if (id && request.method === 'GET') { machines.seen(machine.ten); return await reply(200, await desk.hand(machine.ten, id)) }
      if (id && request.method === 'POST') { const given = await body(request); machines.seen(machine.ten); return await reply(200, desk.take(machine.ten, id, given)) }
      if (!answers[name]) return await reply(404, { loi: 'Không có đường dẫn này.' })
      return await reply(200, await answers[name](request, machine))
    } catch (error) {
      if (!(error instanceof Refused)) log(`[cong-may] ${error.stack}`)
      request.resume()
      try { await reply(error instanceof Refused ? error.code === 'gone' ? 410 : 400 : 500, { ma: error.code, loi: error instanceof Refused ? error.message : 'Cổng máy gặp lỗi.' }) } catch { response.destroy() }
    }
  })
  server.requestTimeout = 600000 // a slow line may need long for a large copy
  return server
}

/** The gate speaks plain HTTP. Tailscale encrypts it on the way; on any other network the keys could be read. */
export function gateAddress({ dia_chi, cong, url } = {}) {
  if (!Number.isInteger(cong) || cong < 1024 || cong > 65535) throw new Error('cong_may.cong phải là số cổng từ 1024 đến 65535.')
  const [a, b] = String(dia_chi).split('.').map(Number)
  const local = /^127\.\d+\.\d+\.\d+$/.test(dia_chi), tailscale = /^100\.\d+\.\d+\.\d+$/.test(dia_chi) && a === 100 && b >= 64 && b <= 127
  if (!local && !tailscale) throw new Error('cong_may.dia_chi phải là địa chỉ Tailscale (100.64.0.0 đến 100.127.255.255) hoặc 127.0.0.1.')
  if (url !== undefined && !/^https:\/\/[\w.-]+(?::\d+)?$/.test(url)) throw new Error('cong_may.url phải là địa chỉ https, không có đường dẫn.')
  return { host: dia_chi, port: cong, url: url ?? `http://${dia_chi}:${cong}` }
}

/** One look at all machines: who may get work, who is leaving, who has to try the sample. Started again and again. `waits` is its own memory. */
export function tend({ team, machines, desk, children, sample, cancelSample, waits }, now = Date.now()) {
  const busy = new Map(team.list('dang-lam').map(ticket => [ticket.may, ticket]))
  for (const { ten, trang_thai, noi, kiem_lai, luc } of machines.list(now)) {
    if (['cho-cai', 'cho-duyet', 'da-go'].includes(trang_thai)) continue
    const ticket = busy.get(ten), ready = trang_thai === 'san-sang' && !kiem_lai
    if (noi && (ready || ticket)) team.beat(ten, luc, ready) // when it was really there, or it would count as connected for twice as long
    else team.machineReady(ten, ready)
    if (trang_thai === 'dang-go') {
      const job = desk.of(ten)
      if (ticket) {
        if (!waits.has(ten)) waits.set(ten, job?.saved ?? 0)
        // EC-56: until the next step is saved, or at once when there is nothing to wait for.
        const atOnce = machines.leaving().find(item => item.ten === ten)?.go_ngay
        if (noi && !atOnce && children.has(ten) && job && job.saved <= waits.get(ten)) continue
        try { team.event('dieu-phoi', ticket.id, 'mat-may', { ly_do: `Owner gỡ máy ${ten}.` }, undefined, undefined, [], ticket.vao) } catch (error) { if (error instanceof Refused) continue; throw error }
      }
      children.stop(ten)
      cancelSample?.(ten)
      desk.drop(ten)
      waits.delete(ten)
      machines.removed(ten)
      team.forgetMachine(ten)
    } else if (ready || ticket) children.start(ten)
    else {
      children.stop(ten) // without a ticket it holds nothing, and stopping a bot is always safe
      if (trang_thai === 'dang-thu' && noi && !desk.has(ten)) sample(ten)
    }
  }
}
