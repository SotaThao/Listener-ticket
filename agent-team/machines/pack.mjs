// Files that travel between the host and a machine. What comes back from a machine is not trusted: it is only ever written
// as a plain file, inside the folder of the job, at a place that was allowed. Nothing of it is run here.
import { createHash, randomBytes } from 'node:crypto'
import { chmodSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmdirSync, rmSync, writeFileSync } from 'node:fs'
import { basename, dirname, join } from 'node:path'
import { promisify } from 'node:util'
import { gunzip, gzip } from 'node:zlib'
import { Refused } from '../step-journal/note.mjs'

export const LIMIT = 256 << 20
export const versionOf = tep => createHash('sha256').update(JSON.stringify(tep)).digest('hex').slice(0, 16)
export const encode = value => promisify(gzip)(JSON.stringify(value), { level: 3 })
export async function decode(buffer, limit = LIMIT) {
  try { return JSON.parse(await promisify(gunzip)(buffer, { maxOutputLength: limit })) } catch { throw new Refused('pack', 'Gói dữ liệu hỏng hoặc quá lớn.') }
}
/** Windows has no mark for a file that can run: null says that it is not known, and the other side keeps what it has. */
const runs = info => process.platform === 'win32' ? null : info.mode & 0o111 ? 1 : 0
const sha = (data, info) => createHash('sha256').update(data).digest('hex') + (runs(info) ? '+x' : '')

