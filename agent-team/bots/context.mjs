// What the bots of one project share. Everything that runs an Agent, prepares the source or judges a fix comes from
// listener/gd2-native, read only: this system adds the roles, the queue and the journal around it.
import { createHash, randomBytes } from 'node:crypto'
import { copyFileSync, existsSync, lstatSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { splitModel } from '../../listener/gd2-native/codex-agent.mjs'
import { createProgressTracker, recordUsage } from '../../listener/gd2-native/gd2-runner.mjs'
import { refreshSource } from '../../listener/gd2-native/microbig-gd2.mjs'
import { sandboxed } from '../../listener/gd2-native/microbig-gd3.mjs'
import { projectToken, REPO, syncMirror } from '../../listener/gd2-native/microbig-workspace.mjs'
import { uploadEvidenceImages } from '../../listener/gd2-native/publish.mjs'
import { stageModels } from '../../listener/gd2-native/stage-settings.mjs'
import { holdsSecret, runAgent } from '../../listener/gd2-native/vendor-agent.mjs'
import { Refused } from '../step-journal/note.mjs'
import { askGitHub } from './github.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const GUIDES = join(HERE, '..', '..', 'listener', 'gd2-native')
export const FOREVER = 2 ** 31 - 1 // the longest a timer of Node can wait: work has no time limit (MM-26)

/** What microbig-sandbox.sh has to know: the folders of this system, never those of tg-triage. */
export const sandboxEnv = ({ cfg }) => ({ MICROBIG_DATA: cfg.data, GD2_TICKETS_ROOT: cfg.tickets, GD2_CODEX_BIN: cfg.sandbox })

/** `home` belongs to this system alone. The settings of the Owner (models) are read where Admin keeps them. */
export function context({ home, team, project = 'microbig', models, routes, sandbox = '', quota = {}, deps = {} }) {
  const cfg = { jobs: join(home, 'jobs'), progressDir: join(home, 'progress', 'dev'), usage: join(home, 'usage.jsonl'), data: join(home, 'data'), tickets: join(home, 'tickets'), routes, sandbox }
  for (const dir of [cfg.jobs, cfg.data, cfg.tickets, join(home, 'fixes'), join(home, 'evidence')]) mkdirSync(dir, { recursive: true, mode: 0o700 })
  return {
    home, team, project, models, quota, cfg, repo: REPO, journal: join(home, 'journal'), mirror: join(cfg.data, 'main.git'), sources: join(cfg.data, 'source'),
    deps: {
      agent: runAgent, sync: syncMirror, token: () => projectToken(routes), refresh: refreshSource, upload: uploadEvidenceImages, github: askGitHub,
      run: (work, cwd, command, extra) => sandboxed(sandbox, work, cwd, command, extra),
      install: (work, folder, must) => must(folder, ['npm', 'ci', '--no-audit', '--no-fund'], 15), ...deps,
    },
  }
}

export const guide = name => readFileSync(join(existsSync(join(HERE, name)) ? HERE : GUIDES, name), 'utf8')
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
  const dir = join(ctx.cfg.tickets, 'bug', 'ticket-' + ticket.so), given = join(dir, 'context')
  mkdirSync(given, { recursive: true })
  mkdirSync(join(dir, 'evidence'), { recursive: true })
  const history = ctx.team.history(ticket.id), of = (...names) => history.filter(event => names.includes(event.su_kien))
  const put = (name, text) => text.trim() ? writeFileSync(join(given, name), text.trim() + '\n', { mode: 0o600 }) : rmSync(join(given, name), { force: true })
  put('messages.md', [ticket.noi_dung, ...of('bo-sung', 'khach-tra-loi').map(event => event.du_lieu.noi_dung)].join('\n\n---\n\n'))
  put('request.md', [`# ${ticket.tieu_de}`, ...(ticket.tieu_chi ? ['## Tiêu chí nghiệm thu', ticket.tieu_chi.map(line => '- ' + line).join('\n')] : []),
    ...of('khong-tai-hien').slice(-1).map(event => '## Lần tái hiện trước không thành\n' + event.du_lieu.ly_do)].join('\n\n'))
  put('owner.md', of('tra-loi', 'tra-lai', 'duyet').map(event => event.du_lieu.noi_dung || event.du_lieu.ly_do).filter(Boolean).map((text, i) => `### Lần ${i + 1}\n${text}`).join('\n\n'))
  // The pictures of the customer, where the guides look for them.
  const pictures = join(given, 'telegram')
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
export async function session(ctx, claim, { bot, order, guides, results, source = true }) {
  const { ticket } = claim, dir = await ticketFolder(ctx, ticket), began = Date.now()
  for (const name of results) rmSync(join(dir, name), { recursive: true, force: true })
  if (source) await ctx.deps.refresh({ mirror: ctx.mirror, sources: ctx.sources, token: ctx.deps.token(), remote: ctx.remote })
  const { model, effort } = modelFor(ctx, 'analysis')
  const progress = createProgressTracker({ key: String(ticket.id), ticketDir: dir, task: { repo: ctx.repo, issueNumber: ticket.so, intent: bot } }, began, join(ctx.home, 'progress', bot), 'Chuẩn bị')
  const text = name => { const data = left(join(dir, 'context'), name); return data ? `\n## context/${name}\n${data}` : '' }
  let usage, state = 'failed'
  try {
    const run = await whileHeld(ctx, claim, signal => ctx.deps.agent({
      ticketDir: dir, model, effort, storageState: null, staffSession: null, codexBin: ctx.cfg.sandbox, timeoutMs: FOREVER, signal,
      prompt: [...guides.map(guide), '\n---\n# Việc hiện tại', `- **Thư mục:** \`${dir}\``, `- **Ticket:** \`${ctx.repo}#${ticket.so}\``, text('request.md'), text('messages.md'), text('owner.md'), '\n' + order].join('\n'),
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
    spend(ctx, ticket, bot, model, usage, began, state)
  }
}
