// The journal of one project: a bare Git repository that only this program writes to. No working tree, so a crash leaves
// nothing half written: a step is there with its commit, or it is not there. The right to write a ticket is a ref too
// (refs/leases/N, never pushed), so "still the newest attempt" and "saved" are decided in one transaction.
import { execFile } from 'node:child_process'
import { createHash, randomBytes } from 'node:crypto'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { FINAL, format, parseNote, readFields, Refused, STEP } from './note.mjs'
import { holdsSecret } from './secret.mjs'

const MAIN = 'refs/heads/main', REMOTE = 'refs/remotes/origin/main'
const PATCH_LIMIT = 10 << 20
export const REQUEST_LIMIT = 16 << 20
const STATES = ['xong', 'that-bai', 'nhan-tiep', 'dinh-chinh']
const SHA = /^[0-9a-f]{40}$/
const devNull = process.platform === 'win32' ? 'nul' : '/dev/null'
const sha256 = data => createHash('sha256').update(data).digest('hex')
const two = n => String(n).padStart(2, '0')

/** Git with nobody's settings. HOME stays, for the key of ssh. */
function git(home, args, { input, env = {}, cwd } = {}) {
  return new Promise((resolve, reject) => {
    const child = execFile('git', ['-c', 'core.autocrlf=false', '-c', 'core.hooksPath=' + devNull, '-c', 'core.fsync=all', '-c', 'core.quotePath=false',
      ...(home ? ['--git-dir', join(home, 'journal.git')] : []), ...args], {
      cwd, encoding: 'buffer', maxBuffer: 64 << 20, windowsHide: true,
      env: { ...process.env, LC_ALL: 'C', GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: devNull, GIT_TERMINAL_PROMPT: '0', GCM_INTERACTIVE: 'never',
        GIT_AUTHOR_NAME: 'step-journal', GIT_AUTHOR_EMAIL: 'step-journal@localhost', GIT_COMMITTER_NAME: 'step-journal', GIT_COMMITTER_EMAIL: 'step-journal@localhost', ...env },
    }, (error, stdout, stderr) => {
      if (!error) return resolve(stdout)
      // An address may carry a login.
      const said = stderr.toString().trim().split('\n').at(-1).replace(/\/\/[^/@\s]*@/g, '//').slice(0, 200)
      reject(Object.assign(new Error(`git ${args[0]}: ${said || error.code}`), { exit: error.code }))
    })
    child.stdin.on('error', () => {})
    child.stdin.end(input ?? '')
  })
}
const line = async (...args) => (await git(...args)).toString().trim()
const refOf = (home, ref) => line(home, ['rev-parse', '--verify', '--quiet', ref]).catch(() => '')
const blob = (home, data) => line(home, ['hash-object', '-w', '--stdin'], { input: data })
const show = (home, commit, path) => git(home, ['cat-file', 'blob', `${commit}:${path}`])

export async function init({ home, project, remote, client }) {
  if (!/^[a-z][a-z0-9-]{0,40}$/.test(project || '')) throw new Refused('project', 'Tên dự án chỉ gồm chữ thường, số và dấu gạch ngang.')
  if (existsSync(join(home, 'journal.git'))) throw new Refused('exists', 'Nơi này đã có nhật ký.')
  mkdirSync(home, { recursive: true, mode: 0o700 })
  await git(null, ['init', '--quiet', '--bare', '--initial-branch=main', join(home, 'journal.git')])
  if (remote) {
    await git(home, ['remote', 'add', 'origin', remote])
    await git(home, ['fetch', '--quiet', '--no-tags', 'origin'])
  }
  let start = await refOf(home, REMOTE)
  if (!start) {
    const empty = await line(home, ['mktree'])
    start = await line(home, ['commit-tree', empty, '-m', 'Nhật ký ' + project])
  }
  await git(home, ['update-ref', MAIN, start, ''])
  writeFileSync(join(home, 'config.json'), JSON.stringify({ project, client: client || null }, null, 2) + '\n', { mode: 0o600 })
}

export const configOf = home => JSON.parse(readFileSync(join(home, 'config.json'), 'utf8'))

