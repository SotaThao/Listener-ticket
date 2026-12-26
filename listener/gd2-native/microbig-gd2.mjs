// GĐ2 for Microbig: the GĐ2 runner with Microbig's own role, source, token and account choice.
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, symlinkSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { sweepOnce } from './gd2-runner.mjs'
import { helps, MODELS, stageModels, stageOn, SWITCHES } from './stage-settings.mjs'
import { holdsSecret, runAgent, vendorsFolder } from './vendor-agent.mjs'
import { exportTree, inOrder, projectToken, Refused, REPO, PROJECT_ID, syncMirror, ticketCancelled } from './microbig-workspace.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const strings = (value, max) => Array.isArray(value) && value.length <= max
  && value.every(v => typeof v === 'string' && v.trim() && v.length <= 1200)

/** The Owner approves this file, so its shape is checked here. The Listener checks its paths again. */
export function readPlan(ticketDir) {
  const refuse = why => { throw new Refused('plan', why) }
  const text = value => typeof value === 'string' && value.trim() && value.length <= 1200
  let plan
  try { plan = JSON.parse(readFileSync(join(ticketDir, 'PLAN.json'), 'utf8')) } catch { refuse('PLAN.json thiếu hoặc không đọc được') }
  const ready = plan?.status === 'ready'
  if (!ready && plan?.status !== 'unclear') refuse('status phải là ready hoặc unclear')
  if (!text(plan.summary)) refuse('summary trống hoặc dài quá 1200 ký tự')
  if (!Array.isArray(plan.findings) || plan.findings.length > 6) refuse('findings phải là danh sách, tối đa 6 tệp')
  plan.findings.forEach((f, i) => {
    // Next.js names a folder [[...slug]]: only a whole ".." step leaves the source.
    if (typeof f?.path !== 'string' || !/^[A-Za-z0-9_][A-Za-z0-9_./()[\]-]{0,249}$/.test(f.path) || f.path.split('/').includes('..')) refuse(`đường dẫn tệp thứ ${i + 1} không hợp lệ`)
    if (!text(f.observation)) refuse(`observation của tệp thứ ${i + 1} trống hoặc dài quá 1200 ký tự`)
  })
  for (const key of ['proposed', 'checks', 'questions']) if (!strings(plan[key], 12)) refuse(`${key} phải là danh sách tối đa 12 câu, mỗi câu tối đa 1200 ký tự`)
  // Ready without a file to edit is an answer too: nothing in the code has to change now.
  if (ready && plan.findings.length && !(plan.proposed.length && plan.checks.length)) refuse('ready có tệp cần sửa thì phải có proposed và checks')
  if (!ready && !plan.questions.length) refuse('unclear cần ít nhất một câu hỏi')
  return plan
}

