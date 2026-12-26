// What the bots share. A bot is a role and serves every project; `of` gives it what belongs to the project of its ticket.
import { createHash, randomBytes } from 'node:crypto'
import { copyFileSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { criterionLines, isPeerReturn, notesOf, noteText, validateNotes } from '../core/contracts.mjs'
import { readProject } from '../core/projects.mjs'
import { Refused } from '../step-journal/note.mjs'
import { askGitHub } from './github.mjs'
import { handoffDocs } from './handoff.mjs'
import { createProgressTracker, exportTree, holdsSecret, recordUsage, runAgent, sandboxed, splitModel, stageModels, syncMirror, tokenOf, uploadEvidenceImages } from './tg-triage.mjs'

const ROLES = join(dirname(fileURLToPath(import.meta.url)), '..', 'roles')
export const FOREVER = 2 ** 31 - 1 // the longest a timer of Node can wait: work has no time limit (MM-26)

/** `home` belongs to this system alone. The settings of the Owner (models) are read where Admin keeps them.
 *  `journals`: where the journal of each project is pushed to, by its code. */
export function context({ home, team, models, routes, sandbox = '', quota = {}, journals = {}, deps = {} }) {
  const cfg = { jobs: join(home, 'jobs'), usage: join(home, 'usage.jsonl'), data: join(home, 'data'), tickets: join(home, 'tickets'), routes, sandbox }
  for (const dir of [cfg.jobs, join(cfg.data, 'work'), cfg.tickets, join(home, 'fixes')]) mkdirSync(dir, { recursive: true, mode: 0o700 })
  const shared = {
    home, team, models, quota, cfg,
    deps: {
      agent: runAgent, sync: syncMirror, token: project => tokenOf(routes, project), upload: uploadEvidenceImages, github: askGitHub,
      run: (work, cwd, command, extra) => sandboxed(sandbox, work, cwd, command, extra),
      install: (work, folder, install) => install(), ...deps,
    },
  }
  /** The same bot for one project. The profile is read again each time: projects may be added and changed while the bots run. */
  shared.of = ma => {
    const project = readProject(home, ma), folder = join(home, 'projects', ma), mirror = join(folder, 'main.git')
    mkdirSync(folder, { recursive: true, mode: 0o700 })
    const ctx = { ...shared, project, repo: project.repo, mirror, journal: join(folder, 'journal'), evidence: join(folder, 'evidence'), journalAt: journals[ma], progress: bot => join(folder, 'progress', bot) }
    ctx.token = () => ctx.deps.token(project)
    /** Bring our copy of the source to the newest main and return its commit. */
    ctx.sync = () => ctx.deps.sync({ mirror, token: ctx.token(), remote: project.remote })
    return ctx
  }
  return shared
}

export const guide = name => readFileSync(join(ROLES, name), 'utf8')
export const roleGuide = guides => ['TEAM.md', ...guides].map(guide).join('\n')
/** Team, role, project and ticket. Listener uses the same team rules before there is a ticket. */
export const brief = (ctx, guides, dir, ticket, ...more) => [roleGuide(guides), `\n---\n# Dự án: ${ctx.project.ten}`, `- **Kho mã:** \`${ctx.repo}\``, `- **Website đang chạy:** ${ctx.project.trang_that}`, '', ctx.project.mo_ta,
  '\n---\n# Việc hiện tại', `- **Thư mục:** \`${dir}\``, `- **Ticket:** \`${ctx.repo}#${ticket.so}\` · ${ticket.tieu_de}`,
  ...['request.md', 'messages.md', 'owner.md', 'cau-hoi.md', 'luu-y.md'].map(name => { const data = left(join(dir, 'context'), name); return data ? `\n## context/${name}\n${data}` : '' }), ...more].join('\n')
export const newId = (ticket, kind) => `${ticket.so}-${kind}-${randomBytes(8).toString('hex')}`
/** The model the Owner picked on Admin for this kind of work: 'analysis' or 'execution'. */
export const modelFor = (ctx, stage) => stageModels(ctx.models, stage).primary

/** A file an Agent left. Its folder is open to it, so a link to something of ours must not be followed. */
export function left(dir, name, limit = 200000) {
  const file = join(dir, name), info = lstatSync(file, { throwIfNoEntry: false })
  if (!info?.isFile() || info.size > limit) return null
  return readFileSync(file)
}
export function answerOf(dir, name) {
  let value
  try { value = JSON.parse(left(dir, name)) } catch { /* the same as none */ }
  if (!value || typeof value !== 'object') throw new Refused('result', `Agent không để lại ${name} đọc được.`)
  validateNotes(value.luu_y)
  if (holdsSecret(JSON.stringify(value))) throw new Refused('secret', `${name} có khóa hoặc token.`)
  return value
}
export const words = (value, max = 1200) => typeof value === 'string' ? value.replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g, '').trim().slice(0, max) : ''
export const wordList = (value, max = 12) => Array.isArray(value) ? value.map(item => words(item, 1200)).filter(Boolean).slice(0, max) : []