/** A path that means the same place on every system. `.git` in any spelling is refused: files in there can run things. */
export function safePath(path) {
  return typeof path === 'string' && path.length <= 400 && path.split('/').every(part =>
    part !== '' && !/^\.+$/.test(part) && !/[\\:*?"<>|\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/.test(part) && !/[. ]$/.test(part)
    && !/^(?:\.git|git~\d+)$/i.test(part) && !/^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(part))
}

/** Every plain file under `dir` that `wanted` takes: Map path → { size, time, sha }. `known`: an earlier look, so only what looks changed is read.
 *  Without it everything is read, which also finds a change that kept the size and the time.
 *  The same is true for a path selected by fresh, such as a corrected note the Agent waits for.
 *  `last`: there is no later look, so a file that cannot be read now is an error and not taken for a deleted one. */
export function look(dir, wanted, known = new Map(), { last = false, fresh } = {}) {
  const found = new Map()
  const walk = (folder, prefix) => {
    let entries
    try { entries = readdirSync(folder, { withFileTypes: true }) } catch (error) {
      // A locked folder is not a list of deletions. Retry the whole snapshot, including its notes.
      if (prefix && error.code === 'ENOENT' && !last) return
      throw error
    }
    for (const entry of entries) {
      const path = prefix + entry.name
      if (!safePath(path) || !wanted(path, entry.isDirectory())) continue
      if (entry.isDirectory()) { walk(join(folder, entry.name), path + '/'); continue }
      if (!entry.isFile()) continue // a link is never followed
      const info = lstatSync(join(folder, entry.name), { throwIfNoEntry: false }), old = known.get(path)
      if (!info?.isFile()) continue
      const same = old && old.size === info.size && old.time === info.mtimeMs
      const cached = !last && same && !fresh?.(path) && old.sha.endsWith('+x') === Boolean(runs(info))
      found.set(path, { size: info.size, time: info.mtimeMs, sha: cached ? old.sha : sha(readFileSync(join(folder, entry.name)), info) })
    }
  }
  walk(dir, '')
  return found
}
export function file(dir, path, expected) {
  const full = join(dir, path), info = lstatSync(full)
  if (!info.isFile()) throw new Refused('pack', 'Không phải tệp thường: ' + path.slice(0, 80))
  const bytes = readFileSync(full)
  if (expected && expected !== sha(bytes, info)) throw new Error('Tệp vừa đổi khi đang gửi: ' + path.slice(0, 80))
  return [path, bytes.toString('base64'), runs(info)]
}
/** What is different from `before`: { tep: [[path, base64, runs]], xoa: [path] }. */
export function changes(dir, before, after) {
  const tep = []
  for (const [path, { sha }] of after) if (before.get(path)?.sha !== sha) tep.push(file(dir, path, sha))
  return { tep, xoa: [...before.keys()].filter(path => !after.has(path)) }
}

/** Write files into `dir`. Refuses all of them when one is not allowed. A link that is in the way is replaced, never followed. */
export function put(dir, { tep = [], xoa = [] }, allowed = () => true) {
  if (!Array.isArray(tep) || !Array.isArray(xoa)) throw new Refused('pack', 'Gói dữ liệu sai dạng.')
  const incoming = new Map(), folded = path => path.normalize('NFC').toLowerCase()
  const conflict = path => new Refused('pack', `Hai tệp chỉ khác nhau chữ hoa, máy chủ không giữ được cả hai: ${path.slice(0, 80)}`)
  for (const path of [...tep.map(item => Array.isArray(item) && typeof item[1] === 'string' ? item[0] : null), ...xoa]) {
    if (!safePath(path) || !allowed(path)) throw new Refused('pack', `Đường dẫn không được nhận: ${String(path).slice(0, 80)}`)
  }
  for (const [path] of tep) for (let part = path; part !== '.'; part = dirname(part)) {
    const key = folded(part)
    if (incoming.has(key)) {
      if (part === path || incoming.get(key) !== part) throw conflict(path)
      break
    }
    incoming.set(key, part === path ? null : part)
  }
  const folder = (path, create = true) => {
    let at = dir
    for (const part of dirname(path).split('/')) {
      if (part === '.') continue
      at = join(at, part)
      const info = lstatSync(at, { throwIfNoEntry: false })
      if (!create && info?.isFile()) return null // replay after replacing a folder with a file
      if (info && !info.isDirectory()) throw new Refused('pack', `Đường dẫn đi qua một liên kết hoặc tệp: ${path.slice(0, 80)}`)
      if (!info && !create) return null
      if (!info) mkdirSync(at)
    }
    return at
  }
  // First what is gone: on Windows and macOS `demo.ts` and `Demo.ts` are one file, and a new name must not be deleted as the old one.
  const removed = new Map()
  for (const path of xoa) {
    if (!folder(path, false)) continue
    const info = lstatSync(join(dir, path), { throwIfNoEntry: false })
    if (!info) continue
    if (info.isDirectory()) {
      if (incoming.get(folded(path))) continue // replay of a file replaced by a folder
      throw new Refused('pack', `Đã có thư mục ở ${path.slice(0, 80)}`)
    }
    if (info.isFile()) removed.set(folded(path), runs(info))
    rmSync(join(dir, path), { force: true })
    // An empty folder would keep its old name in the same way.
    for (let at = dirname(path); at.includes('/'); at = dirname(at)) try { rmdirSync(join(dir, at)) } catch { break }
  }
  const listed = new Map(), names = at => listed.get(at) ?? listed.set(at, new Map(readdirSync(at).map(name => [folded(name), name]))).get(at)
  for (const [path, data, canRun] of tep) {
    const at = folder(path), name = basename(path)
    const full = join(dir, path), tmp = join(at, randomBytes(12).toString('hex') + '.dang-ghi')
    const old = lstatSync(full, { throwIfNoEntry: false })
    if (old?.isDirectory()) throw new Refused('pack', `Đã có thư mục ở ${path.slice(0, 80)}`)
    const present = names(at).get(folded(name))
    if (present && present.normalize('NFC') !== name.normalize('NFC')) throw conflict(path)
    writeFileSync(tmp, Buffer.from(data, 'base64'), { flag: 'wx' })
    try {
      if (canRun ?? (old?.isFile() ? runs(old) : removed.get(folded(path)))) chmodSync(tmp, 0o755)
      renameSync(tmp, full)
    } catch (error) { rmSync(tmp, { force: true }); throw error }
    names(at).set(folded(name), name)
  }
}
