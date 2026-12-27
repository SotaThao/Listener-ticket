// The program half of QA & Release: no AI, and the only bot that writes code to GitHub. It checks the accepted fix once
// more, keeps one pull request for each ticket, watches it, and merges only what the Owner allowed for that ticket.
import { join } from 'node:path'
import { Refused } from '../step-journal/note.mjs'
import { notesOf } from '../core/contracts.mjs'
import { loadFix, sender, whileHeld } from './context.mjs'
import { inCopy, verifyAcceptance } from './qa.mjs'
import { holdsSecret } from './tg-triage.mjs'

// Delivery, PR watching and issue creation run in separate loops. Count only consecutive rejections of the same request.
const rejected = new Map()

const stale = () => new Refused('stale', 'Hàng chờ vừa thay đổi. Dừng ghi lên GitHub.')

/** Recheck here and let the client check the same turn again before each write, without passing the claim key. */
function guardFor({ home, team, project }, request, ticket) {
  const issue = ['issue', 'find'].includes(request.op), guard = { file: join(home, 'team.sqlite'), project: project.ma }
  if (team.stopped(issue ? 'listener' : 'giao')) throw new Refused('stopped', 'Owner đã tạm dừng. Không ghi lên GitHub.')
  if (issue) {
    const channel = request.source.slice(0, request.source.lastIndexOf('/'))
    if (!team.channels().some(c => c.ma === channel && (c.bat || request.op === 'find') && c.du_an === project.ma)) throw stale()
    return guard
  }
  if (request.op === 'landing') return guard // only reads
  // A caller delivering by number can only refer to a claimed ticket of this project.
  if (!ticket && request.op === 'deliver') ticket = team.list('dang-giao').find(t => t.du_an === project.ma && t.so === request.number && t.nguoi_giu)
  if (!ticket) throw stale()
  const current = team.get(ticket.id)
  if (current.du_an !== project.ma || current.so !== request.number || !current.duyet || current.pr !== (request.pr ?? null) ||
    (current.trang_thai === 'dang-giao' && !current.nguoi_giu) ||
    current.trang_thai !== ticket.trang_thai || current.vao !== ticket.vao || current.luot !== ticket.luot ||
    current.uy_quyen !== ticket.uy_quyen || (request.op === 'merge' && !team.mayMerge(ticket.id))) throw stale()
  return { ...guard, id: ticket.id, state: ticket.trang_thai, vao: ticket.vao, luot: ticket.luot, authorized: ticket.uy_quyen }
}

/** Asks GitHub. No answer is not a failure of the ticket: the same request can be made again later. */
export async function github(ctx, request, ticket) {
  const token = ctx.token(), guard = guardFor(ctx, request, ticket)
  const answer = await ctx.deps.github({ ...request, project: ctx.project.github, guard }, token), name = 'github:' + ctx.project.ma
  if (answer.status === 'stale') throw stale()
  const key = JSON.stringify([ctx.home, ctx.project.ma, request.op, request.source ?? request.number, request.pr])
  if (answer.status === 'error' && answer.code === 'github_422') {
    const same = JSON.stringify([request.head, ticket?.vao, request.title, request.messages, request.pictures]) // a new fix or another text or picture starts again
    const count = rejected.get(key)?.same === same ? rejected.get(key).count + 1 : 1
    if (count >= 3) {
      rejected.delete(key)
      return { status: 'refused', code: answer.code }
    }
    rejected.set(key, { same, count })
  } else rejected.delete(key)
  if (answer.status === 'error') {
    if (['github_401', 'github_403', 'github_404'].includes(answer.code)) ctx.team.connectionFailed(name, `${answer.code.slice(7)}. Kiểm tra khóa GitHub và quyền của khóa.`)
    throw Object.assign(new Error('GitHub: ' + answer.code), { again: true })
  }
  ctx.team.connectionWorks(name)
  return answer
}

