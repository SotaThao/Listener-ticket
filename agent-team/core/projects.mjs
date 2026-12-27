// The projects the bots may work on. The bots are roles and know no project; every ticket names one, and this is where it
// is looked up. A project is two files with its code as the name: <ma>.json says where it is and what may be done there,
// <ma>.md tells the Agents about it. A project that must not be public has its files in <home>/projects; those come first.
import { createHash, randomBytes } from 'node:crypto'
import { chmodSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { Refused } from '../step-journal/note.mjs'

export function isCode(value) { return typeof value === 'string' && /^[a-z][a-z0-9-]{0,40}$/.test(value) }
const SHIPPED = join(dirname(fileURLToPath(import.meta.url)), '..', 'projects')
const ENDED_STATES = new Set(['hoan-thanh', 'da-dung'])
const isPosix = () => process.platform !== 'win32'
const said = value => typeof value === 'string' && value.trim() !== ''
const command = value => Array.isArray(value) && value.length > 0 && value.every(said)
const inside = value => said(value) && !/^[/\\]|\\|:/.test(value) && !value.split('/').includes('..')
const site = value => said(value) && /^https:\/\/[^\s"'`]+$/.test(value)

function assertSafeProjectPath(base, target) {
  const root = resolve(base), full = resolve(target), rel = relative(root, full)
  if (rel.startsWith('..') || isAbsolute(rel)) throw new Refused('project', 'Đường dẫn thư mục dự án không hợp lệ.')
  if (!rel) return full
  let cur = root
  for (const part of rel.split(sep)) {
    if (!part || part === '.' || part === '..') throw new Refused('project', 'Đường dẫn thư mục dự án không hợp lệ.')
    cur = join(cur, part)
    if (lstatSync(cur, { throwIfNoEntry: false })?.isSymbolicLink()) throw new Refused('project', 'Không được dùng liên kết trong thư mục dự án.')
  }
  return full
}

function writeAtomic(base, file, text) {
  assertSafeProjectPath(base, file)
  const dir = dirname(file)
  mkdirSync(dir, { recursive: true, mode: 0o700 })
  if (isPosix()) chmodSync(dir, 0o700)
  const tmp = `${file}.${process.pid}.${randomBytes(4).toString('hex')}.tmp`
  writeFileSync(tmp, text, { mode: 0o600 })
  if (isPosix()) chmodSync(tmp, 0o600)
  for (let i = 0; ; i++) {
    try { renameSync(tmp, file); return } catch (error) {
      if (i >= 5 || !['EPERM', 'EBUSY', 'EACCES'].includes(error.code)) {
        rmSync(tmp, { force: true })
        throw error
      }
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 20)
    }
  }
}

/** Parse one command line into an argv array with single/double quote support, without invoking any shell. */
export function parseCommandLine(line) {
  if (typeof line !== 'string') throw new Refused('project', 'Lệnh không hợp lệ.')
  const args = []
  let current = '', quote = null, hasToken = false
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]
    if (quote) {
      if (ch === '\\' && quote === '"' && i + 1 < line.length && ['"', '\\'].includes(line[i + 1])) {
        current += line[++i]
        hasToken = true
      } else if (ch === quote) {
        quote = null
      } else {
        current += ch
        hasToken = true
      }
    } else if (ch === '"' || ch === "'") {
      quote = ch
      hasToken = true
    } else if (/\s/.test(ch)) {
      if (hasToken) {
        args.push(current)
        current = ''
        hasToken = false
      }
    } else {
      current += ch
      hasToken = true
    }
  }
  if (quote) throw new Refused('project', `Lệnh có dấu nháy chưa đóng: ${line}`)
  if (hasToken) args.push(current)
  return args
}

