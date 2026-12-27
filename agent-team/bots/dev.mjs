// DEV: says what to change, and after the Owner's approval changes it, with a journal so that another machine can go on.
import { existsSync, renameSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { Refused } from '../step-journal/note.mjs'
import { init, open } from '../step-journal/store.mjs'
import { loadFix, newId, saveFix, sender, session, spend, ticketFolder, whileHeld, words } from './context.mjs'
import { runJob } from './job.mjs'
import { journaled } from './journaled.mjs'
import { holdsSecret, readPlan, treeOf } from './tg-triage.mjs'

export async function propose(ctx, claim) {
  const { dir, main } = await session(ctx, claim, { bot: 'dev', guides: ['DEV-DE-XUAT.md'], results: ['PLAN.json'],
    order: 'Hãy tìm nguyên nhân, đề xuất cách sửa và ghi `PLAN.json` theo vai DEV.' })
  const { luu_y, ...plan } = readPlan(dir)
  if (holdsSecret(JSON.stringify({ ...plan, luu_y }))) throw new Refused('secret', 'Đề xuất có khóa hoặc token.')
  const say = sender(ctx, claim, 'dev', luu_y)
  if (plan.return_to !== undefined) {
    if (plan.status !== 'unclear' || !['ba', 'qa'].includes(plan.return_to)) throw new Refused('plan', 'return_to chỉ nhận ba hoặc qa khi status là unclear.')
    return say('tra-' + plan.return_to, { ly_do: words(plan.summary), cau_hoi: plan.questions.map(q => words(q)).join('\n') })
  }
  const paths = [...new Set(plan.findings.map(finding => finding.path))]
  if (plan.status !== 'ready' || !paths.length) return say('hoi-owner', { cau_hoi: [plan.summary, ...plan.questions].join('\n'), goi_y: plan.options || [] })
  const files = await treeOf(ctx.mirror, main)
  const { duoc_sua, khong_tu_sua } = ctx.project.tep, wrong = paths.filter(path => !files.has(path) || !duoc_sua.test(path) || khong_tu_sua.test(path))
  if (wrong.length) return say('hoi-owner', { cau_hoi: `${plan.summary}\nCần sửa tệp không có trong mã nguồn hoặc không được tự sửa: ${wrong.join(', ')}` })
  return say('de-xuat', { main, nguyen_nhan: plan.summary, cach_sua: plan.proposed.join('\n'), tep: paths, ke_hoach: plan })
}

/** What sent the ticket back to DEV since the last fix, or ''. */
function sentBack(ctx, ticket) {
  const last = ctx.team.history(ticket.id).filter(event => ['khong-dat', 'ci-loi', 'tra-ban-sua', 'duyet'].includes(event.su_kien)).at(-1)
  return ['khong-dat', 'ci-loi'].includes(last?.su_kien) ? [last.du_lieu.ly_do, ...last.du_lieu.cach_thu || []].join('\n') : ''
}

/** Every project has a journal of its own (MM-78), made for its first ticket. It is there completely or not at all. */
async function journalOf(ctx) {
  if (existsSync(ctx.journal)) return
  const tmp = ctx.journal + '.tmp'
  rmSync(tmp, { recursive: true, force: true })
  await init({ home: tmp, project: ctx.project.ma, remote: ctx.journalAt })
  renameSync(tmp, ctx.journal)
}

export async function fix(ctx, claim) {
  const { ticket } = claim, { team } = ctx
  await ticketFolder(ctx, ticket) // what the Owner and the customer have said since
  // A merge ends the work on an approval: what comes after it starts from the new main.
  const history = team.history(ticket.id), approved = history.findLast(event => ['duyet', 'da-merge', 'merge-loi'].includes(event.su_kien))
  const approval = approved.id, { main, ke_hoach: plan, tep: scope } = ticket.de_xuat
  const say = sender(ctx, claim, 'dev')
  const [model, effort] = ticket.model.split('@')
  const newest = await ctx.sync()
  const begun = history.findLast(event => event.su_kien === 'bat-dau' && event.du_lieu.duyet === approval)
  // Only a fresh start compares the proposed files. Old v2 proposals have no main to compare.
  if (!begun && approved.su_kien === 'duyet' && main && main !== newest) {
    const [before, after] = await Promise.all([treeOf(ctx.mirror, main), treeOf(ctx.mirror, newest)])
    const changed = scope.filter(path => !before.has(path) || before.get(path).sha !== after.get(path)?.sha || before.get(path).mode !== after.get(path)?.mode)
    if (changed.length) return say('hoi-owner', { cau_hoi: `main đã đổi tệp ${changed.join(', ')} từ lúc đề xuất. Cần đề xuất lại.`, den: 'dang-de-xuat' })
  }
  await journalOf(ctx)
  const order = { ticket: ticket.so, title: ticket.tieu_de, machine: ticket.may, agent: 'DEV', model: ticket.model }
  // Resume on the original version even if the machine stopped before saving its first step.
  const base = begun?.du_lieu.main || newest
  let earlier = null
  try { earlier = loadFix(ctx, ticket) } catch { /* the first fix */ }
  if (earlier?.approval !== approval || earlier.main !== base) earlier = null
  const reason = earlier ? sentBack(ctx, ticket) : ''
  let lease
  try {
    lease = await open(ctx.journal, { ...order, base, startOver: !begun })
  } catch (error) {
    if (error.code !== 'base') throw error
    lease = await open(ctx.journal, { ...order, base, startOver: true })
  }
  // The journal numbers steps across approvals, even when both proposals use exactly the same commit.
  // An older program did not write down where it began: after a second approval nobody knows whose code those steps hold.
  const first = history.find(event => event.su_kien === 'duyet').id === approval
  const start = begun?.du_lieu.buoc ?? (begun && first ? 0 : lease.buoc_moi_nhat)
  // Written down now in that case as well, or every restart would move it past the steps saved since.
  if (begun?.du_lieu.buoc === undefined) say('bat-dau', { duyet: approval, main: lease.base, buoc: start })
  let why = '', steps = lease.buoc_moi_nhat
  for (const failures = new Map(); ;) {
    const job = { id: newId(ticket, earlier ? 'repair' : 'fix'), number: ticket.so, kind: earlier ? 'repair' : 'fix', main: lease.base, title: ticket.tieu_de, scope,
      plan: { ...plan, tieu_chi: ticket.tieu_chi }, model, effort, ...(earlier ? { files: earlier.files, ci: { ly_do: reason } } : {}) }
    const before = steps, began = Date.now()
    // A repair begins with the code that was sent back, unless this repair has saved steps of its own.
    const agent = journaled(ctx, lease, { approval, why, goOn: saved => saved.buoc > Math.max(start, earlier?.buoc ?? 0), onSaved: number => { steps = number } })
    const out = await whileHeld(ctx, claim, signal => runJob(ctx, job, { bot: 'dev', signal, mayUpload: () => team.holds(claim) && !team.stopped('dev'), agent: options => agent({ ...options, agent: ctx.deps.agent }) }))
    spend(ctx, ticket, 'dev', model, out.usage, began, out.state)
    if (!team.holds(claim)) throw new Refused('stale', 'Ticket đã bị dừng hoặc giao cho lượt khác.')
    if (out.invalidNotes) throw out.invalidNotes
    if (out.state === 'done') {
      // No new picture means the page looks as before (DEV-SUA.md). A new one replaces the old one, also when its upload failed.
      const seen = out.evidence.includes('after.png'), { 'after.png': old, ...kept } = earlier?.images || {}
      if (!/^\/[^\s\\]*$/.test(out.result.page || '')) delete out.result.page // a repair need not name the page again; words are no address
      const saved = { id: job.id, number: ticket.so, approval, main: lease.base, files: out.files, checks: out.checks, evidence: out.evidence,
        images: { ...kept, ...(old && !seen ? { 'after.png': old } : {}), ...out.images }, result: earlier ? { ...earlier.result, ...Object.fromEntries(Object.entries(out.result).filter(([, value]) => value?.length)) } : out.result,
        pictures: earlier?.pictures || job.id, after: seen ? job.id : earlier?.after ?? earlier?.pictures, buoc: steps }
      return say('tra-ban-sua', { ban_sua: saveFix(ctx, saved), thay_doi: out.result.change, cac_buoc: out.result.steps, checks: out.result.checks, luu_y: out.luu_y })
    }
    if (out.state === 'stopped') return say('hoi-owner', { cau_hoi: out.reason + (out.paths?.length ? `\nTệp cần thêm: ${out.paths.join(', ')}` : ''), luu_y: out.luu_y })
    if (/rate_limited|quota/.test(out.code)) throw Object.assign(new Error('rate_limited'), { quota: true, reason: out.reason })
    // It ended without a fix. Another try only makes sense when it got further, and not for the same reason again and again (MM-77).
    why = `${out.code}${out.reason ? ': ' + out.reason : ''}`
    failures.set(why, (failures.get(why) || 0) + 1)
    if (steps === before || failures.get(why) >= 3) return say('hoi-owner', { cau_hoi: `DEV dừng khi chưa có bản sửa đạt: ${why}` })
    lease = await open(ctx.journal, { ...order, base: lease.base })
  }
}
