// QA: reproduces, accepts, and looks at the live site. An AI that judges and holds no key of GitHub.
// It never gets the journal of DEV before it has judged (MM-75), only the approved plan, the fix and its pictures.
import { copyFileSync, existsSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { CHECKS, pngSize, processJob } from '../../listener/gd2-native/microbig-gd3.mjs'
import { Refused } from '../step-journal/note.mjs'
import { answerOf, FOREVER, guide, left, loadFix, modelFor, newId, session, spend, whileHeld, wordList, words } from './context.mjs'

export async function reproduce(ctx, claim) {
  const { ticket } = claim
  const dir = await session(ctx, claim, { bot: 'qa', guides: ['MICROBIG-GD2.md', 'QA-TAI-HIEN.md'], results: ['RESULT.md', 'PLAN.json', 'TAI-HIEN.json', 'evidence'],
    order: 'Hãy tái hiện và ghi `RESULT.md`, `TAI-HIEN.json` theo vai QA.' })
  const found = answerOf(dir, 'TAI-HIEN.json'), summary = words(found.summary), steps = wordList(found.steps)
  const say = (event, data) => ctx.team.event('qa', ticket.id, event, data, claim.key)
  if (!summary) throw new Refused('result', 'TAI-HIEN.json thiếu summary.')
  if (found.status === 'reproduced') {
    if (!steps.length || !left(dir, 'RESULT.md')) throw new Refused('result', 'Đã tái hiện thì phải có RESULT.md và các bước.')
    return say('tai-hien-duoc', { cach_tai_hien: [summary, ...steps.map((step, i) => `${i + 1}. ${step}`)].join('\n'), trang: words(found.page, 200) })
  }
  if (found.status === 'not_reproduced') return say('khong-tai-hien', { ly_do: [summary, ...wordList(found.questions)].join('\n') })
  throw new Refused('result', 'TAI-HIEN.json có status không hợp lệ.')
}

/** A private copy of the source with the fix in it, made by GĐ3 as for a repair. `agent` works in it; with `check` the
 *  checks of the project run as well. Returns what processJob found, only when the copy still holds exactly the fix. */
export async function inCopy(ctx, ticket, fix, bot, { agent, check, signal }) {
  const { ke_hoach: plan, tep: scope } = ticket.de_xuat
  const job = { schema: 1, id: newId(ticket, 'repair'), number: ticket.so, kind: 'repair', main: fix.main, title: ticket.tieu_de, scope, plan: { ...plan, tieu_chi: ticket.tieu_chi },
    files: fix.files, ci: {}, model: 'checks', effort: '' }
  signal?.addEventListener('abort', () => writeFileSync(join(ctx.cfg.jobs, job.id + '.cancel'), ''), { once: true })
  const isCheck = command => CHECKS.some(([, known]) => known.join() === command.join())
  const out = await processJob(job, { ...ctx.cfg, progressDir: join(ctx.home, 'progress', bot), usage: null }, { ...ctx.deps,
    agent: async options => {
      const usage = await agent?.(options)
      rmSync(join(options.ticketDir, 'RESULT.json'), { recursive: true, force: true })
      writeFileSync(join(options.ticketDir, 'RESULT.json'), JSON.stringify({ status: 'fixed' }))
      return { usage }
    },
    run: (work, cwd, command, extra) => !check && isCheck(command) ? { code: 0, tail: '' } : ctx.deps.run(work, cwd, command, extra) })
  if (out.state === 'done' && JSON.stringify(Object.entries(out.files).sort()) !== JSON.stringify(Object.entries(fix.files).sort())) return { ...out, state: 'failed', code: 'changed', reason: 'Bản sao đã bị sửa trong lúc kiểm.' }
  return out
}

export async function accept(ctx, claim) {
  const { ticket } = claim, fix = loadFix(ctx, ticket), { model, effort } = modelFor(ctx, 'analysis'), began = Date.now()
  let verdict, trouble, usage
  const out = await whileHeld(ctx, claim, signal => inCopy(ctx, ticket, fix, 'qa', { signal, agent: async options => {
    const dir = options.ticketDir, given = join(dir, 'context')
    rmSync(join(given, 'CI.json'), { force: true })
    for (const name of ['before.png', 'after.png']) {
      const picture = join(ctx.cfg.jobs, `${fix.pictures}-${name}`)
      if (existsSync(picture)) copyFileSync(picture, join(given, name))
    }
    writeFileSync(join(given, 'BAN-SUA.json'), JSON.stringify({ tep: Object.keys(fix.files), page: fix.result.page, steps: fix.result.steps, change: fix.result.change }, null, 2))
    try {
      const run = await ctx.deps.agent({ ...options, model, effort, timeoutMs: FOREVER, signal: AbortSignal.any([options.signal, signal]),
        prompt: [guide('QA-NGHIEM-THU.md'), '\n---\n# Việc hiện tại', `- **Thư mục:** \`${dir}\``, `- **Ticket:** \`${ctx.repo}#${ticket.so}\` · ${ticket.tieu_de}`, '\n## Tiêu chí nghiệm thu',
          ...ticket.tieu_chi.map((line, i) => `${i + 1}. ${line}`), '\nHãy nghiệm thu và ghi `NGHIEM-THU.json`.'].join('\n') })
      usage = run?.usage
      const said = answerOf(dir, 'NGHIEM-THU.json')
      const each = Array.isArray(said.criteria) ? said.criteria.map(item => ({ dat: item?.ok === true, thay: words(item?.seen, 600) })) : []
      // It passes only when every criterion was looked at and holds, and there is a picture of it.
      if (!['pass', 'fail', 'unsure'].includes(said.status) || !words(said.note)) throw new Refused('result', 'NGHIEM-THU.json thiếu status hoặc note.')
      if (said.status === 'pass') {
        if (each.length !== ticket.tieu_chi.length || each.some(item => !item.thay)) throw new Refused('result', 'QA chưa trả lời đủ từng tiêu chí.')
        pngSize(join(dir, 'evidence', 'check.png'))
        copyFileSync(join(dir, 'evidence', 'check.png'), join(ctx.cfg.jobs, `${fix.id}-check.png`))
      }
      verdict = { status: said.status === 'pass' && each.some(item => !item.dat) ? 'fail' : said.status, note: words(said.note), each }
    } catch (error) { trouble = error }
    return usage
  } }))
  spend(ctx, ticket, 'qa', model, usage, began, verdict ? 'done' : 'failed')
  if (trouble) throw trouble
  if (out.state !== 'done' || !verdict) throw new Refused('copy', `Chưa nghiệm thu được: ${out.code} ${out.reason}`)
  const say = (event, data) => ctx.team.event('qa', ticket.id, event, data, claim.key)
  const lines = [verdict.note, ...verdict.each.map((item, i) => `${item.dat ? 'Đạt' : 'Chưa đạt'}: ${ticket.tieu_chi[i] || ''} — ${item.thay}`)].join('\n')
  if (verdict.status === 'pass') return say('nghiem-thu-dat', { bang_chung: lines })
  return verdict.status === 'fail' ? say('khong-dat', { ly_do: lines }) : say('hoi-owner', { cau_hoi: 'QA chưa đủ căn cứ để kết luận: ' + verdict.note })
}

/** The site after the merge, with GĐ3's own live check. */
export async function live(ctx, claim) {
  const { ticket } = claim, fix = loadFix(ctx, ticket), { model, effort } = modelFor(ctx, 'analysis')
  const job = { schema: 1, id: newId(ticket, 'live'), number: ticket.so, kind: 'live', model, effort, source: fix.pictures, ...Object.fromEntries(['page', 'steps', 'change', 'cause'].map(name => [name, fix.result[name]])) }
  const out = await whileHeld(ctx, claim, signal => processJob(job, { ...ctx.cfg, progressDir: join(ctx.home, 'progress', 'qa') }, { ...ctx.deps,
    agent: options => ctx.deps.agent({ ...options, timeoutMs: FOREVER, signal: AbortSignal.any([options.signal, signal]) }) }))
  if (/rate_limited|quota/.test(out.code)) throw Object.assign(new Error('rate_limited'), { quota: true })
  if (out.state !== 'done') throw new Refused('live', `Chưa kiểm được trang thật: ${out.code} ${out.reason}`)
  const say = (event, data) => ctx.team.event('qa', ticket.id, event, data, claim.key)
  if (out.result.status === 'fixed') return say('kiem-dat', { bang_chung: out.result.note || 'Đã thấy trên trang thật', anh: job.id + '-live.png' })
  return say('kiem-khong-dat', { ly_do: (out.result.status === 'still' ? 'Lỗi vẫn còn trên trang thật. ' : 'Chưa đủ căn cứ trên trang thật. ') + out.result.note })
}