const request = (ctx, ticket, fix, history = ctx.team.history(ticket.id)) => ({
  number: ticket.so, title: ticket.tieu_de, files: fix.files, scope: ticket.de_xuat.tep, main: fix.main, ...(ticket.pr ? { pr: ticket.pr } : {}),
  over: history.findLast(event => event.vai === 'giao' && event.du_lieu.la)?.du_lieu.la, // the Owner has been told about this commit
  report: { changed: Object.keys(fix.files), patch_sha: ticket.ban_sua.split('@')[1], luu_y: notesOf(history),
    agent: { cause: fix.result.cause, change: fix.result.change, images: fix.images, checks: fix.checks } },
})
const REFUSED = { scope: 'có tệp ngoài phạm vi đã duyệt', path: 'có tệp không được tự sửa', secret: 'có khóa hoặc token',
  github_422: 'GitHub từ chối yêu cầu 3 lần (422)' }
const changedMain = files => ['hoi-owner', { cau_hoi: `main đã đổi tệp ${files.join(', ')} sau khi duyệt. Bản sửa này không dùng được nữa, cần đề xuất lại.`, den: 'dang-de-xuat' }]

/** Bring the branch and the pull request to the accepted fix. Returns what to say about the ticket: [event, data]. */
async function bring(ctx, ticket, fix) {
  const known = [...pullsOf(ctx.team.history(ticket.id)).keys()]
  const answer = await github(ctx, { op: 'deliver', known, ...request(ctx, ticket, fix) }, ticket)
  if (answer.status === 'done') return ['da-tao-pr', { pr: answer.pr, head: answer.head }]
  if (answer.status === 'merged') return ['merge-loi', { commit: answer.commit, ly_do: `PR #${ticket.pr} đã được merge trước khi bản sửa mới lên tới đó.` }]
  if (answer.status === 'main_changed') return changedMain(answer.files)
  if (answer.status === 'foreign') return ['hoi-owner', { cau_hoi: `Nhánh của ticket có commit không phải của hệ thống (${answer.head.slice(0, 7)}). Cho làm tiếp thì bản sửa được đặt lên trên commit đó.`, la: answer.head }]
  return ['hoi-owner', { cau_hoi: `Không đưa được bản sửa lên GitHub: ${REFUSED[answer.code] || answer.code}.` }]
}

/** Accepted by the AI. That is not enough (MM-98): the checks of the project run here again, on a clean copy. */
export async function deliver(ctx, claim) {
  const { ticket } = claim, fix = loadFix(ctx, ticket)
  const say = sender(ctx, claim, 'giao')
  // Without the picture QA judged by there is no acceptance to deliver. DEV loses no repair for it.
  if (!verifyAcceptance(ctx, ticket)) return say('thieu-bang-chung', { ly_do: 'Ảnh nghiệm thu bị thiếu hoặc không còn khớp với kết luận.' })
  const out = await whileHeld(ctx, claim, signal => inCopy(ctx, ticket, fix, 'giao', { check: true, signal }))
  if (!ctx.team.holds(claim)) throw new Refused('stale', 'Ticket đã bị dừng hoặc giao cho lượt khác.')
  if (out.code === 'checks') return say('khong-dat', { ly_do: out.reason })
  if (out.state !== 'done') throw new Refused('copy', `Chưa kiểm lại được bản sửa: ${out.code} ${out.reason}`)
  ctx.team.check('giao', claim)
  if (!verifyAcceptance(ctx, ticket)) return say('thieu-bang-chung', { ly_do: 'Ảnh nghiệm thu đã đổi trong lúc kiểm lại bản sửa.' })
  return say(...await bring(ctx, ticket, { ...fix, checks: out.checks }))
}

const WAIT = ['ci_missing', 'ci_running', 'ci_changed', 'main_unknown', 'mergeable_unknown']
const WHY = { changes_requested: 'có người yêu cầu sửa', draft: 'PR đang là bản nháp', not_mergeable: 'GitHub chưa cho merge', other_check: 'một kiểm tra khác chưa đạt', behind_main: 'main vừa đổi' }

// A look that found nothing on its way online is not repeated for the same stop of a ticket.
const settled = new Map()

/** Every pull request a ticket has had, each with what happened from then until the next one. */
function pullsOf(history) {
  const pulls = new Map()
  let events
  for (const event of history) {
    if (event.su_kien === 'da-tao-pr') pulls.set(event.du_lieu.pr, events = [])
    events?.push(event.su_kien)
  }
  return pulls
}

