// The work of a machine, done by Orca: a worktree for each ticket, an agent of the vendor the model belongs to, and another
// account when one runs out. Orca is told what to do by this program; no bot and no person has to be there.
import { execFile } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { promisify } from 'node:util'
import { isQuotaError } from '../../listener/gd2-native/codex-agent.mjs'
import { accounts, agentOf, canSelect, choose, FULL } from './accounts.mjs'
import { orca } from './orca-cli.mjs'
import { put } from './pack.mjs'

const BROWSER = fileURLToPath(new URL('browser.mjs', import.meta.url))
const GIT = () => process.env.MICROBIG_GIT || 'git'
const FRESH = 2 // looks in a row at an agent that stands still before it counts as ended
const wait = (ms, signal) => new Promise(done => { const timer = setTimeout(done, ms); signal?.addEventListener('abort', () => { clearTimeout(timer); done() }, { once: true }) })
const words = (value, limit = 160) => String(value ?? '').replace(/\s+/g, ' ').trim().slice(0, limit)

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
  const FILE = join(home, 'orca.json'), STORES = join(home, 'kho')
  // Written down before anything is left behind, so the next start can clear it away.
  const read = () => { try { return JSON.parse(readFileSync(FILE, 'utf8')) } catch { return { kho: {} } } }
  const keep = change => { const next = { ...read(), ...change }; writeFileSync(FILE + '.tmp', JSON.stringify(next)); renameSync(FILE + '.tmp', FILE); return next }
  const git = async (cwd, ...args) => (await promisify(execFile)(GIT(), ['-c', 'core.autocrlf=false', '-c', 'core.longpaths=true', '-c', 'core.fsmonitor=false', '-c', 'user.name=agent-team', '-c', 'user.email=agent-team@localhost', '-c', 'commit.gpgsign=false', ...args], { cwd, windowsHide: true, maxBuffer: 64 << 20 })).stdout.trim()

  /** One store for each project. Orca knows it as a project and makes the worktrees from it. */
  async function store(name) {
    const dir = join(STORES, name), known = read().kho[name]
    if (!existsSync(join(dir, '.git'))) {
      rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 })
      mkdirSync(dir, { recursive: true })
      await git(dir, 'init', '-q', '-b', 'main')
      // The bytes stay as they came, whatever the project says, and only the code is part of a version.
      mkdirSync(join(dir, '.git', 'info'), { recursive: true })
      writeFileSync(join(dir, '.git', 'info', 'attributes'), '* -text -filter -ident -working-tree-encoding\n')
      writeFileSync(join(dir, '.git', 'info', 'exclude'), '/*\n!/repo/\n')
      await git(dir, 'commit', '-q', '--allow-empty', '-m', 'bắt đầu')
    } else if (known) return { dir, id: known }
    const { repo } = await orca(['repo', 'add', '--path', dir])
    keep({ kho: { ...read().kho, [name]: repo.id } })
    return { dir, id: repo.id }
  }
  /** Work is only started for a terminal of Orca. Ours stays empty; it is made again when Orca was restarted. */
  async function start(args, dir) {
    for (let again = false; ; again = true) {
      let handle = again ? null : read().cua_so
      if (!handle) {
        const { terminal, handle: plain } = await orca(['terminal', 'create', '--worktree', 'path:' + dir, '--title', 'agent-team'])
        keep({ cua_so: handle = terminal?.handle ?? plain })
      }
      try { return await orca(['orchestration', 'worker-start', ...args], { handle, timeout: 180000 }) } catch (error) {
        if (again || !/terminal|sender/.test(error.code)) throw error
      }
    }
  }
  const stopWork = id => orca(['orchestration', 'worker-stop', '--dispatch', id]).catch(error => log(`chưa dừng được ${id}: ${error.message}`))
  async function away({ viec, cay, nhanh, kho }) {
    if (viec) await stopWork(viec)
    if (cay) {
      await orca(['worktree', 'rm', '--worktree', 'path:' + cay, '--force'], { timeout: 180000 }).catch(error => log(`Orca chưa gỡ được ${cay}: ${error.message}`))
      rmSync(cay, { recursive: true, force: true, maxRetries: 20, retryDelay: 200 }) // pictures and words of a customer do not stay (MM-52)
    }
    if (kho && existsSync(kho)) {
      await git(kho, 'worktree', 'prune').catch(() => {})
      if (nhanh) await git(kho, 'branch', '-D', nhanh).catch(() => {})
    }
    keep({ dang: null })
  }

  const hands = {
    /** What an earlier run left: a machine that was switched off, or a program that was killed. */
    async clean() { const { dang } = read(); if (dang) await away(dang) },
    /** The machine was taken out: nothing of the projects stays, neither here nor in Orca. */
    async forget() {
      await hands.clean()
      const { kho, cua_so } = read()
      for (const id of Object.values(kho)) await orca(['project', 'setup-delete', '--setup', id, '--force']).catch(error => log(error.message))
      if (cua_so) await orca(['terminal', 'close', '--terminal', cua_so]).catch(() => {})
      rmSync(STORES, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 })
      rmSync(FILE, { force: true })
    },

    /** A worktree with the code as it was before the first change. Its folder is the folder of the job. */
    async open({ ten = 'viec-mau' }, base) {
      const name = /^[\w.-]{1,80}$/.test(ten) ? ten : 'viec', project = name.replace(/-\d+$/, ''), { dir: kho, id } = await store(project)
      await hands.clean()
      rmSync(join(kho, 'repo'), { recursive: true, force: true, maxRetries: 10, retryDelay: 100 })
      put(kho, { tep: base })
      await git(kho, 'add', '-A', '-f', '--', '.', ':(exclude).git')
      await git(kho, 'commit', '-q', '--allow-empty', '-m', `Bản gốc cho ${name}`)
      const main = await git(kho, 'rev-parse', 'HEAD')
      await git(kho, 'branch', '-D', name).catch(() => {})
      const { worktree } = await orca(['worktree', 'create', '--repo', 'id:' + id, '--name', name, '--base-branch', main, '--no-parent', '--setup', 'skip'], { timeout: 180000 })
      hands.at = { cay: worktree.path, nhanh: worktree.branch.replace(/^refs\/heads\//, ''), kho }
      keep({ dang: hands.at })
      return worktree.path
    },
    async close() { if (hands.at) await away(read().dang || hands.at); hands.at = null },

    /** Takes what runAgent takes and ends the same way. */
    async agent({ ticketDir, model, effort, prompt, signal, onProgress = () => {} }) {
      const want = agentOf(model)
      if (!want) throw Object.assign(new Error('machine_model'), { reason: `Orca trên máy trạm không chạy được model ${model}.` })
      const spec = join(home, 'viec.md'), spent = new Set(), done = () => existsSync(join(ticketDir, 'RESULT.json'))
      for (let turn = 1; ; turn++) {
        if (signal?.aborted) throw new Error('cancelled')
        const list = await accounts(), account = choose(list, want.hang, { tat: off(), spent }), before = list.find(item => item.hang === want.hang && item.chon)?.id
        onProgress({ action: 'account', detail: `${turn > 1 ? 'Đổi sang tài khoản' : 'Tài khoản'} ${account.ten}${account.goi ? ' · ' + account.goi : ''}${account.dung === null ? '' : ` · đã dùng ${Math.round(account.dung)}%`}` })
        writeFileSync(spec, [prompt, '\n---\n# Trình duyệt trên máy này', 'Máy này không có Playwright MCP. Chỗ nào hướng dẫn ghi Playwright MCP thì dùng tệp sau:',
          `- Chụp một ảnh: \`node "${BROWSER}" <địa chỉ> <ảnh.png> [rộng] [cao]\`. Địa chỉ \`file:///\` cũng mở được.`,
          `- Cần bấm, gõ hoặc xem trang: viết script Node trong \`logs/\`, \`import { chromium } from ${JSON.stringify(pathToFileURL(BROWSER).href)}\` rồi dùng như Playwright.`, '\n---\n# Cách kết thúc', 'Đọc và ghi mọi tệp chữ bằng UTF-8. Trong Windows PowerShell chỉ đọc và ghi bằng `[IO.File]::ReadAllText(<đường dẫn đầy đủ>)` và `[IO.File]::WriteAllText(<đường dẫn đầy đủ>, <chữ>)`: `Get-Content` làm hỏng tiếng Việt, `Set-Content` và `Out-File` thêm BOM vào đầu tệp. Không commit, không đẩy nhánh, không mở pull request. Khi đã ghi `RESULT.json` thì báo xong một lần bằng lệnh Orca đã cho ở trên rồi dừng. Không giao việc này cho agent khác.',
          ...(turn > 1 ? ['Lượt trước dừng giữa chừng vì hết hạn mức tài khoản. Đọc `journal/` và phần đã sửa trong `repo/`, rồi làm tiếp từ đó.'] : [])].join('\n'), { mode: 0o600 })
        let id
        // What is chosen counts for the next start only. The choice of the person at this machine comes back right after it.
        if (canSelect(want.hang) && account.id !== before) await orca(['account', 'select', '--agent', want.hang, '--account', account.id])
        try {
          ;({ dispatchId: id } = await start(['--worktree', 'path:' + ticketDir, '--agent', want.agent, '--model', want.model, ...(effort ? ['--effort', effort] : []), '--spec-file', spec, '--keep-open'], read().dang?.kho || ticketDir))
        } finally {
          rmSync(spec, { force: true })
          if (canSelect(want.hang) && before && account.id !== before) await orca(['account', 'select', '--agent', want.hang, '--account', before]).catch(error => log(`chưa trả lại tài khoản đang chọn: ${error.message}`))
        }
        keep({ dang: { ...(read().dang || { cay: ticketDir }), viec: id } })
        const said = await this.follow(id, { signal, onProgress, done })
        if (signal?.aborted) { await stopWork(id); throw new Error('cancelled') }
        if (done()) { await stopWork(id); return { usage: {} } } // Orca does not say how many tokens it took
        await stopWork(id)
        const now = (await accounts().catch(() => list)).find(item => item.hang === want.hang && item.id === account.id)
        if (!isQuotaError(said) && !(now?.dung >= FULL)) throw Object.assign(new Error('agent_stopped'), { reason: `Agent dừng khi chưa có kết quả${said ? ': ' + words(said, 200) : '.'}` })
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
        try { show = await orca(['orchestration', 'worker-show', '--dispatch', id, '--full']); silent = 0 } catch (error) {
          // Orca may be starting again or updating itself. The agent, or what it wrote, is still there.
          if (++silent === 1) onProgress({ action: 'orca', detail: 'Orca chưa trả lời, đang thử lại.' })
          if (!/not_found|unknown_dispatch/.test(error.code)) continue
          return last
        }
        try {
          const read = await orca(['orchestration', 'worker-read', '--dispatch', id, '--limit', '40', ...(cursor ? ['--cursor', String(cursor)] : [])])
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
        if (wants) {
          const what = words(wants.message || wants.title || wants.kind || 'câu hỏi')
          if (what !== asked) onProgress({ action: 'waiting', detail: `Agent chờ người trả lời trong Orca: ${asked = what}` })
          still = 0
          continue
        }
        asked = ''
        if (['succeeded', 'failed', 'stopped'].includes(worker) || ['completed', 'failed'].includes(dispatch) || ['completed', 'failed'].includes(show.dispatch?.status)) return show.dispatch?.lastFailure ? `${last} ${words(typeof show.dispatch.lastFailure === 'string' ? show.dispatch.lastFailure : JSON.stringify(show.dispatch.lastFailure), 400)}` : last
        // It ended its turn without a word to Orca. With a result that is enough, without one it will not go on by itself.
        still = activity === 'working' ? 0 : still + 1
        if (still >= (done() ? FRESH : activity ? FRESH * 3 : FRESH * 12)) return last // without any activity it is still being started
      }
    },
  }
  return hands
}