const fixFile = (ctx, id) => join(ctx.home, 'fixes', id + '.json')
const hashOf = fix => createHash('sha256').update(JSON.stringify([fix.main, Object.entries(fix.files).sort()])).digest('hex')
export function saveFix(ctx, fix) {
  const file = fixFile(ctx, fix.id)
  writeFileSync(file + '.tmp', JSON.stringify(fix, null, 2) + '\n', { mode: 0o600 })
  renameSync(file + '.tmp', file)
  return `${fix.id}@${hashOf(fix)}`
}
/** The fix a ticket names, unchanged since DEV handed it over. What QA accepts is what gets delivered. */
export function loadFix(ctx, ticket) {
  const [id, hash] = (ticket.ban_sua || '').split('@')
  if (!/^\d+-(?:fix|repair)-[0-9a-f]{16}$/.test(id) || !existsSync(fixFile(ctx, id))) throw new Refused('fix', 'Không tìm thấy bản sửa của ticket.')
  const fix = JSON.parse(readFileSync(fixFile(ctx, id), 'utf8'))
  if (hashOf(fix) !== hash) throw new Refused('fix', 'Bản sửa đã bị thay đổi sau khi DEV giao.')
  return fix
}

const folderOf = (ctx, ticket) => join(ctx.cfg.tickets, ticket.du_an, 'ticket-' + ticket.so)

/** Replace the entire generated set. A new fix must retire the previous verdict, even on another machine. */
function writeHandoff(ctx, ticket, history) {
  const given = join(folderOf(ctx, ticket), 'context'), dir = join(given, 'ban-giao')
  const cho = ['dang-tai-hien', 'dang-kiem'].includes(ticket.trang_thai) ? 'qa' : undefined
  const docs = handoffDocs(ticket, history, { cho })
  mkdirSync(given, { recursive: true })
  if (!lstatSync(given).isDirectory()) throw new Refused('context', 'Thư mục context không hợp lệ.')
  rmSync(dir, { recursive: true, force: true })
  mkdirSync(dir, { mode: 0o700 })
  for (const [name, body] of Object.entries(docs)) writeFileSync(join(dir, name), body, { mode: 0o600, flag: 'wx' })
}

/** Refresh after the event as well: there may be no further Agent (waiting for approval, PR or end of ticket). */
export const sender = (ctx, claim, by, luu_y) => (event, data, taken) => {
  const ticket = ctx.team.event(by, claim.id, event, luu_y === undefined ? data : { ...data, luu_y }, claim.key, undefined, taken)
  // The event is already committed. A failed export must never make Listener repeat a customer's message.
  if (event !== 'bat-dau') {
    try { writeHandoff(ctx, ticket, ctx.team.history(ticket.id)) }
    catch (error) { console.error(`[${by}] ${ticket.du_an}#${ticket.so} chưa ghi được tài liệu bàn giao: ${error.message}`) }
  }
  return ticket
}

/** The folder of a ticket as the guides describe it. Rebuilt from the queue every time, so it always says what is known now. */
export async function ticketFolder(ctx, ticket) {
  const dir = folderOf(ctx, ticket), given = join(dir, 'context')
  mkdirSync(join(dir, 'evidence'), { recursive: true })
  const history = ctx.team.history(ticket.id), of = (...names) => history.filter(event => names.includes(event.su_kien))
  writeHandoff(ctx, ticket, history)
  const put = (name, text) => text.trim() ? writeFileSync(join(given, name), text.trim() + '\n', { mode: 0o600 }) : rmSync(join(given, name), { force: true })
  const incoming = history.findLast(e => e.tu !== e.den)
  put('luu-y.md', noteText(notesOf(history)))
  put('cau-hoi.md', isPeerReturn(incoming?.su_kien) ? ['## DEV cần làm rõ', incoming.du_lieu.ly_do, incoming.du_lieu.cau_hoi].join('\n\n') : '')
  put('messages.md', [ticket.noi_dung, ...of('bo-sung', 'khach-tra-loi').map(event => event.du_lieu.noi_dung)].join('\n\n---\n\n'))
  put('request.md', [`# ${ticket.tieu_de}`, ...(ticket.tieu_chi ? ['## Tiêu chí nghiệm thu', criterionLines(ticket).join('\n')] : []),
    ...of('khong-tai-hien').slice(-1).map(event => '## Lần tái hiện trước không thành\n' + event.du_lieu.ly_do)].join('\n\n'))
  put('owner.md', of('tra-loi', 'tra-lai', 'duyet').map(event => event.du_lieu.noi_dung || event.du_lieu.ly_do).filter(Boolean).map((text, i) => `### Lần ${i + 1}\n${text}`).join('\n\n'))
  // The pictures of the customer, where the guides look for them.
  const pictures = join(given, 'anh')
  rmSync(pictures, { recursive: true, force: true })
  for (const { anh } of ctx.team.messagesOf(ticket.id)) for (const file of anh) {
    if (existsSync(join(ctx.home, 'anh', file))) { mkdirSync(pictures, { recursive: true }); copyFileSync(join(ctx.home, 'anh', file), join(pictures, file)) }
  }
  writeFileSync(join(dir, 'TASK.md'), `# ${ctx.repo}#${ticket.so}: ${ticket.tieu_de}\n`)
  return dir
}