/** Notes go to GitHub and stay in its history, so this runs before anything is written. */
function clean(where, text, personal = true) {
  if (holdsSecret(text)) throw new Refused('secret', `${where} có khóa hoặc token. Bỏ đi rồi lưu lại.`)
  if (!personal) return
  if (/(?:password|passwd|mật khẩu|api[_ -]?key|secret|token)\s*[:=]\s*["'`]?[^\s"'`]{8,}/i.test(text)) throw new Refused('secret', `${where} có vẻ chứa mật khẩu. Bỏ đi rồi lưu lại.`)
  if (/(?<![\d.])(?:\+?84|0)[ .-]?[35789](?:[ .-]?\d){8}(?![\d.])/.test(text)) throw new Refused('personal', `${where} có số điện thoại. Thay bằng mô tả rồi lưu lại.`)
  if (/(?<![\w.])(?!git@)[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b/i.test(text)) throw new Refused('personal', `${where} có địa chỉ email. Thay bằng mô tả rồi lưu lại.`)
}

const ticketNumber = value => {
  if (!Number.isInteger(value) || value < 1 || value > 9999999999) throw new Refused('ticket', 'Số ticket không hợp lệ.')
  return value
}

/** Everything the journal has on a ticket at one commit. */
async function look(home, commit, ticket) {
  const listed = (await line(home, ['ls-tree', '-r', '--name-only', commit])).split('\n')
  const own = new RegExp(`^(\\d{4}/ticket-${ticket})/(.+)$`)
  const names = listed.map(path => own.exec(path)).filter(Boolean)
  if (!names.length) return { folder: null, steps: [] }
  const folder = names[0][1]
  const steps = []
  for (const [, , name] of names) if (/^buoc-\d+\.md$/.test(name)) {
    const text = (await show(home, commit, `${folder}/${name}`)).toString()
    steps.push({ ...readFields(text), ten: /^# Bước \d+: (.*)$/m.exec(text)?.[1] || '', text })
  }
  return { folder, steps: steps.sort((a, b) => a.buoc - b.buoc) }
}

async function leaseOf(home, ticket) {
  const oid = await refOf(home, 'refs/leases/' + ticket)
  return oid ? { oid, ...JSON.parse(await git(home, ['cat-file', 'blob', oid])) } : null
}

/** The attempt that asks has to be the newest one of its ticket. An older one, or one of another ticket, gets nothing. */
async function allowed(home, { ticket, token }) {
  const lease = await leaseOf(home, ticketNumber(ticket))
  if (!lease || typeof token !== 'string' || lease.key !== sha256(token)) throw new Refused('stale', 'Lượt này không còn hiệu lực: ticket đã giao cho lượt khác. Dừng lại, không làm tiếp.')
  if (lease.closed) throw new Refused('closed', 'Ticket đã có kết luận.')
  return lease
}

/** Commit on what `build` was given, or build again when another ticket was saved in between. */
async function save(home, lease, build) {
  for (let turn = 0; ; turn++) {
    const parent = await line(home, ['rev-parse', MAIN])
    const { files, message, reply, leaseAfter } = await build(parent)
    if (!files) return reply
    const dir = mkdtempSync(join(tmpdir(), 'journal-'))
    let commit
    try {
      const env = { GIT_INDEX_FILE: join(dir, 'index') }
      await git(home, ['read-tree', parent], { env })
      const rows = []
      for (const [path, data] of Object.entries(files)) rows.push(`100644 ${await blob(home, data)}\t${path}\n`)
      await git(home, ['update-index', '--index-info'], { env, input: rows.join('') })
      commit = await line(home, ['commit-tree', await line(home, ['write-tree'], { env }), '-p', parent, '-m', message])
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
    const ref = 'refs/leases/' + lease.ticket
    const change = leaseAfter ? `update ${ref} ${await blob(home, JSON.stringify(leaseAfter))} ${lease.oid}` : `verify ${ref} ${lease.oid}`
    try {
      await git(home, ['update-ref', '--stdin'], { input: `${change}\nupdate ${MAIN} ${commit} ${parent}\n` })
      return reply
    } catch (error) {
      if ((await leaseOf(home, lease.ticket))?.oid !== lease.oid) throw new Refused('stale', 'Lượt này không còn hiệu lực: ticket đã giao cho lượt khác. Dừng lại, không làm tiếp.')
      if (turn > 40) throw error
      await new Promise(resolve => setTimeout(resolve, 20 + Math.random() * 80))
    }
  }
}

const now = () => new Date(Date.now() + 7 * 3600000).toISOString().slice(0, 19) + '+07:00'

function summary(project, lease, steps, state) {
  const last = steps.at(-1), { parts } = parseNote(last.text, STEP)
  const cell = text => text.replace(/\s+/g, ' ').replaceAll('|', '\\|').slice(0, 160)
  const tried = steps.filter(step => step.trang_thai === 'that-bai').map(step => `- Bước ${step.buoc}: ${cell(step.ten)}`)
  return format({ du_an: project, ticket: lease.ticket, trang_thai: state, buoc_moi_nhat: last.buoc, luot: last.luot, phien_ban_goc: last.phien_ban_goc,
    patch: last.patch, cap_nhat: last.thoi_diem }, `Ticket ${lease.ticket}: ${lease.title}`, {
    'Đang ở đâu': `Bước ${last.buoc}: ${last.ten}\n\n${parts['Đã hiểu']}`,
    'Cách đang làm và lý do': parts['Đã chọn'],
    'Bước không thành': tried.join('\n') || 'Không có',
    'Chưa chắc': parts['Chưa chắc'],
    'Bước tiếp theo': parts['Bước tiếp theo'],
    'Các bước': ['| Bước | Lượt | Agent | Máy | Kết quả | Tên |', '| --- | --- | --- | --- | --- | --- |',
      ...steps.map(s => `| ${s.buoc} | ${s.luot} | ${cell(s.agent)} | ${cell(s.may)} | ${s.trang_thai} | ${cell(s.ten)} |`)].join('\n'),
  })
}

/** Coordinator only: hand a ticket to an Agent. Whoever had it before can no longer save. */
export async function open(home, { ticket, title, year, base, machine, agent, model, startOver = false }) {
  ticketNumber(ticket)
  for (const [name, value] of Object.entries({ title, machine, agent, model })) {
    if (typeof value !== 'string' || !value.trim() || value.length > 200 || /[\0-\x1f]/.test(value)) throw new Refused('open', `Thiếu hoặc sai: ${name}.`)
    clean(name, value)
  }
  year ??= new Date().getFullYear()
  if (!Number.isInteger(year) || year < 2000 || year > 9999) throw new Refused('open', 'Năm không hợp lệ.')
  const { folder, steps } = await look(home, await line(home, ['rev-parse', MAIN]), ticket)
  const last = steps.at(-1), before = await leaseOf(home, ticket)
  base = String(base || last?.phien_ban_goc || '')
  if (!SHA.test(base)) throw new Refused('base', 'Cần mã commit đầy đủ của phiên bản gốc.')
  // `startOver`: the Owner approved another proposal, so the work begins again on the newest main. The old steps stay readable.
  if (last && base !== last.phien_ban_goc && !startOver) throw new Refused('base', `Các bước trước dựa trên ${last.phien_ban_goc}. Làm tiếp phải dùng đúng phiên bản đó.`)
  const token = randomBytes(32).toString('hex')
  const luot = Math.max(before?.luot || 0, last?.luot || 0) + 1
  const lease = { ticket, luot, key: sha256(token), title: title.trim(), folder: folder || `${year}/ticket-${ticket}`, base, may: machine, agent, model }
  await git(home, ['update-ref', 'refs/leases/' + ticket, await blob(home, JSON.stringify(lease)), before?.oid || ''])
  return { ticket, luot, token, base, title: lease.title, buoc_moi_nhat: last?.buoc || 0 }
}

/** Git reads the patch the way it will be applied. It names the files, and a damaged patch is found now, not on the next machine. */
async function filesOf(patch) {
  const dir = mkdtempSync(join(tmpdir(), 'journal-'))
  try {
    const rows = (await git(null, ['apply', '--numstat', '-z', '-'], { input: patch, cwd: dir, env: { GIT_CEILING_DIRECTORIES: tmpdir() } })).toString().split('\0')
    return rows.filter(Boolean).map(row => row.split('\t').slice(2).join('\t'))
  } catch {
    throw new Refused('patch', 'Bản lưu code bị hỏng.')
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

async function put(home, request) {
  const lease = await allowed(home, request)
  const { trang_thai = 'xong', loai_loi = '', cay } = request
  if (!STATES.includes(trang_thai)) throw new Refused('state', 'Kết quả của bước phải là: ' + STATES.join(', ') + '.')
  if (typeof loai_loi !== 'string' || !/^[\p{L}\p{N} _-]{0,60}$/u.test(loai_loi)) throw new Refused('error_type', 'Loại lỗi chỉ gồm chữ và số, tối đa 60 ký tự.')
  if (!SHA.test(cay || '')) throw new Refused('patch', 'Thiếu mã kiểm của code.')
  const { title, parts } = parseNote(request.note, STEP)
  clean('Nhật ký', [title, ...Object.values(parts)].join('\n'))
  const patch = Buffer.from(String(request.patch || ''), 'base64')
  if (patch.length > PATCH_LIMIT) throw new Refused('patch', `Code thay đổi quá lớn (${Math.round(patch.length / 1048576)} MB, tối đa 10 MB). Có tệp tạm hoặc tệp sinh ra chưa được bỏ qua?`)
  clean('Code đang sửa', patch.toString('latin1'), false)
  const tep_da_sua = patch.length ? await filesOf(patch) : []
  const ma_kiem = sha256(JSON.stringify([lease.luot, trang_thai, loai_loi, title, parts, sha256(patch), cay]))
  const { project } = configOf(home)
  return save(home, lease, async parent => {
    const { steps } = await look(home, parent, lease.ticket)
    const last = steps.at(-1)
    // The answer to an earlier try was lost on its way: the step is there already.
    if (last?.ma_kiem === ma_kiem) return { reply: { buoc: last.buoc, lap_lai: true } }
    const buoc = (last?.buoc || 0) + 1, files = {}
    let name = 'không' // the code is the base again
    if (patch.length) {
      if (last?.cay === cay && last.phien_ban_goc === lease.base) name = last.patch
      else files[`${lease.folder}/${name = `buoc-${two(buoc)}.patch`}`] = patch
    }
    const text = format({ du_an: project, ticket: lease.ticket, buoc, luot: lease.luot, may: lease.may, agent: lease.agent, model: lease.model, trang_thai,
      phien_ban_goc: lease.base, patch: name, cay, tep_da_sua, loai_loi, thoi_diem: now(), ma_kiem }, `Bước ${buoc}: ${title}`, parts)
    files[`${lease.folder}/buoc-${two(buoc)}.md`] = text
    files[`${lease.folder}/TOM-TAT.md`] = summary(project, lease, [...steps, { ...readFields(text), ten: title, text }], 'dang-lam')
    return { files, message: `ticket-${lease.ticket}: bước ${buoc}, lượt ${lease.luot}`, reply: { buoc, lap_lai: false } }
  })
}

async function get(home, request) {
  const lease = await allowed(home, request)
  const commit = await line(home, ['rev-parse', MAIN])
  const { steps } = await look(home, commit, lease.ticket)
  if (request.buoc !== undefined) {
    const step = steps.find(s => s.buoc === request.buoc)
    if (!step) throw new Refused('step', 'Không có bước này.')
    return { text: step.text }
  }
  const last = steps.at(-1)
  if (!last) return { buoc: 0, base: lease.base }
  const patch = last.patch === 'không' ? '' : (await show(home, commit, `${lease.folder}/${last.patch}`)).toString('base64')
  return { buoc: last.buoc, base: last.phien_ban_goc, cay: last.cay, patch, text: last.text, tom_tat: (await show(home, commit, `${lease.folder}/TOM-TAT.md`)).toString() }
}

async function close(home, request) {
  const lease = await allowed(home, request)
  const { title, parts } = parseNote(request.note, FINAL)
  const { pr = null, tu_khoa = [] } = request
  if (pr !== null) ticketNumber(pr)
  if (!Array.isArray(tu_khoa) || tu_khoa.length > 12 || tu_khoa.some(word => typeof word !== 'string' || !/^[\p{L}\p{N} ._/-]{1,60}$/u.test(word))) throw new Refused('keywords', 'Từ khóa: tối đa 12 từ, chỉ gồm chữ và số.')
  clean('Kết luận', [title, ...Object.values(parts), ...tu_khoa].join('\n'))
  const { project } = configOf(home)
  return save(home, lease, async parent => {
    const { steps } = await look(home, parent, lease.ticket)
    const last = steps.at(-1)
    if (!last) throw new Refused('step', 'Chưa có bước nào để kết luận.')
    return {
      files: {
        [`${lease.folder}/KET-LUAN.md`]: format({ du_an: project, ticket: lease.ticket, pr, so_buoc: steps.length, so_luot: new Set(steps.map(s => s.luot)).size,
          loai_loi: steps.findLast(s => s.loai_loi)?.loai_loi || '', tep_da_sua: last.tep_da_sua, tu_khoa, ngay_xong: now().slice(0, 10) }, title, parts),
        [`${lease.folder}/TOM-TAT.md`]: summary(project, lease, steps, 'xong'),
      },
      leaseAfter: { ...lease, oid: undefined, closed: true },
      message: `ticket-${lease.ticket}: kết luận`, reply: { so_buoc: steps.length },
    }
  })
}

/** What an Agent may ask for. Handing out a ticket is not among it. */
export async function answer(home, text) {
  try {
    let request
    try { request = JSON.parse(text) } catch { throw new Refused('request', 'Yêu cầu không đọc được.') }
    const op = { put, get, close }[Object.hasOwn({ put, get, close }, request?.op) ? request.op : '']
    if (!op) throw new Refused('request', 'Không có thao tác này.')
    return { ok: true, ...await op(home, request) }
  } catch (error) {
    if (error instanceof Refused) return { ok: false, code: error.code, message: error.message }
    console.error('[step-journal] ' + error.message)
    return { ok: false, code: 'store', message: 'Nơi lưu nhật ký gặp lỗi. Bước này chưa được lưu.' }
  }
}

const waiting = async home => Number(await line(home, ['rev-list', '--count', MAIN, ...(await refOf(home, REMOTE) ? ['--not', REMOTE] : [])]))

/** Bring GitHub up to date. Somebody may have merged a pull request there, so their commits are joined, never overwritten. */
export async function push(home) {
  const report = value => { writeFileSync(join(home, 'push.json'), JSON.stringify({ at: now(), ...value }) + '\n', { mode: 0o600 }); return value }
  try {
    if (!await line(home, ['remote'])) return report({ chua_day: 0, error: 'Chưa khai báo GitHub.' })
    for (let turn = 0; ; turn++) {
      await git(home, ['fetch', '--quiet', '--no-tags', 'origin'])
      const theirs = await refOf(home, REMOTE), ours = await line(home, ['rev-parse', MAIN])
      if (theirs && await git(home, ['merge-base', '--is-ancestor', theirs, ours]).then(() => false, error => { if (error.exit === 1) return true; throw error })) {
        const tree = (await line(home, ['merge-tree', '--write-tree', ours, theirs])).split('\n')[0]
        const joined = await line(home, ['commit-tree', tree, '-p', ours, '-p', theirs, '-m', 'Gộp thay đổi từ GitHub'])
        await git(home, ['update-ref', MAIN, joined, ours]).catch(() => {}) // a step was saved meanwhile: the next turn joins again
        if (turn < 10) continue
      }
      try {
        await git(home, ['push', '--quiet', 'origin', `${MAIN}:${MAIN}`])
        break
      } catch (error) {
        if (turn >= 3) throw error
      }
    }
    return report({ chua_day: await waiting(home), error: null })
  } catch (error) {
    return report({ chua_day: await waiting(home), error: error.message })
  }
}

export async function status(home) {
  const rows = (await line(home, ['for-each-ref', '--format=%(refname:lstrip=2)', 'refs/leases'])).split('\n').filter(Boolean)
  const commit = await line(home, ['rev-parse', MAIN]), tickets = []
  for (const row of rows) {
    const lease = await leaseOf(home, Number(row)), { steps } = await look(home, commit, lease.ticket)
    tickets.push({ ticket: lease.ticket, luot: lease.luot, may: lease.may, agent: lease.agent, buoc: steps.at(-1)?.buoc || 0, cap_nhat: steps.at(-1)?.thoi_diem || null, xong: !!lease.closed })
  }
  const file = join(home, 'push.json')
  return { project: configOf(home).project, chua_day: await waiting(home), lan_day: existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : null, tickets: tickets.sort((a, b) => a.ticket - b.ticket) }
}
