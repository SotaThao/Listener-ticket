// QA: reproduces, accepts, and looks at the live site. An AI that judges and holds no key of GitHub.
// It never gets the journal of DEV before it has judged (MM-75), only the approved plan, the fix and its pictures.
import { createHash } from 'node:crypto'
import { copyFileSync, existsSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { crc32, inflateSync } from 'node:zlib'
import { checkImage, CONTRACTS, criterionId, criterionLines, validate } from '../core/contracts.mjs'
import { Refused } from '../step-journal/note.mjs'
import { answerOf, brief, keepReport, left, loadFix, modelFor, newId, sender, session, spend, ticketFolder, whileHeld, wordList, words } from './context.mjs'
import { runJob } from './job.mjs'
import { displayLine } from './handoff.mjs'

const observations = items => Array.isArray(items) ? items.map(item => ({ id: item?.id, ok: item?.ok, seen: words(item?.seen, 600) })) : []
function evidence(ticket, note, criteria) {
  const names = new Map(ticket.tieu_chi.map((line, i) => [criterionId(i), line]))
  return [note, ...criteria.map(({ id, ok, seen }) => `${id} ${ok ? 'Đạt' : 'Chưa đạt'}: ${names.get(id)} — ${seen}`)].join('\n')
}

export async function reproduce(ctx, claim) {
  const { dir } = await session(ctx, claim, { bot: 'qa', guides: ['QA-TAI-HIEN.md'], results: ['RESULT.md', 'PLAN.json', 'TAI-HIEN.json', 'evidence'],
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

const sha256 = bytes => createHash('sha256').update(bytes).digest('hex')

/** A digest can match even when the file contains nothing but a plausible PNG header. */
function readablePng(data) {
  if (!data || data.length < 1000 || data.toString('latin1', 0, 8) !== '\x89PNG\r\n\x1a\n') return false
  const width = data.readUInt32BE(16), height = data.readUInt32BE(20), depth = data[24], color = data[25]
  const depths = { 0: [1, 2, 4, 8, 16], 2: [8, 16], 3: [1, 2, 4, 8], 4: [8, 16], 6: [8, 16] }
  if (width < 200 || height < 200 || !depths[color]?.includes(depth) || data[26] || data[27] || data[28] > 1) return false
  const parts = []
  let palette = false, previous = ''
  for (let at = 8; at + 12 <= data.length;) {
    const size = data.readUInt32BE(at), type = data.toString('latin1', at + 4, at + 8), end = at + 8 + size
    if (end + 4 > data.length || crc32(data.subarray(at + 4, end)) !== data.readUInt32BE(end)) return false
    if (at === 8) {
      if (type !== 'IHDR' || size !== 13) return false
    } else if (type === 'PLTE') {
      if (palette || parts.length || color === 0 || color === 4 || !size || size % 3 || size > 768 || (color === 3 && size > 3 * 2 ** depth)) return false
      palette = true
    } else if (type === 'IDAT') {
      if ((parts.length && previous !== 'IDAT') || (color === 3 && !palette)) return false
      parts.push(data.subarray(at + 8, end))
    } else if (type === 'IEND') {
      if (size || end + 4 !== data.length || !parts.length) return false
    } else if (!/^[a-z][a-zA-Z][A-Z][a-zA-Z]$/.test(type)) return false // unknown critical chunk
    previous = type
    at = end + 4
  }
  if (previous !== 'IEND') return false
  // Adam7 images have seven passes. Each row of each pass starts with a filter byte.
  const bits = depth * [1, 0, 3, 1, 2, 0, 4][color]
  const passes = data[28] ? [[0, 0, 8, 8], [4, 0, 8, 8], [0, 4, 4, 8], [2, 0, 4, 4], [0, 2, 2, 4], [1, 0, 2, 2], [0, 1, 1, 2]] : [[0, 0, 1, 1]]
  const rows = passes.map(([x, y, dx, dy]) => [1 + Math.ceil(Math.ceil((width - x) / dx) * bits / 8), Math.ceil((height - y) / dy)])
  const expected = rows.reduce((total, [stride, count]) => total + stride * count, 0)
  if (expected > 128 << 20) return false // bound expansion even if the header itself is corrupt
  const compressed = Buffer.concat(parts)
  try {
    const { buffer, engine } = inflateSync(compressed, { info: true, maxOutputLength: expected })
    if (engine.bytesWritten !== compressed.length || buffer.length !== expected) return false
    let offset = 0
    for (const [stride, count] of rows) for (let i = 0; i < count; i++, offset += stride) if (buffer[offset] > 4) return false
    return true
  } catch { return false }
}

function screenshot(dir, name) {
  const data = left(dir, name, 8 << 20)
  if (!readablePng(data)) throw new Refused('evidence', 'Thiếu ảnh hoặc không đọc được ảnh PNG: ' + name)
  return data
}

/** Before delivery, check the latest verdict for this fix. A v2 verdict predating hashes has no digest to compare. */
export function verifyAcceptance(ctx, ticket) {
  const last = ctx.team.history(ticket.id).findLast(e => ['tra-ban-sua', 'nghiem-thu-dat', 'thieu-bang-chung', 'khong-dat'].includes(e.su_kien))
  if (last?.su_kien !== 'nghiem-thu-dat') return false
  const proof = last.du_lieu
  if (proof.sha256 === undefined) return true
  if (!ticket.ban_sua || proof.ban_sua !== ticket.ban_sua || proof.anh !== checkImage(ticket.ban_sua) || /[/\\]/.test(proof.anh)) return false
  try {
    return sha256(screenshot(ctx.cfg.jobs, proof.anh)) === proof.sha256
  } catch { return false }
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
        prompt: brief(ctx, ['QA-NGHIEM-THU.md'], dir, ticket, '\n## Tiêu chí nghiệm thu', ...criterionLines(ticket).map(displayLine), '\nHãy nghiệm thu và ghi `NGHIEM-THU.json`.') })
      usage = run?.usage
      const said = answerOf(dir, 'NGHIEM-THU.json')
      const criteria = observations(said.criteria)
      // It passes only when every criterion was looked at and holds, and there is a picture of it.
      if (!['pass', 'fail', 'unsure'].includes(said.status) || !words(said.note)) throw new Refused('result', 'NGHIEM-THU.json thiếu status hoặc note.')
      const status = said.status === 'pass' && criteria.some(item => item.ok === false) ? 'fail' : said.status
      verdict = { status, note: words(said.note), criteria, luu_y: said.luu_y }
      if (status === 'pass') {
        validate({ criteria: CONTRACTS.accepted.need.criteria }, 'NGHIEM-THU.json', verdict, ticket)
        verdict.image = screenshot(join(dir, 'evidence'), 'check.png')
      } else if (status === 'fail') {
        verdict.cach_thu = Array.isArray(said.steps) && said.steps.map(step => words(step))
        validate(CONTRACTS.rejected.need, 'NGHIEM-THU.json', { ...verdict, ly_do: verdict.note }, ticket)
      }
    } catch (error) { trouble = error }
    return usage
  } }))
  spend(ctx, ticket, 'qa', model, usage, began, verdict ? 'done' : 'failed')
  if (trouble) throw trouble
  if (out.state !== 'done' || !verdict) throw new Refused('copy', `Chưa nghiệm thu được: ${out.code} ${out.reason}`)
  const say = sender(ctx, claim, 'qa', verdict.luu_y)
  if (verdict.status === 'unsure') return say('hoi-owner', { cau_hoi: 'QA chưa đủ căn cứ để kết luận: ' + verdict.note })
  const { criteria } = verdict, lines = evidence(ticket, verdict.note, criteria)
  if (verdict.status === 'fail') return say('khong-dat', { ly_do: lines, criteria, cach_thu: verdict.cach_thu })
  const anh = checkImage(ticket.ban_sua)
  writeFileSync(join(ctx.cfg.jobs, anh), verdict.image, { mode: 0o600 })
  return say('nghiem-thu-dat', { bang_chung: lines, criteria, ban_sua: ticket.ban_sua, anh, sha256: sha256(verdict.image) })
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
  screenshot(ctx.cfg.jobs, anh)
  if (status === 'unsure') return say('kiem-khong-dat', { ly_do: 'Chưa đủ căn cứ trên trang thật. ' + note, chua_ket_luan: true, anh })
  const criteria = observations(out.result.criteria), lines = evidence(ticket, note, criteria)
  if (status === 'fixed') return say('kiem-dat', { bang_chung: lines, criteria, anh })
  return say('kiem-khong-dat', { ly_do: 'Lỗi vẫn còn trên trang thật. ' + lines, criteria, anh })
}
