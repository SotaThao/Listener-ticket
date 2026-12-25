// DEV: says what to change, and after the Owner's approval changes it. The session, the scope check and the checks of the
// project are those of GĐ2 and GĐ3; new here are the two separate steps, the journal and going on after an interruption.
import { readPlan } from '../../listener/gd2-native/microbig-gd2.mjs'
import { processJob } from '../../listener/gd2-native/microbig-gd3.mjs'
import { treeOf } from '../../listener/gd2-native/microbig-workspace.mjs'
import { holdsSecret } from '../../listener/gd2-native/vendor-agent.mjs'
import { Refused } from '../step-journal/note.mjs'
import { open } from '../step-journal/store.mjs'
import { loadFix, newId, saveFix, session, ticketFolder, whileHeld } from './context.mjs'
import { journaled } from './journaled.mjs'

// The same as EDITABLE and GUARDED in listener/tools/microbig_review/review.py. A test compares them.
export const EDITABLE = /^(?:(?:src|worker|content|public\/styles|tests-unit|migrations)\/[a-zA-Z0-9_./()[\]-]+\.(?:tsx?|jsx?|css|html|json|sql)|(?:scripts|tests)\/[a-zA-Z0-9_./-]+\.(?:mjs|ts)|package\.json|next\.config\.mjs)$/
export const GUARDED = /^scripts\/(?:prototype\/published|content-[^/]+|staff-bootstrap|lib\/db)\.mjs$/

export async function propose(ctx, claim) {
  const { ticket } = claim
  const dir = await session(ctx, claim, { bot: 'dev', guides: ['MICROBIG-GD2.md', 'DEV-DE-XUAT.md'], results: ['PLAN.json'],
    order: 'Hãy tìm nguyên nhân, đề xuất cách sửa và ghi `PLAN.json` theo vai DEV.' })
  const plan = readPlan(dir)
  if (holdsSecret(JSON.stringify(plan))) throw new Refused('secret', 'Đề xuất có khóa hoặc token.')
  const say = (event, data) => ctx.team.event('dev', ticket.id, event, data, claim.key)
  const paths = [...new Set(plan.findings.map(finding => finding.path))]
  if (plan.status !== 'ready' || !paths.length) return say('hoi-owner', { cau_hoi: [plan.summary, ...plan.questions].join('\n'), goi_y: plan.options || [] })
  const files = await treeOf(ctx.mirror, 'refs/heads/main')
  const wrong = paths.filter(path => !files.has(path) || !EDITABLE.test(path) || GUARDED.test(path))
  if (wrong.length) return say('hoi-owner', { cau_hoi: `${plan.summary}\nCần sửa tệp không có trong mã nguồn hoặc không được tự sửa: ${wrong.join(', ')}` })
  return say('de-xuat', { nguyen_nhan: plan.summary, cach_sua: plan.proposed.join('\n'), tep: paths, ke_hoach: plan })
}

/** What sent the ticket back to DEV since the last fix, or ''. */
function sentBack(ctx, ticket) {
  const last = ctx.team.history(ticket.id).filter(event => ['khong-dat', 'ci-loi', 'tra-ban-sua', 'duyet'].includes(event.su_kien)).at(-1)
  return ['khong-dat', 'ci-loi'].includes(last?.su_kien) ? last.du_lieu.ly_do : ''
}

export async function fix(ctx, claim) {
  const { ticket } = claim, { team } = ctx
  await ticketFolder(ctx, ticket) // what the Owner and the customer have said since
  // A merge ends the work on an approval: what comes after it starts from the new main.
  const approval = team.history(ticket.id).findLast(event => ['duyet', 'da-merge'].includes(event.su_kien)).id
  const say = (event, data) => team.event('dev', ticket.id, event, data, claim.key)
  let earlier = null
  try { earlier = loadFix(ctx, ticket) } catch { /* the first fix */ }
  if (earlier?.approval !== approval) earlier = null // of a proposal that no longer counts
  const reason = earlier ? sentBack(ctx, ticket) : ''
  const [model, effort] = ticket.model.split('@')
  const newest = await ctx.deps.sync({ mirror: ctx.mirror, token: ctx.deps.token() })
  const order = { ticket: ticket.so, title: ticket.tieu_de, machine: ticket.may, agent: 'DEV', model: ticket.model }
  // The same approval goes on where it stopped, on the version it began with. A new one starts from the newest main.
  const begun = team.history(ticket.id).some(event => event.su_kien === 'bat-dau' && event.du_lieu.duyet === approval)
  let lease
  try {
    lease = await open(ctx.journal, { ...order, base: begun ? undefined : newest, startOver: !begun })
  } catch (error) {
    if (error.code !== 'base') throw error
    lease = await open(ctx.journal, { ...order, base: newest, startOver: true })
  }
  if (!begun) say('bat-dau', { duyet: approval, main: lease.base })
  const { ke_hoach: plan, tep: scope } = ticket.de_xuat
  let why = '', steps = lease.buoc_moi_nhat
  for (const failures = new Map(); ;) {
    const job = { schema: 1, id: newId(ticket, earlier ? 'repair' : 'fix'), number: ticket.so, kind: earlier ? 'repair' : 'fix', main: lease.base, title: ticket.tieu_de, scope,
      plan: { ...plan, tieu_chi: ticket.tieu_chi }, model, effort, ...(earlier ? { files: earlier.files, ci: { ly_do: reason } } : {}) }
    const before = steps
    // A repair begins with the code that was sent back, unless this repair has saved steps of its own.
    const agent = journaled(ctx, lease, { why, goOn: saved => saved.buoc > (earlier?.buoc ?? 0), onSaved: number => { steps = number } })
    const out = await whileHeld(ctx, claim, signal => processJob(job, ctx.cfg, { ...ctx.deps, agent: options => agent({ ...options, agent: ctx.deps.agent, signal: AbortSignal.any([options.signal, signal]) }) }))
    if (!team.holds(claim)) throw new Refused('stale', 'Ticket đã bị dừng hoặc giao cho lượt khác.')
    if (out.state === 'done') {
      const saved = { id: job.id, number: ticket.so, approval, main: lease.base, files: out.files, checks: out.checks, evidence: out.evidence,
        images: Object.keys(out.images || {}).length ? out.images : earlier?.images || {}, result: earlier ? { ...earlier.result, ...Object.fromEntries(Object.entries(out.result).filter(([, value]) => value?.length)) } : out.result,
        pictures: earlier?.pictures || job.id, buoc: steps }
      return say('tra-ban-sua', { ban_sua: saveFix(ctx, saved) })
    }
    if (out.state === 'stopped') return say('hoi-owner', { cau_hoi: out.reason + (out.paths?.length ? `\nTệp cần thêm: ${out.paths.join(', ')}` : '') })
    if (/rate_limited|quota/.test(out.code)) throw Object.assign(new Error('rate_limited'), { quota: true })
    // It ended without a fix. Another try only makes sense when it got further, and not for the same reason again and again (MM-77).
    why = `${out.code}${out.reason ? ': ' + out.reason : ''}`
    failures.set(why, (failures.get(why) || 0) + 1)
    if (steps === before || failures.get(why) >= 3) return say('hoi-owner', { cau_hoi: `DEV dừng khi chưa có bản sửa đạt: ${why}` })
    lease = await open(ctx.journal, { ...order, base: lease.base })
  }
}