/** A merge can still be going online, or have failed to, whatever became of its ticket: the Owner was asked, stopped it, had it
 *  done again, or merged it by hand later. The next one waits. A deployment that failed waits only for what the Owner decides:
 *  when the ticket is over they are told, and the next one, which contains it, goes on. It may be run again, so it is looked at again.
 *  `closed`: look again at the closed ones too. Somebody can open and merge those, but asking every round costs too much. */
async function leftDeploying(ctx, project, { closed = false } = {}) {
  let found = false
  // What is at the site contains everything merged before it.
  for (const ticket of ctx.team.list().filter(t => t.du_an === project && !['da-trien-khai', 'hoan-thanh'].includes(t.trang_thai))) {
    for (const [pr, events] of pullsOf(ctx.team.history(ticket.id))) {
      const current = pr === ticket.pr, asked = current && ticket.trang_thai === 'cho-owner'
      if (current && ticket.trang_thai === 'cho-merge' || events.includes('da-merge')) continue // the first are looked at anyway
      const key = `${ctx.home} ${ticket.id} ${pr}`, known = settled.get(key)
      if (known?.vao === ticket.vao && !(closed && known.closed)) continue
      settled.delete(key)
      try {
        const seen = await github(ctx, { op: 'landing', number: ticket.so, pr })
        if (seen.status === 'refused') { // nobody knows whether it was merged, by us or by hand
          found = true
          ctx.team.notice(ticket.id, 'cho-merge', `GitHub không cho xem PR #${pr}, nên các PR sau của dự án chờ, chưa tự merge.`)
        } else if (seen.status === 'merged' && seen.deployed !== 'verified' && (asked || seen.deployed === 'waiting')) found = true
        else if (seen.status === 'merged' && seen.deployed !== 'verified') {
          if (!events.includes('merge-loi')) ctx.team.notice(ticket.id, 'cho-merge', `PR #${pr} đã merge nhưng chưa lên trang thật. Các PR sau vẫn được merge tiếp.`)
        } else if (seen.status !== 'open') settled.set(key, { vao: ticket.vao, closed: seen.status === 'closed' }) // an open one may still be merged by hand
      } catch (error) {
        if (!error.again && !(error instanceof Refused)) throw error
        if (error.again || asked) found = true
        console.error(`[giao] ${ticket.du_an}#${ticket.so}: ${error.message}`)
      }
    }
  }
  return found
}

/** One look at every pull request that is open, project by project: one that cannot be reached holds up no other. */
export async function watch(ctx) {
  if (ctx.team.stopped('giao')) return
  for (const [ma, tickets] of Map.groupBy(ctx.team.list('cho-merge'), ticket => ticket.du_an)) {
    try { await watchProject(ctx.of(ma), tickets) } catch (error) { console.error(`[giao] ${ma}: ${error.message}`) }
  }
}

/** Merging one puts a new version of the project online, so the next waits for it. */
async function watchProject(ctx, tickets) {
  const waiting = [], { team } = ctx
  let deploying = tickets.some(ticket => ticket.uy_quyen) && await leftDeploying(ctx, ctx.project.ma)
  for (const ticket of tickets) {
    try {
      const fix = loadFix(ctx, ticket), seen = await github(ctx, { op: 'look', ...request(ctx, ticket, fix) }, ticket)
      deploying ||= !['open', 'closed', 'main_changed'].includes(seen.status) && !(seen.status === 'merged' && seen.deployed === 'verified')
      waiting.push({ ticket, fix, seen })
    } catch (error) {
      deploying = true // An unreadable PR might already be deploying. Other projects have their own round.
      if (error instanceof Refused && ['stale', 'stopped'].includes(error.code)) continue
      if (error instanceof Refused) team.notice(ticket.id, 'cho-merge', error.message)
      else if (!error.again) throw error
      console.error(`[giao] ${ticket.du_an}#${ticket.so}: ${error.message}`)
    }
  }
  for (const { ticket, fix, seen } of waiting) {
    try {
      deploying = await decide(ctx, ticket, fix, seen, deploying) || deploying
    } catch (error) {
      // The ticket moved on while GitHub was asked, or GitHub did not answer. The next look starts from what is true then.
      deploying = true
      if (!error.again && !(error instanceof Refused)) throw error
      console.error(`[giao] ${ticket.du_an}#${ticket.so}: ${error.message}`)
    }
  }
}