const MESSAGES_LIMIT = 40000
// GĐ1 breaks links and escapes Markdown so the ticket shows them as text. The Agent needs them as they were sent.
const asSent = text => text.replace(/\r/g, '').replace(/\u200b/g, '').replace(/\\([\\`*_[\]()!|])/g, '$1')
  .replace(/&(lt|gt|amp);/g, (_, name) => ({ lt: '<', gt: '>', amp: '&' })[name])

/** What the reporter wrote, word for word: GĐ1 keeps it in the ticket and hands over only a summary. */
export async function originalMessages({ number, token, api = 'https://api.github.com', signal }) {
  const get = async path => {
    let response
    try {
      response = await fetch(`${api}/repos/${REPO}/issues/${number}${path}`, { signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(20000)]) : AbortSignal.timeout(20000),
        headers: { accept: 'application/vnd.github+json', authorization: `Bearer ${token}`, 'user-agent': 'microbig-gd2' } })
    } catch { throw new Refused('messages', 'network') }
    if (!response.ok) throw new Refused('messages', `HTTP ${response.status}`)
    return response.json()
  }
  const issue = await get('')
  const first = /<summary>[^<]*Tin gốc[^<]*<\/summary>([\s\S]*?)<\/details>/.exec(issue.body || '')?.[1] || ''
  // Only what GĐ1 itself added, not what people discuss on the ticket.
  const later = (await get('/comments?per_page=100')).filter(c => c.user?.id === issue.user?.id
    && /^(?:<!-- tg-append:[^>]*-->\s*)?### Bổ sung từ hội thoại Telegram/.test(c.body || '')).map(c => c.body)
  return asSent([first, ...later].map(part => part.trim()).filter(Boolean).join('\n\n')).slice(0, MESSAGES_LIMIT)
}

/** What the Owner answered on Admin. Only the report script writes this file, so nobody on Telegram or GitHub can pose as the Owner. */
export function ownerAnswers(state, number) {
  try {
    return JSON.parse(readFileSync(join(state, 'answers', `${number}.json`), 'utf8')).items
  } catch (error) {
    if (error.code === 'ENOENT') return []
    throw error
  }
}

/** Keep one read-only copy of main for the Agent; `current` always points to a complete one. */
export async function refreshSource({ mirror, sources, token, remote, signal }) {
  const sha = await syncMirror({ mirror, token, remote, signal })
  const dir = join(sources, sha)
  if (!existsSync(dir)) {
    const tmp = join(sources, sha + '.tmp')
    rmSync(tmp, { recursive: true, force: true })
    mkdirSync(sources, { recursive: true })
    await exportTree(mirror, sha, tmp)
    renameSync(tmp, dir)
  }
  const link = join(sources, 'current')
  rmSync(link, { force: true, recursive: false })
  symlinkSync(dir, link, 'junction')
  for (const name of readdirSync(sources)) if (![sha, 'current'].includes(name)) rmSync(join(sources, name), { recursive: true, force: true })
  return sha
}

export function options(env = process.env) {
  const data = env.MICROBIG_DATA || '/data/agentfleet/microbig'
  const routes = env.MICROBIG_ROUTES || '/var/lib/agentfleet/tg/project-routes.json'
  const token = () => projectToken(routes)
  const answered = env.MICROBIG_STATE || '/var/lib/microbig-review'
  const models = env.MICROBIG_MODELS || join(answered, 'decisions', MODELS)
  const login = env.CODEX_LOGIN || '/run/tg-gd2-codex/auth.json'
  return {
    agentMd: join(HERE, 'MICROBIG-GD2.md'),
    agent: runAgent,
    enabled: () => stageOn(join(answered, 'decisions', SWITCHES), PROJECT_ID, 'gd2'),
    ownerSession: false,
    staffSession: false,
    evidenceNote: 'ticket',
    ghToken: token,
    // `agent` above runs every provider inside the sandbox, the second model too. `shared`: without one there is none.
    routing: () => {
      const { primary, fallback } = stageModels(models, 'analysis')
      return { primary: { connection: 'app_server', ...primary }, shared: true,
        fallback: helps(fallback, primary.model) ? { connection: 'app_server', ...fallback } : null }
    },
    // One of these changes when the Owner picks another account or model, or loads a vendor. That ends a wait for quota at once.
    account: () => [login, models, vendorsFolder(env)].map(file => {
      try { return statSync(file, { throwIfNoEntry: false })?.mtimeMs } catch { return undefined }
    }).join(),
    order: tickets => inOrder(answered, tickets, item => item.task.issueNumber),
    cancelled: ({ task }) => ticketCancelled(answered, task.issueNumber),
    // A new answer makes it a new piece of work, also after the last allowed attempt.
    revise({ task }) {
      const items = ownerAnswers(answered, task.issueNumber)
      if (!items.length) return
      task.answers = items
      task.revSha = createHash('sha256').update(task.revSha + JSON.stringify(items)).digest('hex')
    },
    async beforeTicket({ ticketDir, task }, signal) {
      if (task.repo !== REPO) throw new Refused('repo')
      // Results of an earlier attempt must not pass for this one.
      for (const name of ['PLAN.json', 'RESULT.md']) rmSync(join(ticketDir, name), { force: true })
      const messages = await originalMessages({ number: task.issueNumber, token: token(), signal })
      signal?.throwIfAborted()
      if (messages) writeFileSync(join(ticketDir, 'context', 'messages.md'), messages + '\n', { mode: 0o600 })
      const owner = join(ticketDir, 'context', 'owner.md')
      rmSync(owner, { force: true })
      if (task.answers) writeFileSync(owner, task.answers.map((a, i) => `### Lần ${i + 1}\n${a.note}`).join('\n\n') + '\n', { mode: 0o600 })
      await refreshSource({ mirror: join(data, 'main.git'), sources: join(data, 'source'), token: token(), signal })
    },
    checkResult({ ticketDir }) {
      const plan = readPlan(ticketDir)
      const result = existsSync(join(ticketDir, 'RESULT.md')) ? readFileSync(join(ticketDir, 'RESULT.md'), 'utf8') : ''
      if (!/^###\s*1\.\s*Tóm tắt/m.test(result)) throw new Refused('result')
      if (holdsSecret(result) || holdsSecret(JSON.stringify(plan))) throw new Refused('secret')
    },
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const opts = options()
  console.log('[gd2-microbig] started')
  for (;;) {
    await sweepOnce(opts)
    if (process.argv.includes('--once')) break
    await new Promise(r => setTimeout(r, Number(process.env.GD2_POLL_MS || 5000)))
  }
}