/** Validate raw project JSON + markdown using the exact rules of readProject. */
export function validateProjectData(ma, given, moTa) {
  if (!isCode(ma)) throw new Refused('project', `Mã dự án "${ma}" không hợp lệ (chỉ gồm chữ thường, số và dấu gạch ngang, bắt đầu bằng chữ cái).`)
  const need = (right, what) => { if (!right) throw new Refused('project', `Hồ sơ dự án "${ma}" thiếu hoặc sai: ${what}.`) }
  need(given && typeof given === 'object' && !Array.isArray(given), 'tệp .json không đọc được')
  const { ten, repo, ma_repo, trang_that, tep, cai_dat = null, chuan_bi = [], kiem_tra, phat_hanh } = given
  need(said(ten), 'ten')
  need(/^[\w-]+\/[\w.-]+$/.test(repo || ''), 'repo')
  need(Number.isInteger(ma_repo), 'ma_repo')
  need(site(trang_that), 'trang_that')
  const patterns = {}
  for (const name of ['duoc_sua', 'khong_tu_sua', 'kiem_thu_moi', 'bo_qua', 'tu_sinh']) {
    const source = tep?.[name] ?? '(?!)' // left out: matches nothing
    try { patterns[name] = new RegExp(`^(?:${source})$`) } catch { /* said below */ }
    need(said(source) && patterns[name], 'tep.' + name)
  }
  need(said(tep?.duoc_sua), 'tep.duoc_sua')
  need(cai_dat === null || inside(cai_dat.khoa) && command(cai_dat.can) && cai_dat.can.every(inside) && command(cai_dat.lenh) && inside(cai_dat.ra), 'cai_dat')
  need(Array.isArray(chuan_bi) && chuan_bi.every(command), 'chuan_bi')
  need(Array.isArray(kiem_tra) && kiem_tra.length > 0 && kiem_tra.every(check => said(check?.ten) && command(check.lenh)), 'kiem_tra')
  need(Number.isInteger(phat_hanh?.workflow_id) && ['workflow', 'job', 'buoc_dua_len', 'buoc_kiem'].every(name => said(phat_hanh[name])) && site(phat_hanh.phien_ban), 'phat_hanh')
  need(phat_hanh.repo === undefined || phat_hanh.repo === repo, 'phat_hanh.repo khác repo của dự án')
  need(said(moTa), `tệp ${ma}.md`)
  return {
    ma, ten, repo, ma_repo, trang_that, tep: patterns, cai_dat, chuan_bi, kiem_tra,
    mo_ta: moTa.trim(),
    remote: `https://github.com/${repo}.git`,
    github: { ...phat_hanh, repo, kiem_thu_moi: tep.kiem_thu_moi ?? '(?!)' },
  }
}

export function projectLocations(home, ma) {
  if (!isCode(ma)) return { inHome: false, shipped: false, folder: null }
  const homeDir = join(home, 'projects')
  const inHome = existsSync(join(homeDir, ma + '.json'))
  const shipped = existsSync(join(SHIPPED, ma + '.json'))
  return { inHome, shipped, folder: inHome ? homeDir : shipped ? SHIPPED : null }
}

/** Hash of the active project profile (.json + .md + journal URL) for optimistic concurrency checks (`da_xem`). */
export function projectHash(home, ma, nhatKy = '') {
  const { folder } = projectLocations(home, ma)
  if (!folder) return null
  const jsonRaw = existsSync(join(folder, ma + '.json')) ? readFileSync(join(folder, ma + '.json'), 'utf8') : ''
  const mdRaw = existsSync(join(folder, ma + '.md')) ? readFileSync(join(folder, ma + '.md'), 'utf8') : ''
  return createHash('sha256').update(JSON.stringify([jsonRaw, mdRaw, nhatKy || ''])).digest('hex')
}

/** Read again for every ticket, so a project can be added or changed while the bots run. */
export function readProject(home, ma) {
  const folder = isCode(ma) && [join(home, 'projects'), SHIPPED].find(place => existsSync(join(place, ma + '.json')))
  if (!folder) throw new Refused('project', `Không có hồ sơ của dự án "${ma}".`)
  let given
  try { given = JSON.parse(readFileSync(join(folder, ma + '.json'), 'utf8')) } catch { /* said below */ }
  const about = join(folder, ma + '.md')
  const moTa = existsSync(about) ? readFileSync(about, 'utf8') : ''
  return validateProjectData(ma, given, moTa)
}

/** All of them for the Admin page. One with a mistake is shown with it and hides no other. */
export function listProjects(home) {
  const names = [join(home, 'projects'), SHIPPED].flatMap(place => existsSync(place) ? readdirSync(place) : []).filter(name => name.endsWith('.json')).map(name => name.slice(0, -5))
  return [...new Set(names)].sort().map(ma => {
    try { const { ten, repo } = readProject(home, ma); return { ma, ten, repo } } catch (error) {
      if (!(error instanceof Refused)) throw error
      return { ma, ten: ma, loi: error.message }
    }
  })
}

