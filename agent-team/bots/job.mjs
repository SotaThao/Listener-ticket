// One piece of work in a private copy of the source of a project: an Agent works alone in it, then this file judges what
// it left. GĐ3 of tg-triage does the same for one project whose rules are written into it; here they come from the profile.
import { createHash } from 'node:crypto'
import { copyFileSync, cpSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { validateResult } from '../core/contracts.mjs'
import { Refused as InvalidAnswer } from '../step-journal/note.mjs'
import { answerOf, brief, FOREVER, reportOf } from './context.mjs'
import { readablePng } from './png.mjs'
import { commitBaseline, createProgressTracker, exportTree, holdsSecret, pngSize, readResult, Refused, splitModel, treeOf, writeFiles } from './tg-triage.mjs'

const JOB = /^\d{1,10}-(?:fix|repair|live)-[0-9a-f]{16}$/
const FILE_LIMIT = 120000, MAX_CHANGED = 8, DAY = 86400000
const ROLE = {
  fix: ['DEV-SUA.md', 'Hãy tái hiện, sửa, chứng minh và ghi kết quả'],
  repair: ['DEV-SUA.md', 'Hãy sửa lại theo `context/CI.json` (mục 6) và ghi kết quả'],
  live: ['QA-TRANG-THAT.md', 'Hãy kiểm tra website thật và ghi kết quả'],
}
const failedTests = tail => [...new Set([...tail.matchAll(/^\s*(?:✖|not ok \d+ -)\s+(.+?)(?:\s+\([\d.]+ms\))?\s*$/gm)].map(match => match[1]))].filter(name => name !== 'failing tests:').slice(0, 3)
const blobSha = data => createHash('sha1').update(`blob ${data.length}\0`).update(data).digest('hex')

/** Compare the copy with main byte by byte. Returns { path: text } or refuses what the Owner did not approve. */
export function changedFiles(dir, tree, scope, { bo_qua, kiem_thu_moi, tu_sinh }) {
  const seen = new Set(), changes = {}, outside = []
  const ignored = path => path === '.git' || bo_qua.test(path)
  const walk = (folder, prefix) => {
    for (const entry of readdirSync(folder, { withFileTypes: true })) {
      const path = prefix + entry.name, known = tree.get(path)
      if (ignored(path)) continue
      if (entry.isDirectory()) { walk(join(folder, entry.name), path + '/'); continue }
      seen.add(path)
      if (!known && tu_sinh.test(path)) continue
      if (known?.mode === '120000' && entry.isSymbolicLink()) continue
      if (!entry.isFile()) throw new Refused('file_type', path)
      const file = join(folder, entry.name), info = lstatSync(file)
      // A fix is a map of text. Publishing it would silently discard a chmod, even next to a valid text edit.
      if (process.platform !== 'win32' && Boolean(info.mode & 0o111) !== (known?.mode === '100755')) throw new Refused('file_mode', 'Bản sửa không thể đổi quyền chạy của ' + path)
      const data = known || info.size <= FILE_LIMIT ? readFileSync(file) : null
      if (known && blobSha(data) === known.sha) continue
      if (!(known ? scope.includes(path) : kiem_thu_moi.test(path))) { outside.push(path); continue }
      const text = data === null ? '' : data.toString('utf8')
      if (!text.trim() || data.length > FILE_LIMIT || text.includes('\0') || !Buffer.from(text).equals(data)) throw new Refused('file_content', path)
      changes[path] = text
    }
  }
  walk(dir, '')
  const within = path => path.split('/').some((_, i, parts) => ignored(parts.slice(0, i + 1).join('/')))
  for (const path of tree.keys()) if (!seen.has(path) && !within(path)) outside.push(path)
  if (outside.length) throw new Refused('scope', outside.sort().slice(0, 6).join(', '))
  const paths = Object.keys(changes)
  if (!paths.some(path => tree.has(path))) throw new Refused('no_change')
  if (paths.length > MAX_CHANGED) throw new Refused('scope', `${paths.length} tệp`)
  return changes
}

/** The libraries for this lock file, installed once and copied, so one Agent cannot leave anything for the next. */
async function libraries({ khoa, can, lenh, ra }, cache, repo, install) {
  const key = createHash('sha256').update(readFileSync(join(repo, khoa))).digest('hex').slice(0, 24), ready = join(cache, key)
  if (!existsSync(ready)) {
    const tmp = `${ready}.${process.pid}` // another bot may be installing the same
    rmSync(tmp, { recursive: true, force: true })
    for (const name of can) { mkdirSync(dirname(join(tmp, name)), { recursive: true }); copyFileSync(join(repo, name), join(tmp, name)) }
    await install(tmp, lenh)
    try { renameSync(tmp, ready) } catch (error) { if (!existsSync(ready)) throw error; rmSync(tmp, { recursive: true, force: true }) }
    for (const old of readdirSync(cache)) if (old !== key && Date.now() - statSync(join(cache, old)).mtimeMs > DAY) rmSync(join(cache, old), { recursive: true, force: true })
  }
  cpSync(join(ready, ra), join(repo, ra), { recursive: true, verbatimSymlinks: true })
}

async function prepare(ctx, job, work, signal) {
  const context = join(work, 'context'), { project, cfg } = ctx, ticket = join(cfg.tickets, project.ma, 'ticket-' + job.number)
  mkdirSync(join(work, 'evidence'), { recursive: true })
  mkdirSync(context, { recursive: true })
  const given = ['anh', 'request.md', 'messages.md', 'owner.md', 'luu-y.md', 'ban-giao'].map(name => ['context/' + name, name])
  for (const [from, to] of given) if (existsSync(join(ticket, from))) cpSync(join(ticket, from), join(context, to), { recursive: true })
  const report = reportOf(ctx, job.number)
  if (report && existsSync(report)) cpSync(report, join(context, 'tai-hien'), { recursive: true })
  if (job.kind === 'live') {
    for (const [name, source] of [['before.png', job.source], ['after.png', job.after]]) {
      const picture = join(cfg.jobs, `${source}-${name}`)
      if (JOB.test(source || '') && existsSync(picture)) copyFileSync(picture, join(context, name))
    }
    writeFileSync(join(context, 'LIVE.json'), JSON.stringify({ page: job.page, steps: job.steps, change: job.change, cause: job.cause }, null, 2))
    return null
  }
  writeFileSync(join(context, 'APPROVED.json'), JSON.stringify({ title: job.title, ...job.plan, scope: job.scope }, null, 2))
  await ctx.sync()
  const tree = await treeOf(ctx.mirror, job.main), repo = join(work, 'repo')
  await exportTree(ctx.mirror, job.main, repo)
  await commitBaseline(repo)
  if (job.kind === 'repair') {
    writeFiles(repo, job.files)
    writeFileSync(join(context, 'CI.json'), JSON.stringify(job.ci, null, 2))
  }
  const must = async (cwd, command) => {
    const { code, tail } = await ctx.deps.run(work, cwd, command, { signal })
    if (code !== 0) throw new Refused('prepare', `${command.join(' ')}: ${tail.trim().split('\n').at(-1)?.slice(0, 200) || code}`)
  }
  if (project.cai_dat) await libraries(project.cai_dat, join(cfg.data, 'work', 'deps-' + project.ma), repo, (folder, command) => ctx.deps.install(work, folder, () => must(folder, command)))
  for (const command of project.chuan_bi) await must(repo, command)
  return { repo, tree }
}

/** What the Agent has left so far tells which step it is on; it is never asked to report progress. */
function stageOf(kind, work) {
  const has = name => existsSync(join(work, 'evidence', name))
  return kind === 'live' ? 'live' : kind === 'fix' && !has('before.png') ? 'reproduce' : has('after.png') ? 'prove' : 'fix'
}

/** The commands of the project, run by us. One that fails by chance on unchanged code may be marked to get a second try. */
async function runChecks(ctx, work, repo, progress, signal) {
  const checks = []
  for (const { ten: name, lenh: command, chay_lai: twice } of ctx.project.kiem_tra) {
    const shown = command.join(' '), started = Date.now()
    progress.setStage('check', name, shown)
    let { code, tail } = await ctx.deps.run(work, repo, command, { signal })
    if (code !== 0 && twice && !signal.aborted) {
      progress.setStage('check', name, shown + ' (chạy lại một lần)')
      ;({ code, tail } = await ctx.deps.run(work, repo, command, { signal }))
    }
    checks.push({ name, ok: code === 0, seconds: Math.round((Date.now() - started) / 1000) })
    if (code === 0) continue
    writeFileSync(join(work, 'logs', `check-${name.replace(/[^\w-]/g, '-')}.log`), tail)
    const broken = failedTests(tail)
    throw Object.assign(new Refused('checks', `${shown} không đạt` + (broken.length ? ': ' + broken.join('; ').slice(0, 400) : '')), { checks })
  }
  return checks
}

/**
 * `job`: { id, number, kind, title, main, scope, plan, model, effort, files?, ci?, source?, page?, ... }. `agent` takes what
 * runAgent takes. `check: false` leaves the commands of the project out. `mayUpload` is asked right before pictures go to GitHub. Never throws for work that went wrong: `state` says it.
 */
export async function runJob(ctx, job, { bot, agent = ctx.deps.agent, check = true, mayUpload = () => true, signal = new AbortController().signal }) {
  const { cfg, project } = ctx, work = join(cfg.data, 'work', job.id), out = { id: job.id, state: 'failed', code: '', reason: '' }
  const task = { repo: project.repo, issueNumber: job.number, intent: job.kind, revision: 1 }, guard = () => { if (signal.aborted) throw new Refused('cancelled') }
  rmSync(work, { recursive: true, force: true })
  mkdirSync(join(work, 'logs'), { recursive: true })
  const first = job.kind === 'live' ? 'Chuẩn bị kiểm tra website thật' : 'Chuẩn bị mã nguồn main và môi trường'
  const progress = createProgressTracker({ key: job.id, ticketDir: work, task }, Date.now(), ctx.progress(bot), first)
  progress.setStage('prepare', 'prepare', first, splitModel(job.model))
  try {
    const source = await prepare(ctx, job, work, signal)
    guard()
    const [guide, order] = ROLE[job.kind]
    const run = await agent({
      // The private baseline created on Windows cannot discover the executable bit from its checkout.
      executables: source && [...source.tree].filter(([, entry]) => entry.mode === '100755').map(([path]) => path),
      ticketDir: work, model: job.model, effort: job.effort, project, so: job.number, storageState: null, staffSession: null, codexBin: cfg.sandbox, timeoutMs: FOREVER, signal,
      prompt: brief(ctx, [guide], work, { so: job.number, tieu_de: job.title }, `\n${order} vào \`${join(work, 'RESULT.json')}\`.`),
      onProgress: event => {
        if (event.usage) out.usage = event.usage
        progress.onAgentProgress({ ...event, stage: stageOf(job.kind, work) })
      },
    })
    if (run?.usage) out.usage = run.usage
    guard()
    // The shared runner reads only its own fields. Keep the ticket fields from the same Agent reply.
    const answer = bot === 'dev' || job.kind === 'live' ? answerOf(work, 'RESULT.json') : {}
    out.luu_y = answer.luu_y
    const result = readResult(work, job.kind), pictures = join(work, 'evidence')
    if (bot === 'dev') {
      result.checks = answer.checks
      validateResult(result, job.plan)
      if (result.steps.length !== answer.steps.length) throw new InvalidAnswer('data', 'steps phải gồm 1 đến 12 bước có nội dung.')
    }
    const keep = names => { for (const name of names) copyFileSync(join(pictures, name), join(cfg.jobs, `${job.id}-${name}`)) }
    if (job.kind === 'live') {
      result.criteria = answer.criteria
      pngSize(join(pictures, 'live.png'))
      keep(['live.png'])
      Object.assign(out, { state: 'done', result, evidence: ['live.png'] })
    } else {
      progress.setStage('check', 'check_changes', 'Đối chiếu thay đổi với phạm vi đã duyệt')
      const files = changedFiles(source.repo, source.tree, job.scope, project.tep)
      if (Object.values(files).some(holdsSecret)) throw new Refused('secret')
      const names = job.kind === 'fix' ? ['before.png', 'after.png'] : ['after.png'].filter(name => existsSync(join(pictures, name)))
      const sizes = names.map(name => pngSize(join(pictures, name)))
      const broken = names.find((name, i) => !readablePng(sizes[i].data))
      if (broken) throw new Refused('evidence', broken + ' không đọc được')
      if (job.kind === 'fix') {
        if (sizes[0].width !== sizes[1].width) throw new Refused('evidence', 'hai ảnh khác kích thước khung')
        if (sizes[0].data.equals(sizes[1].data)) throw new Refused('evidence', 'ảnh trước và sau giống hệt nhau')
      }
      const checks = check ? await runChecks(ctx, work, source.repo, progress, signal) : []
      // A check may write files too. What was tested has to be what is delivered.
      if (JSON.stringify(changedFiles(source.repo, source.tree, job.scope, project.tep)) !== JSON.stringify(files)) throw new Refused('changed_by_checks')
      keep(names)
      let uploaded = []
      if (bot === 'dev' && names.length) {
        progress.setStage('check', 'upload_evidence', 'Tải ảnh trước và sau lên GitHub')
        try {
          for (const name of names) { // one by one: the Owner may stop it in between. Half of the pictures is no evidence.
            if (!mayUpload()) { uploaded = []; break }
            uploaded.push(...await ctx.deps.upload({ ticketDir: work, task, pngs: [name] }))
          }
        } catch (error) {
          uploaded = []
           console.error(`[${bot}] ${project.ma}#${job.number}: chưa tải được ảnh: ${error.message}`) }
      }
      guard()
      Object.assign(out, { state: 'done', files, checks, evidence: names, images: Object.fromEntries(uploaded.map(image => [image.name, image.url])), result })
    }
    progress.finish('done', { stage: 'done', last_action: 'done', last_detail: 'Hoàn tất', result_summary: (job.kind === 'live' ? result.note : result.change) || null,
      verdict: job.kind !== 'live' ? 'Đã sửa và kiểm tra' : { fixed: 'Lỗi đã hết', still: 'Lỗi vẫn còn', unsure: 'Chưa đủ căn cứ' }[result.status] })
  } catch (error) {
    // The abort can surface as any error of the step it interrupted. An Agent may also have stopped on purpose.
    const code = signal.aborted ? 'cancelled' : error.code || error.message, stopped = ['blocked', 'needs_scope'].includes(error.code), known = stopped || error instanceof Refused
    // Retry a rejected answer through the normal bot loop, even when DEV has no new step to resume.
    if (!signal.aborted && error instanceof InvalidAnswer && error.field === 'luu_y') out.invalidNotes = error
    Object.assign(out, { state: stopped ? 'stopped' : 'failed', code: String(code).slice(0, 40), reason: error instanceof InvalidAnswer ? error.message : error.reason || (known ? error.detail : '') || '',
      ...(error.checks ? { checks: error.checks } : {}), ...(error.paths?.length ? { paths: error.paths } : {}) })
    if (!known && !(error instanceof InvalidAnswer)) console.error(`[${bot}] ${project.ma} ${job.id}: ${error.message}`)
    progress.finish('failed', { error: out.reason || out.code, last_action: 'error', last_detail: out.reason || out.code })
  } finally {
    // The pictures and the changes are handed over by now: only the logs and the result stay, for looking back.
    for (const name of readdirSync(work)) if (!['logs', 'RESULT.json'].includes(name)) rmSync(join(work, name), { recursive: true, force: true })
  }
  return out
}
