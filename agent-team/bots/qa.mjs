// QA: reproduces, accepts, and looks at the live site. An AI that judges and holds no key of GitHub.
// It never gets the journal of DEV before it has judged (MM-75), only the approved plan, the fix and its pictures.
import { copyFileSync, existsSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { criterionId, criterionLines } from '../core/contracts.mjs'
import { Refused } from '../step-journal/note.mjs'
import { answerOf, brief, keepReport, left, loadFix, modelFor, newId, sender, session, spend, ticketFolder, whileHeld, wordList, words } from './context.mjs'
import { runJob } from './job.mjs'
import { pngSize } from './tg-triage.mjs'

const observations = items => Array.isArray(items) ? items.map(item => ({ id: item?.id, ok: item?.ok, seen: words(item?.seen, 600) })) : []
function evidence(ticket, note, criteria) {
  const names = new Map(ticket.tieu_chi.map((line, i) => [criterionId(i), line]))
  return [note, ...criteria.map(({ id, ok, seen }) => `${id} ${ok ? 'Đạt' : 'Chưa đạt'}: ${names.get(id)} — ${seen}`)].join('\n')
}

export async function reproduce(ctx, claim) {
  const dir = await session(ctx, claim, { bot: 'qa', guides: ['QA-TAI-HIEN.md'], results: ['RESULT.md', 'PLAN.json', 'TAI-HIEN.json', 'evidence'],
    order: 'Hãy tái hiện và ghi `RESULT.md`, `TAI-HIEN.json` theo vai QA.' })
  const found = answerOf(dir, 'TAI-HIEN.json'), summary = words(found.summary), steps = wordList(found.steps)
  const say = sender(ctx, claim, 'qa', found.luu_y)
  if (!summary) throw new Refused('result', 'TAI-HIEN.json thiếu summary.')
  if (found.status === 'reproduced') {
    if (!steps.length || !left(dir, 'RESULT.md')?.toString().trim()) throw new Refused('result', 'Đã tái hiện thì phải có RESULT.md có nội dung và các bước.')
    keepReport(ctx, claim.ticket, dir)
    return say('tai-hien-duoc', { cach_tai_hien: [summary, ...steps.map((step, i) => `${i + 1}. ${step}`)].join('\n'), trang: words(found.page, 200) })
  }
  if (found.status === 'not_reproduced') return say('khong-tai-hien', { ly_do: [summary, ...wordList(found.questions)].join('\n') })
  throw new Refused('result', 'TAI-HIEN.json có status không hợp lệ.')
}

/** A private copy of the source with the fix in it, made as for a repair. `agent` works in it; with `check` the
 *  checks of the project run as well. Returns what runJob found, only when the copy still holds exactly the fix. */
export async function inCopy(ctx, ticket, fix, bot, { agent, check = false, signal }) {
  // MM-75: only public plan fields, even if an older PLAN.json contains private notes.
  const { ke_hoach: { summary, proposed, checks } = {}, tep: scope } = ticket.de_xuat
  const job = { id: newId(ticket, 'repair'), number: ticket.so, kind: 'repair', main: fix.main, title: ticket.tieu_de, scope, plan: { summary, proposed, checks, tieu_chi: ticket.tieu_chi },
    files: fix.files, ci: {}, model: 'checks', effort: '' }
  const out = await runJob(ctx, job, { bot, check, signal, agent: async options => {
      const usage = await agent?.(options)
      rmSync(join(options.ticketDir, 'RESULT.json'), { recursive: true, force: true })
      writeFileSync(join(options.ticketDir, 'RESULT.json'), JSON.stringify({ status: 'fixed' }))
      return { usage }
    } })
  if (out.state === 'done' && JSON.stringify(Object.entries(out.files).sort()) !== JSON.stringify(Object.entries(fix.files).sort())) return { ...out, state: 'failed', code: 'changed', reason: 'Bản sao đã bị sửa trong lúc kiểm.' }
  return out
}

export async function accept(ctx, claim) {
  const { ticket } = claim, fix = loadFix(ctx, ticket), { model, effort } = modelFor(ctx, 'analysis'), began = Date.now()
  await ticketFolder(ctx, ticket)
  let verdict, trouble, usage
  const out = await whileHeld(ctx, claim, signal => inCopy(ctx, ticket, fix, 'qa', { signal, agent: async options => {
    const dir = options.ticketDir, given = join(dir, 'context')
    rmSync(join(given, 'CI.json'), { force: true })
    for (const [name, from] of [['before.png', fix.pictures], ['after.png', fix.after ?? fix.pictures]]) {
      const picture = join(ctx.cfg.jobs, `${from}-${name}`)
      if (existsSync(picture)) copyFileSync(picture, join(given, name))
    }
    writeFileSync(join(given, 'BAN-SUA.json'), JSON.stringify({ tep: Object.keys(fix.files), page: fix.result.page, steps: fix.result.steps, change: fix.result.change }, null, 2))
    try {
      const run = await ctx.deps.agent({ ...options, model, effort,
        prompt: brief(ctx, ['QA-NGHIEM-THU.md'], dir, ticket, '\n## Tiêu chí nghiệm thu', ...criterionLines(ticket), '\nHãy nghiệm thu và ghi `NGHIEM-THU.json`.') })
      usage = run?.usage
      const said = answerOf(dir, 'NGHIEM-THU.json')
      const criteria = observations(said.criteria)
      // It passes only when every criterion was looked at and holds, and there is a picture of it.
      if (!['pass', 'fail', 'unsure'].includes(said.status) || !words(said.note)) throw new Refused('result', 'NGHIEM-THU.json thiếu status hoặc note.')
      if (said.status === 'pass') {
        pngSize(join(dir, 'evidence', 'check.png'))
        copyFileSync(join(dir, 'evidence', 'check.png'), join(ctx.cfg.jobs, `${fix.id}-check.png`))
      }
      verdict = { status: said.status === 'pass' && criteria.some(item => item.ok === false) ? 'fail' : said.status, note: words(said.note), criteria, luu_y: said.luu_y }
    } catch (error) { trouble = error }
    return usage
  } }))
  spend(ctx, ticket, 'qa', model, usage, began, verdict ? 'done' : 'failed')
  if (trouble) throw trouble
  if (out.state !== 'done' || !verdict) throw new Refused('copy', `Chưa nghiệm thu được: ${out.code} ${out.reason}`)
  const say = sender(ctx, claim, 'qa', verdict.luu_y)
  if (verdict.status === 'unsure') return say('hoi-owner', { cau_hoi: 'QA chưa đủ căn cứ để kết luận: ' + verdict.note })
  const { criteria } = verdict, lines = evidence(ticket, verdict.note, criteria)
  return verdict.status === 'pass' ? say('nghiem-thu-dat', { bang_chung: lines, criteria }) : say('khong-dat', { ly_do: lines, criteria })
}

/** The site after the merge. */
export async function live(ctx, claim) {
  const { ticket } = claim, fix = loadFix(ctx, ticket), { model, effort } = modelFor(ctx, 'analysis'), began = Date.now()
  await ticketFolder(ctx, ticket)
  const job = { id: newId(ticket, 'live'), number: ticket.so, title: ticket.tieu_de, kind: 'live', model, effort, source: fix.pictures, after: fix.after ?? fix.pictures, ...Object.fromEntries(['page', 'steps', 'change', 'cause'].map(name => [name, fix.result[name]])) }
  const out = await whileHeld(ctx, claim, signal => runJob(ctx, job, { bot: 'qa', signal }))
  spend(ctx, ticket, 'qa', model, out.usage, began, out.state)
  if (out.invalidNotes) throw out.invalidNotes
  if (/rate_limited|quota/.test(out.code)) throw Object.assign(new Error('rate_limited'), { quota: true })
  if (out.state !== 'done') throw new Refused('live', `Chưa kiểm được trang thật: ${out.code} ${out.reason}`)
  const say = sender(ctx, claim, 'qa', out.luu_y)
  const { status, note } = out.result, anh = job.id + '-live.png'
  if (status === 'unsure') return say('kiem-khong-dat', { ly_do: 'Chưa đủ căn cứ trên trang thật. ' + note, chua_ket_luan: true, anh })
  const criteria = observations(out.result.criteria), lines = evidence(ticket, note, criteria)
  if (status === 'fixed') return say('kiem-dat', { bang_chung: lines, criteria, anh })
  return say('kiem-khong-dat', { ly_do: 'Lỗi vẫn còn trên trang thật. ' + lines, criteria, anh })
}