/** Read one project with raw JSON, markdown, journal URL, origin, and hash for the Admin edit form. */
export function readProjectDetailed(home, ma, nhatKyMap = {}) {
  if (!isCode(ma)) throw new Refused('project', `Không có hồ sơ của dự án "${ma}".`)
  const { inHome, shipped, folder } = projectLocations(home, ma)
  if (!folder) throw new Refused('project', `Không có hồ sơ của dự án "${ma}".`)
  const nhat_ky = typeof nhatKyMap?.[ma] === 'string' ? nhatKyMap[ma] : ''
  const da_xem = projectHash(home, ma, nhat_ky)
  let ho_so = null
  let mo_ta = ''
  try { ho_so = JSON.parse(readFileSync(join(folder, ma + '.json'), 'utf8')) } catch { ho_so = null }
  try { mo_ta = readFileSync(join(folder, ma + '.md'), 'utf8').trim() } catch { mo_ta = '' }
  try {
    const { ten, repo } = readProject(home, ma)
    return { ma, ten, repo, trong_home: inHome, kem_ma_nguon: shipped, da_xem, nhat_ky, ho_so, mo_ta }
  } catch (error) {
    if (!(error instanceof Refused)) throw error
    return { ma, ten: ma, loi: error.message, trong_home: inHome, kem_ma_nguon: shipped, da_xem, nhat_ky, ho_so, mo_ta }
  }
}

/** Compact project summaries for the Admin overview (no full raw JSON/markdown on every 5s poll). */
export function listProjectsDetailed(home, nhatKyMap = {}) {
  const names = [join(home, 'projects'), SHIPPED].flatMap(place => existsSync(place) ? readdirSync(place) : []).filter(name => name.endsWith('.json')).map(name => name.slice(0, -5))
  return [...new Set(names)].sort().map(ma => {
    const { inHome, shipped } = projectLocations(home, ma)
    const nhat_ky = typeof nhatKyMap?.[ma] === 'string' ? nhatKyMap[ma] : ''
    const da_xem = projectHash(home, ma, nhat_ky)
    try {
      const { ten, repo } = readProject(home, ma)
      return { ma, ten, repo, trong_home: inHome, kem_ma_nguon: shipped, da_xem, nhat_ky }
    } catch (error) {
      if (!(error instanceof Refused)) throw error
      return { ma, ten: ma, loi: error.message, trong_home: inHome, kem_ma_nguon: shipped, da_xem, nhat_ky }
    }
  })
}

/** Validate and save a project into <home>/projects/ without breaking the existing copy on partial write. */
export function saveProject(home, { ma, ho_so, mo_ta, nhat_ky, da_xem }, { team, readOwnerSettings, updateOwnerSettings } = {}) {
  if (!isCode(ma)) throw new Refused('project', `Mã dự án "${ma}" không hợp lệ (chỉ gồm chữ thường, số và dấu gạch ngang, bắt đầu bằng chữ cái).`)
  // Ensure cai-dat.json is healthy before mutating anything.
  const ownerBefore = readOwnerSettings ? readOwnerSettings(home).data : {}
  const prevJournal = ownerBefore.nhat_ky?.[ma] || ''
  const currentHash = projectHash(home, ma, prevJournal)
  const expected = da_xem === undefined || da_xem === '' ? null : da_xem
  if (currentHash !== expected) {
    throw new Refused('behind', currentHash
      ? 'Hồ sơ dự án vừa thay đổi ở nơi khác. Tải lại trang và xem lại trước khi lưu.'
      : 'Dự án đã bị xóa hoặc thay đổi. Tải lại trang rồi thử lại.')
  }

  // Validate completely with readProject's exact rules BEFORE touching disk.
  const validated = validateProjectData(ma, ho_so, mo_ta)

  // Refuse changing repo while open tickets exist for this project.
  const { folder: existingFolder } = projectLocations(home, ma)
  if (existingFolder && team) {
    let oldRepo = null
    try { oldRepo = JSON.parse(readFileSync(join(existingFolder, ma + '.json'), 'utf8'))?.repo } catch { /* ignore */ }
    if (oldRepo && oldRepo !== validated.repo) {
      const hasOpen = team.list().some(t => t.du_an === ma && !ENDED_STATES.has(t.trang_thai))
      if (hasOpen) throw new Refused('busy', 'Dự án còn ticket đang mở nên không đổi kho mã được.')
    }
  }

  // Validate nhat_ky string before touching disk.
  const hasJournalArg = nhat_ky !== undefined
  const cleanJournal = hasJournalArg ? String(nhat_ky ?? '').trim() : prevJournal
  if (hasJournalArg && cleanJournal && /[\r\n]/.test(cleanJournal)) {
    throw new Refused('data', 'Địa chỉ repo nhật ký không hợp lệ.')
  }

  const projectsDir = join(home, 'projects')
  assertSafeProjectPath(home, projectsDir)
  mkdirSync(projectsDir, { recursive: true, mode: 0o700 })
  const jsonPath = join(projectsDir, ma + '.json')
  const mdPath = join(projectsDir, ma + '.md')
  assertSafeProjectPath(home, jsonPath)
  assertSafeProjectPath(home, mdPath)

  // Remember previous .md in home so a failed .json write rolls back cleanly and keeps the old profile usable.
  const hadHomeMd = existsSync(mdPath)
  const oldHomeMd = hadHomeMd ? readFileSync(mdPath, 'utf8') : null
  const cleanProfile = {
    ten: ho_so.ten.trim(),
    repo: ho_so.repo.trim(),
    ma_repo: ho_so.ma_repo,
    trang_that: ho_so.trang_that.trim(),
    tep: Object.fromEntries(
      ['duoc_sua', 'khong_tu_sua', 'kiem_thu_moi', 'bo_qua', 'tu_sinh']
        .filter(k => said(ho_so.tep?.[k]))
        .map(k => [k, ho_so.tep[k]]),
    ),
    cai_dat: ho_so.cai_dat ?? null,
    chuan_bi: ho_so.chuan_bi ?? [],
    kiem_tra: ho_so.kiem_tra.map(item => ({
      ten: item.ten.trim(),
      lenh: item.lenh,
      ...(item.chay_lai ? { chay_lai: true } : {}),
    })),
    phat_hanh: {
      workflow_id: ho_so.phat_hanh.workflow_id,
      workflow: ho_so.phat_hanh.workflow.trim(),
      job: ho_so.phat_hanh.job.trim(),
      buoc_dua_len: ho_so.phat_hanh.buoc_dua_len.trim(),
      buoc_kiem: ho_so.phat_hanh.buoc_kiem.trim(),
      phien_ban: ho_so.phat_hanh.phien_ban.trim(),
      ...(ho_so.phat_hanh.repo !== undefined ? { repo: ho_so.phat_hanh.repo.trim() } : {}),
    },
  }

  writeAtomic(home, mdPath, validated.mo_ta + '\n')
  try {
    writeAtomic(home, jsonPath, JSON.stringify(cleanProfile, null, 2) + '\n')
  } catch (error) {
    try {
      if (hadHomeMd) writeAtomic(home, mdPath, oldHomeMd)
      else rmSync(mdPath, { force: true })
    } catch { /* best-effort rollback */ }
    throw error
  }

  if (hasJournalArg && cleanJournal !== prevJournal && updateOwnerSettings) {
    updateOwnerSettings(home, data => {
      const nextJournals = { ...(data.nhat_ky || {}) }
      if (cleanJournal) nextJournals[ma] = cleanJournal
      else delete nextJournals[ma]
      return { ...data, nhat_ky: nextJournals }
    })
  }

  return { ma, da_xem: projectHash(home, ma, cleanJournal) }
}