export const reportOf = (ctx, number) => join(ctx.home, 'tai-hien', `${ctx.project.ma}-${number}`)
/** The report of QA and its pictures, as QA left them. DEV works in the folder of the ticket afterwards, and what it leaves
 *  there must not reach QA as evidence of its own (MM-75). */
export function keepReport(ctx, ticket, dir) {
  const kept = reportOf(ctx, ticket.so), from = join(dir, 'evidence')
  rmSync(kept, { recursive: true, force: true })
  mkdirSync(join(kept, 'evidence'), { recursive: true, mode: 0o700 })
  writeFileSync(join(kept, 'RESULT.md'), left(dir, 'RESULT.md'), { mode: 0o600 })
  if (!lstatSync(from, { throwIfNoEntry: false })?.isDirectory()) return
  for (const name of readdirSync(from)) if (/\.(?:png|jpe?g|webp)$/i.test(name) && lstatSync(join(from, name)).isFile()) copyFileSync(join(from, name), join(kept, 'evidence', name))
}

/** Run `work` with a signal that fires when the ticket is no longer this bot's: the Owner stopped it, or another took over. */
export async function whileHeld(ctx, claim, work, every = 3000) {
  const abort = new AbortController()
  const watch = setInterval(() => { if (!ctx.team.holds(claim)) abort.abort() }, every)
  try {
    return await work(abort.signal)
  } finally {
    clearInterval(watch)
  }
}

export function spend(ctx, ticket, bot, model, usage, began, state) {
  if (!(usage?.tokens_in || usage?.tokens_out)) return
  const now = Date.now()
  recordUsage({ ts: Math.round(now / 1000), stage: bot, phase: bot, ticket_key: String(ticket.id), ticket_ref: `${ctx.repo}#${ticket.so}`, intent: bot, ...splitModel(model),
    latency_ms: now - began, model_calls: usage.model_calls || 0, tokens_in: usage.tokens_in || 0, cache_hit_tokens: usage.cache_hit_tokens || 0,
    tokens_out: usage.tokens_out || 0, reasoning_tokens: usage.reasoning_tokens || 0, published: false, state }, ctx.cfg.usage)
}

/** One Agent session in the folder of a ticket: no code to change, an answer to leave. */
export async function session(ctx, claim, { bot, order, guides, results }) {
  const { ticket } = claim, dir = await ticketFolder(ctx, ticket), began = Date.now()
  for (const name of results) rmSync(join(dir, name), { recursive: true, force: true })
  const copy = join(dir, 'nguon') // of its own, so nothing it does there reaches anybody else
  rmSync(copy, { recursive: true, force: true })
  await exportTree(ctx.mirror, await ctx.sync(), copy)
  const { model, effort } = modelFor(ctx, 'analysis')
  const progress = createProgressTracker({ key: String(ticket.id), ticketDir: dir, task: { repo: ctx.repo, issueNumber: ticket.so, intent: bot } }, began, ctx.progress(bot), 'Chuẩn bị')
  let usage, state = 'failed'
  try {
    const run = await whileHeld(ctx, claim, signal => ctx.deps.agent({
      ticketDir: dir, model, effort, storageState: null, staffSession: null, codexBin: ctx.cfg.sandbox, timeoutMs: FOREVER, signal,
      prompt: brief(ctx, guides, dir, ticket, '\n' + order),
      onProgress: event => { if (event.usage) usage = event.usage; progress.onAgentProgress({ ...event, stage: bot }) },
    }))
    usage = run?.usage || usage
    state = 'done'
    progress.finish('done', { stage: 'done', last_action: 'done', last_detail: 'Hoàn tất' })
    return dir
  } catch (error) {
    progress.finish('failed', { error: error.reason || error.message })
    throw error
  } finally {
    rmSync(copy, { recursive: true, force: true })
    spend(ctx, ticket, bot, model, usage, began, state)
  }
}