/** Returns true when this pull request is being deployed now. */
async function decide(ctx, ticket, fix, seen, deploying) {
  const { team } = ctx, say = sender(ctx, ticket, 'giao')
  // What QA judged by has to be there for everything the program does by itself, not only for the first pull request.
  const unproven = () => !verifyAcceptance(ctx, team.get(ticket.id)) && say('thieu-bang-chung', { ly_do: 'Ảnh nghiệm thu bị thiếu hoặc không còn khớp với kết luận.' })
  if (seen.status === 'main_changed') return void say(...changedMain(seen.files))
  if (seen.status === 'refused') return void say('hoi-owner', { cau_hoi: `PR #${ticket.pr}: ${REFUSED[seen.code] || seen.code}.` })
  if (seen.status === 'merged') {
    if (seen.reasons?.includes('other_content')) {
      say('merge-loi', { commit: seen.commit, ly_do: `PR #${ticket.pr} đã merge nhưng nội dung khác bản đã nghiệm thu.` })
      return false
    }
    if (seen.deployed === 'waiting') return true
    if (seen.deployed !== 'verified') {
      say('merge-loi', { commit: seen.commit, dung_ban: true, ly_do: `PR #${ticket.pr} đã merge nhưng chưa lên trang thật: ${Object.keys(seen.proofs).filter(name => seen.proofs[name] === 'fail').join(', ')}.` })
      return false
    }
    const ours = team.history(ticket.id).some(event => event.su_kien === 'bat-dau-merge' && event.du_lieu.head === seen.head)
    say('da-merge', { commit: seen.commit, boi: ours ? 'chuong-trinh' : 'owner' })
    return false
  }
  if (seen.status === 'closed') return void say('hoi-owner', { cau_hoi: `PR #${ticket.pr} đã bị đóng mà chưa merge.` })
  const reasons = seen.reasons
  if (reasons.includes('other_content')) return void say('hoi-owner', { cau_hoi: `PR #${ticket.pr} có nội dung khác bản đã nghiệm thu.`, la: seen.head })
  if (seen.conflict || (ticket.uy_quyen && reasons.includes('behind_main'))) {
    if (!seen.conflict && deploying) return // it would only have to be brought up to date again
    if (unproven()) return
    const [event, data] = await bring(ctx, ticket, fix)
    if (event !== 'da-tao-pr') say(event, data)
    return
  }
  if (reasons.some(reason => ['ci_failed', 'job_failed'].includes(reason))) {
    const log = seen.log && !holdsSecret(seen.log) ? '\n' + seen.log : ''
    return void say('ci-loi', { ly_do: `CI không đạt${seen.step ? ' ở bước ' + seen.step : ''}.${log}` })
  }
  if (!ticket.uy_quyen || reasons.some(reason => WAIT.includes(reason))) return
  if (reasons.length) return void team.notice(ticket.id, 'cho-merge', `PR #${ticket.pr} chưa tự merge được: ${reasons.map(reason => WHY[reason] || reason).join(', ')}.`)
  if (deploying || !team.mayMerge(ticket.id)) return
  if (await leftDeploying(ctx, ctx.project.ma, { closed: true })) return true
  if (!team.mayMerge(ticket.id) || unproven()) return
  say('bat-dau-merge', { head: seen.head })
  const done = await github(ctx, { op: 'merge', ...request(ctx, ticket, fix), head: seen.head }, ticket)
  if (done.status === 'refused') say('hoi-owner', { cau_hoi: `PR #${ticket.pr}: ${REFUSED[done.code] || done.code}.` })
  if (done.status === 'main_changed') say(...changedMain(done.files))
  return true // Even a lost merge receipt must not let a second merge start this round.
}
