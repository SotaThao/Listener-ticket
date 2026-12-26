// What the bots share. A bot is a role and serves every project; `of` gives it what belongs to the project of its ticket.
import { createHash, randomBytes } from 'node:crypto'
import { copyFileSync, existsSync, lstatSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { readProject } from '../core/projects.mjs'
import { Refused } from '../step-journal/note.mjs'
import { askGitHub } from './github.mjs'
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
/** What an Agent is told: its role, then the project, then the ticket. Only the middle part differs between projects. */
export const brief = (ctx, guides, dir, ticket, ...more) => [...guides.map(guide), `\n---\n# Dự án: ${ctx.project.ten}`, `- **Kho mã:** \`${ctx.repo}\``, `- **Website đang chạy:** ${ctx.project.trang_that}`, '', ctx.project.mo_ta,
  '\n---\n# Việc hiện tại', `- **Thư mục:** \`${dir}\``, `- **Ticket:** \`${ctx.repo}#${ticket.so}\` · ${ticket.tieu_de}`,
  ...['request.md', 'messages.md', 'owner.md'].map(name => { const data = left(join(dir, 'context'), name); return data ? `\n## context/${name}\n${data}` : '' }), ...more].join('\n')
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

/** The folder of a ticket as the guides describe it. Rebuilt from the queue every time, so it always says what is known now. */
export async function ticketFolder(ctx, ticket) {
  const dir = join(ctx.cfg.tickets, ctx.project.ma, 'ticket-' + ticket.so), given = join(dir, 'context')
  mkdirSync(given, { recursive: true })
  mkdirSync(join(dir, 'evidence'), { recursive: true })
  const history = ctx.team.history(ticket.id), of = (...names) => history.filter(event => names.includes(event.su_kien))
  const put = (name, text) => text.trim() ? writeFileSync(join(given, name), text.trim() + '\n', { mode: 0o600 }) : rmSync(join(given, name), { force: true })
  put('messages.md', [ticket.noi_dung, ...of('bo-sung', 'khach-tra-loi').map(event => event.du_lieu.noi_dung)].join('\n\n---\n\n'))
  put('request.md', [`# ${ticket.tieu_de}`, ...(ticket.tieu_chi ? ['## Tiêu chí nghiệm thu', ticket.tieu_chi.map(line => '- ' + line).join('\n')] : []),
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
