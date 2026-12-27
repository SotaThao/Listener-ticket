// The work of a machine, done by Orca: a worktree for each ticket, an agent of the vendor the model belongs to, and another
// account when one runs out. Orca is told what to do by this program; no bot and no person has to be there.
import { execFile } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { existsSync, lstatSync, mkdirSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { promisify } from 'node:util'
import { isQuotaError } from '../../listener/gd2-native/codex-agent.mjs'
import { accounts, agentOf, canSelect, choose, FULL, SYSTEM } from './accounts.mjs'
import { orca } from './orca-cli.mjs'
import { put } from './pack.mjs'

const BROWSER = fileURLToPath(new URL('browser.mjs', import.meta.url))
const GIT = () => process.env.MICROBIG_GIT || 'git'
const FRESH = 2 // looks in a row at an agent that stands still before it counts as ended
const wait = (ms, signal) => sleep(ms, undefined, { signal }).catch(error => { if (!signal?.aborted) throw error })
const words = (value, limit = 160) => String(value ?? '').replace(/\s+/g, ' ').trim().slice(0, limit)

/** One folder can have two names: a link (macOS: /tmp), or a short name on Windows. Git answers with the real one. */
const real = path => { try { return realpathSync.native(path) } catch { return path } }
const samePath = (a, b) => relative(real(a), real(b)) === ''

/** What the agent said or did last, as one line for the Owner. */
function told(blocks) {
  for (const block of [...blocks].reverse()) {
    if (block.type === 'text' && words(block.text)) return { action: 'message', detail: words(block.text) }
    if (block.type === 'tool-call') return { action: 'tool', detail: words(`${block.name || 'công cụ'}: ${typeof block.input === 'string' ? block.input : block.input?.command ?? JSON.stringify(block.input ?? '')}`) }
  }
  return null
}

/** `home`: the folder of the machine program. `off`: the accounts the Owner switched off, asked each time. */
export function orcaHands({ home, off = () => [], every = 5000, log = () => {} }) {
  const FILE = join(home, 'orca.json'), STORES = join(home, 'kho'), spec = join(home, 'viec.md')
  // Written down before anything is left behind, so the next start can clear it away.
  const read = () => { try { return JSON.parse(readFileSync(FILE, 'utf8')) } catch (error) { if (error.code === 'ENOENT') return { kho: {} }; throw error } }
  const keep = change => { const next = { ...read(), ...change }; writeFileSync(FILE + '.tmp', JSON.stringify(next)); renameSync(FILE + '.tmp', FILE); return next }
  const pendingStop = () => read().con?.some(item => item.viec)
  const pendingError = () => Object.assign(new Error('machine_pending'), { reason: 'Đang chờ Orca xác nhận đã dừng Agent cũ. Sẽ thử lại.' })
  // A lost create reply leaves only a unique title or the exact private store path to look up.
  async function recoverCreation() {
    const { tao, kho } = read()
    if (!tao) return
    const kind = tao.title ? 'terminal' : 'repo'
    const result = await orca([kind, 'list'], { timeout: 15000 })
    const items = result[kind + 's'] ?? result.items ?? result
    if (!Array.isArray(items)) throw new Error('Orca chưa trả danh sách ' + kind + '.')
    const field = tao.title ? 'title' : 'path'
    const found = items.filter(item => tao.title ? item?.title === tao.title : item?.path && samePath(item.path, tao.dir))
    if (!found.length && items.some(item => typeof item?.[field] !== 'string')) throw new Error('Thiếu ' + field + ' trong danh sách ' + kind + ' của Orca.')
    if (found.length > 1) throw new Error('Chưa xác định được ' + kind + ' vừa tạo.')
    const [item] = found
    if (!item) keep({ tao: null })
    else if (tao.title && item.handle) keep({ cua_so: item.handle, tao: null })
    else if (!tao.title && item.id) keep({ kho: { ...kho, [tao.name]: item.id }, tao: null })
    else throw new Error('Thiếu mã ' + kind + ' vừa tạo.')
  }
  const git = async (cwd, ...args) => (await promisify(execFile)(GIT(), ['-c', 'core.autocrlf=false', '-c', 'core.longpaths=true', '-c', 'core.fsmonitor=false', '-c', 'user.name=agent-team', '-c', 'user.email=agent-team@localhost', '-c', 'commit.gpgsign=false', ...args], { cwd, windowsHide: true, maxBuffer: 64 << 20 })).stdout.trim()

  /** One store for each project. Orca knows it as a project and makes the worktrees from it. */
  async function store(name) {
    const dir = join(STORES, name), known = read().kho[name]
    if (!existsSync(join(dir, '.git'))) {
      rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 })
      mkdirSync(dir, { recursive: true })
      await git(dir, 'init', '-q', '-b', 'main')
    } else if (known) return { dir, id: known }
    if (!await git(dir, 'rev-parse', '--verify', 'HEAD').catch(() => '')) {
      // The bytes stay as they came, whatever the project says, and only the code is part of a version.
      mkdirSync(join(dir, '.git', 'info'), { recursive: true })
      writeFileSync(join(dir, '.git', 'info', 'attributes'), '* -text -filter -ident -working-tree-encoding\n')
      writeFileSync(join(dir, '.git', 'info', 'exclude'), '/*\n!/repo/\n')
      await git(dir, 'commit', '-q', '--allow-empty', '-m', 'bắt đầu')
    }
    keep({ tao: { name, dir } })
    const { repo } = await orca(['repo', 'add', '--path', dir])
    if (!repo?.id) throw new Error('Orca chưa trả mã dự án vừa tạo.')
    keep({ kho: { ...read().kho, [name]: repo.id }, tao: null })
    return { dir, id: repo.id }
  }
  /** Work is only started for a terminal of Orca. Ours stays empty; it is made again when Orca was restarted. */
  async function start(args, dir, signal) {
    for (let again = false; ; again = true) {
      let handle = again ? null : read().cua_so
      if (!handle) {
        const title = 'agent-team-' + randomBytes(12).toString('hex')
        keep({ tao: { title }, cua_so: null })
        const { terminal, handle: plain } = await orca(['terminal', 'create', '--worktree', 'path:' + dir, '--title', title])
        handle = terminal?.handle ?? plain
        if (!handle) throw new Error('Orca chưa trả mã terminal vừa tạo.')
        keep({ cua_so: handle, tao: null })
      }
      if (signal?.aborted) throw new Error('cancelled')
      try { return await orca(['orchestration', 'worker-start', ...args], { handle, timeout: 180000 }) } catch (error) {
        if (again || !/terminal|sender/.test(error.code)) throw error
      }
    }
  }
  /** Missing resources include a previous successful command whose reply was lost. */
  async function remove(args) {
    try { await orca(args, { timeout: 15000 }); return true } catch (error) {
      if (/not_found|unknown_dispatch|already_stopped/.test(error.code)) return true
      log('Orca chưa dọn được ' + args.slice(0, 2).join(' ') + ': ' + error.message)
      return false
    }
  }
  const stopWork = id => remove(['orchestration', 'worker-stop', '--dispatch', id])
  /** NULs keep paths with spaces and Vietnamese characters intact. Never take the store itself. */
  async function treesOf(kho) {
    const list = await git(kho, 'worktree', 'list', '--porcelain', '-z')
    return list.split('\0\0').slice(1).filter(Boolean).map(item => {
      const [path, ...fields] = item.split('\0')
      return { cay: path.slice(9), nhanh: fields.find(line => line.startsWith('branch refs/heads/'))?.slice(18),
        goc: fields.find(line => line.startsWith('HEAD '))?.slice(5), stale: fields.some(line => line.startsWith('prunable')) }
    })
  }
  /** Only unfinished commands go back on the list. A later retry must not delete a new branch or a reused directory. */
  async function away({ viec, cay, nhanh, kho, goc, dau, du_an, cua_so }) {
    const left = {}
    if (viec && !await stopWork(viec)) left.viec = viec
    if (du_an && !await remove(['project', 'setup-delete', '--setup', du_an, '--force'])) left.du_an = du_an
    if (cua_so && !await remove(['terminal', 'close', '--terminal', cua_so])) left.cua_so = cua_so
    const repo = kho && existsSync(join(kho, '.git'))
    const tree = repo && nhanh && (await treesOf(kho)).find(item => item.nhanh === nhanh)
    // A stop may have caught worker-start just before it returned the dispatch id.
    if (!viec && tree && cay) {
      const { dang } = read()
      if (dang?.cay === cay && dang.viec && !await stopWork(dang.viec)) left.viec = dang.viec
    }
    // Before create returns only the reserved random branch is known. Afterwards require the checkout's own marker too.
    const reserved = !cay
    const owned = () => {
      const marker = join(tree.cay, '.agent-team-id'), info = lstatSync(marker, { throwIfNoEntry: false })
      return !info ? reserved : info.isFile() && readFileSync(marker, 'utf8') === dau
    }
    if (tree && (!dau || tree.goc !== goc || tree.stale || !tree.nhanh.endsWith('-' + dau)
      || cay && !samePath(cay, tree.cay) || !owned())) return left
    cay ||= tree?.cay
    if (cay && (tree || !existsSync(cay))) {
      if (!await remove(['worktree', 'rm', '--worktree', 'path:' + cay, '--force'])) left.cay = cay
      if (tree && existsSync(cay)) {
        if (!owned()) return left
        rmSync(cay, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
      }
    }
    if (repo && tree) {
      await git(kho, 'worktree', 'prune')
      const tip = await git(kho, 'branch', '--list', nhanh, '--format=%(objectname)')
      if (tip && goc === tip && !(await treesOf(kho)).some(item => item.nhanh === nhanh)) await git(kho, 'update-ref', '-d', 'refs/heads/' + nhanh, goc)
    }
    return left
  }
  /** One damaged store or an unresponsive command must not prevent cleanup of the others. */
  async function clear(items) {
    const left = []
    for (const item of items.filter(Boolean)) {
      const { sau, lan = 0, ...pending } = item
      if (sau > Date.now()) { left.push(item); continue }
      let rest = pending
      try { rest = await away(pending) } catch (error) { log('chưa dọn được việc cũ: ' + error.message) }
      if (Object.keys(rest).length) left.push({ ...rest, lan: lan + 1, sau: lan ? Date.now() + Math.min(3600000, 15000 * 2 ** lan) : 0 })
    }
    return left
  }
  /** The person at this machine gets the chosen account back, unless they have chosen another one meanwhile. */
  async function giveBack() {
    const { chon } = read()
    if (!chon) return
    try {
      const now = (await accounts({ timeout: 15000 })).find(item => item.hang === chon.hang && item.chon)?.id
      if (now === chon.sau) await orca(['account', 'select', '--agent', chon.hang, '--account', chon.truoc], { timeout: 15000 })
      keep({ chon: null })
    } catch (error) { log(`chưa trả lại tài khoản đang chọn: ${error.message}`) }
  }

  const hands = {
    /** What an earlier run left: a machine that was switched off, or a program that was killed. */
    async clean(force = false) {
      await giveBack()
      try { rmSync(spec, { force: true }) } catch (error) { log('chưa xóa được tệp giao việc: ' + error.message) }
      const { dang, con = [] } = read()
      if (dang || con.length) keep({ con: await clear([dang, ...con.map(item => force ? { ...item, sau: 0 } : item)]), dang: null })
      await recoverCreation()
    },
    async ready() {
      if (pendingStop() || read().tao || read().dang) await hands.clean()
      return !pendingStop()
    },
    /** The machine was taken out: nothing of the projects stays, neither here nor in Orca. */
    async forget() {
      await hands.clean(true)
      const { kho, cua_so, con = [], chon } = read(), held = [], projects = [], dirs = []
      // Keep a reused checkout's parent store, but finish the other projects and terminal.
      for (const [name, du_an] of Object.entries(kho)) {
        const dir = join(STORES, name)
        try {
          if (!/^\w[\w.-]{0,79}$/.test(name)) throw new Error('tên kho không hợp lệ')
          if (existsSync(join(dir, '.git')) && ((await treesOf(dir)).length ||
            (await git(dir, 'branch', '--list', '--format=%(refname:short)')).split('\n').some(branch => branch !== 'main'))) {
            throw new Error('worktree hoặc nhánh chưa xác định được chủ')
          }
          projects.push({ du_an })
          dirs.push(dir)
        } catch (error) {
          held.push([name, du_an])
          log('Giữ lại kho ' + name + ': ' + error.message)
        }
      }
      const pending = [...con, ...await clear([...projects, cua_so && { cua_so }])]
      for (const dir of held.length ? dirs : [STORES]) rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 })
      if (held.length || pending.length || chon || existsSync(spec)) {
        keep({ kho: Object.fromEntries(held), cua_so: null, con: pending })
        return false
      }
      rmSync(FILE, { force: true })
      return true
    },

    /** A worktree with the code as it was before the first change. Its folder is the folder of the job. */
    async open({ ten = 'viec-mau' }, base) {
      await hands.clean()
      if (pendingStop()) throw pendingError()
      const name = /^\w[\w.-]{0,79}$/.test(ten) ? ten : 'viec', project = name.replace(/-\d+$/, ''), { dir: kho, id } = await store(project)
      rmSync(join(kho, 'repo'), { recursive: true, force: true, maxRetries: 10, retryDelay: 100 })
      put(kho, { tep: base })
      // Git for Windows would keep the previous ticket's mode instead of reading it from the new checkout.
      if (process.platform === 'win32') await git(kho, 'read-tree', '--empty')
      await git(kho, 'add', '-A', '-f', '--', '.', ':(exclude).git')
      if (process.platform === 'win32') {
        const run = base.filter(([, , mode]) => mode === 1).map(([path]) => path)
        for (let i = 0; i < run.length; i += 50) await git(kho, 'update-index', '--chmod=+x', '--', ...run.slice(i, i + 50))
      }
      await git(kho, 'commit', '-q', '--allow-empty', '-m', `Bản gốc cho ${name}`)
      const main = await git(kho, 'rev-parse', 'HEAD')
      const dau = randomBytes(12).toString('hex'), nhanh = name + '-' + dau
      keep({ dang: { kho, nhanh, goc: main, dau } })
      const { worktree } = await orca(['worktree', 'create', '--repo', 'id:' + id, '--name', nhanh, '--base-branch', main, '--no-parent', '--setup', 'skip'], { timeout: 180000 })
      writeFileSync(join(worktree.path, '.agent-team-id'), dau, { flag: 'wx' })
      keep({ dang: { cay: worktree.path, nhanh: worktree.branch.replace(/^refs\/heads\//, ''), kho, goc: main, dau } })
      return worktree.path
    },
    async close() {
      await giveBack()
      const { dang, con = [] } = read()
      if (dang) keep({ con: [...con, ...await clear([dang])], dang: null })
    },

    /** Takes what runAgent takes and ends the same way. */
    async agent({ ticketDir, model, effort, prompt, signal, onProgress = () => {} }) {
      const want = agentOf(model)
      if (!want) throw Object.assign(new Error('machine_model'), { reason: `Orca trên máy trạm không chạy được model ${model}.` })
      if (pendingStop() || read().dang?.viec) throw pendingError()
      await recoverCreation()
      const spent = new Set(), result = join(ticketDir, 'RESULT.json')
      const done = () => {
        try { JSON.parse(readFileSync(result, 'utf8').replace(/^\uFEFF/, '')); return true } catch { return false }
      }
      // One of an earlier start would look like the result of this one, also when this one runs out of its limit.
      for (let turn = 1; ; turn++) {
        if (signal?.aborted) throw new Error('cancelled')
        rmSync(result, { force: true })
        await giveBack()
        const list = await accounts({ signal }), account = choose(list, want.hang, { tat: off(), spent }), before = list.find(item => item.hang === want.hang && item.chon)?.id
        onProgress({ action: 'account', detail: `${turn > 1 ? 'Đổi sang tài khoản' : 'Tài khoản'} ${account.ten}${account.goi ? ' · ' + account.goi : ''}${account.dung === null ? '' : ` · đã dùng ${Math.round(account.dung)}%`}` })
        writeFileSync(spec, [prompt, '\n---\n# Trình duyệt trên máy này', 'Máy này không có Playwright MCP. Chỗ nào hướng dẫn ghi Playwright MCP thì dùng tệp sau:',
          `- Chụp một ảnh: \`node "${BROWSER}" <địa chỉ> <ảnh.png> [rộng] [cao]\`. Địa chỉ \`file:///\` cũng mở được.`,
          `- Cần bấm, gõ hoặc xem trang: viết script Node trong \`logs/\`, \`import { chromium } from ${JSON.stringify(pathToFileURL(BROWSER).href)}\` rồi dùng như Playwright.`, '\n---\n# Cách kết thúc', 'Đọc và ghi mọi tệp chữ bằng UTF-8. Trong Windows PowerShell chỉ đọc và ghi bằng `[IO.File]::ReadAllText(<đường dẫn đầy đủ>)` và `[IO.File]::WriteAllText(<đường dẫn đầy đủ>, <chữ>)`: `Get-Content` làm hỏng tiếng Việt, `Set-Content` và `Out-File` thêm BOM vào đầu tệp. Không commit, không đẩy nhánh, không mở pull request. Khi đã ghi `RESULT.json` thì báo xong một lần bằng lệnh Orca đã cho ở trên rồi dừng. Không giao việc này cho agent khác.',
          ...(turn > 1 ? ['Lượt trước dừng giữa chừng vì hết hạn mức tài khoản. Đọc `journal/` và phần đã sửa trong `repo/`, rồi làm tiếp từ đó.'] : [])].join('\n'), { mode: 0o600 })
        let id
        // What is chosen counts for the next start only. The choice of the person at this machine comes back right after it.
        // It is written down first, so that a program that is stopped in between gives it back at its next start.
        try {
          if (signal?.aborted) throw new Error('cancelled')
          if (canSelect(want.hang) && account.id !== before) {
            if (read().chon) throw Object.assign(new Error('machine_login'), { reason: 'Orca chưa trả được lựa chọn tài khoản trước đó.' })
            keep({ chon: { hang: want.hang, truoc: before ?? SYSTEM, sau: account.id } })
            await orca(['account', 'select', '--agent', want.hang, '--account', account.id])
          }
          ;({ dispatchId: id } = await start(['--worktree', 'path:' + ticketDir, '--agent', want.agent, '--model', want.model, ...(effort ? ['--effort', effort] : []), '--spec-file', spec, '--keep-open'], read().dang?.kho || ticketDir, signal))
          keep({ dang: { ...(read().dang || { cay: ticketDir }), viec: id } })
        } finally {
          await giveBack()
          rmSync(spec, { force: true })
        }
        const said = await this.follow(id, { signal, onProgress, done })
        const stopped = await stopWork(id), { dang } = read()
        if (stopped && dang?.viec === id) keep({ dang: { ...dang, viec: null } })
        if (signal?.aborted) throw new Error('cancelled')
        if (done()) return { usage: {} } // Orca does not say how many tokens it took
        if (!stopped) throw Object.assign(new Error('agent_stopped'), { reason: 'Orca chưa xác nhận đã dừng Agent cũ nên chưa thể đổi tài khoản.' })
        const now = (await accounts().catch(() => list)).find(item => item.hang === want.hang && item.id === account.id)
        if (!isQuotaError(said) && !(now?.dung >= FULL)) throw Object.assign(new Error('agent_stopped'), { reason: existsSync(result) ? 'Agent đã dừng nhưng RESULT.json chưa phải JSON hợp lệ.' : `Agent dừng khi chưa có kết quả${said ? ': ' + words(said, 200) : '.'}` })
        spent.add(account.id)
      }
    },

    /** Watches one dispatch until it has ended. Returns the last words of the agent. */
    async follow(id, { signal, onProgress, done }) {
      let cursor, last = '', asked = '', still = 0, silent = 0
      for (;;) {
        await wait(every, signal)
        if (signal?.aborted) return last
        let show
        try { show = await orca(['orchestration', 'worker-show', '--dispatch', id, '--full'], { signal }); silent = 0 } catch (error) {
          if (signal?.aborted) return last
          // Orca may be starting again or updating itself. The agent, or what it wrote, is still there.
          if (++silent === 1) onProgress({ action: 'orca', detail: 'Orca chưa trả lời, đang thử lại.' })
          if (!/not_found|unknown_dispatch/.test(error.code)) continue
          return last
        }
        try {
          const read = await orca(['orchestration', 'worker-read', '--dispatch', id, '--limit', '40', ...(cursor ? ['--cursor', String(cursor)] : [])], { signal })
          for (const message of read.transcript?.messages || []) {
            if (message.role !== 'assistant') continue
            const event = told(message.blocks || [])
            if (event) onProgress(event)
            const text = (message.blocks || []).filter(block => block.type === 'text').map(block => block.text).join(' ')
            if (text.trim()) last = text
          }
          cursor = read.cursor ?? cursor
        } catch { /* the next look shows it */ }
        const { worker, dispatch, activity } = show.projection?.stage || {}, wants = show.observation?.agentWait
        // A completed dispatch may still carry the previous question.
        if (['succeeded', 'failed', 'stopped'].includes(worker) || ['completed', 'failed'].includes(dispatch) || ['completed', 'failed'].includes(show.dispatch?.status)) return show.dispatch?.lastFailure ? `${last} ${words(typeof show.dispatch.lastFailure === 'string' ? show.dispatch.lastFailure : JSON.stringify(show.dispatch.lastFailure), 400)}` : last
        if (wants) {
          const what = words(wants.message || wants.title || wants.kind || 'câu hỏi')
          if (what !== asked) onProgress({ action: 'waiting', detail: `Agent chờ người trả lời trong Orca: ${asked = what}` })
          still = 0
          continue
        }
        asked = ''
        // It ended its turn without a word to Orca. With a result that is enough, without one it will not go on by itself.
        still = activity === 'working' ? 0 : still + 1
        if (still >= (done() ? FRESH : activity ? FRESH * 3 : FRESH * 12)) return last // without any activity it is still being started
      }
    },
  }
  return hands
}