/** Remove a project from <home>/projects/ only. Refuses shipped-only projects, open tickets, or enabled channels. */
export function removeProject(home, ma, { team, readOwnerSettings, updateOwnerSettings } = {}) {
  if (!isCode(ma)) throw new Refused('project', `Mã dự án "${ma}" không hợp lệ.`)
  const { inHome, shipped } = projectLocations(home, ma)
  if (!inHome && shipped) {
    throw new Refused('project', 'Dự án này đi kèm mã nguồn nên không bỏ được từ Admin.')
  }
  if (!inHome && !shipped) {
    throw new Refused('project', `Không tìm thấy dự án "${ma}".`)
  }
  if (team) {
    if (team.list().some(t => t.du_an === ma && !ENDED_STATES.has(t.trang_thai))) {
      throw new Refused('busy', 'Dự án còn ticket đang mở nên chưa bỏ được.')
    }
    if (team.channels().some(c => c.du_an === ma && c.bat)) {
      throw new Refused('busy', 'Dự án còn kênh đang bật. Tắt kênh trước khi bỏ dự án.')
    }
  }
  const projectsDir = join(home, 'projects')
  const jsonPath = join(projectsDir, ma + '.json')
  const mdPath = join(projectsDir, ma + '.md')
  assertSafeProjectPath(home, jsonPath)
  assertSafeProjectPath(home, mdPath)
  rmSync(jsonPath, { force: true })
  rmSync(mdPath, { force: true })
  if (readOwnerSettings && updateOwnerSettings) {
    try {
      const owner = readOwnerSettings(home).data
      if (owner.nhat_ky && Object.hasOwn(owner.nhat_ky, ma)) {
        updateOwnerSettings(home, data => {
          const nextJournals = { ...(data.nhat_ky || {}) }
          delete nextJournals[ma]
          return { ...data, nhat_ky: nextJournals }
        })
      }
    } catch { /* corrupt cai-dat.json is not overwritten */ }
  }
  return { ma, da_bo: true, con_ban_kem_ma_nguon: shipped }
}
