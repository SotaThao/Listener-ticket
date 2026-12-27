// Files that travel between the host and a machine. What comes back from a machine is not trusted: it is only ever written
// as a plain file, inside the folder of the job, at a place that was allowed. Nothing of it is run here.
import { createHash, randomBytes } from 'node:crypto'
import { chmodSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmdirSync, rmSync, writeFileSync } from 'node:fs'
import { basename, dirname, join, resolve } from 'node:path'
import { promisify } from 'node:util'
import { gunzip, gzip } from 'node:zlib'
import { Refused } from '../step-journal/note.mjs'

export const temporary = path => /(?:^|\/)[a-f0-9]{24}\.dang-ghi$/.test(path)
export const LIMIT = 256 << 20
// Leave room for gzip framing and incompressible blocks at the decoded limit.
export const WIRE = LIMIT + (1 << 20)
export function receiver(capacity = 2 * (WIRE + LIMIT)) {
  let used = 0
  return async (stream, limit = WIRE, expanded = LIMIT, length) => {
    const parts = []
    let size = 0, held = 0
    const reserve = bytes => {
      if (used + bytes > capacity) throw new Refused('busy', 'Cổng đang nhận nhiều gói. Thử lại sau.')
      held += bytes
      used += bytes
    }
    const check = bytes => { if (bytes > limit) throw new Refused('pack', 'Gói dữ liệu quá lớn.') }
    try {
      check(Number(length))
      for await (const part of stream) {
        size += part.length
        check(size)
        reserve(part.length)
        parts.push(part)
      }
      if (!size) throw new Refused('pack', 'Gói dữ liệu trống.')
      reserve(expanded)
      const data = Buffer.concat(parts, size)
      parts.length = 0
      return await decode(data, expanded)
    } finally { used -= held }
  }
}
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
  dir = resolve(dir)
  if (!Array.isArray(tep) || !Array.isArray(xoa)) throw new Refused('pack', 'Gói dữ liệu sai dạng.')
  // Buffer.from accepts truncated base64 and ignores invalid characters.
  for (const item of tep) {
    if (!Array.isArray(item) || item.length < 2 || item.length > 3 || typeof item[1] !== 'string') throw new Refused('pack', 'Tệp trong gói sai dạng.')
    const [, data, mode] = item
    if (data.length % 4 || /[^A-Za-z0-9+/]/.test(data.replace(/={1,2}$/, ''))) throw new Refused('pack', 'Nội dung tệp trong gói không hợp lệ.')
    if (mode != null && mode !== 0 && mode !== 1) throw new Refused('pack', 'Quyền chạy không hợp lệ.')
  }
  const incoming = new Map(), folded = path => path.normalize('NFC').toLowerCase()
  const conflict = path => new Refused('pack', `Hai tệp chỉ khác nhau chữ hoa, máy chủ không giữ được cả hai: ${path.slice(0, 80)}`)
  for (const path of [...tep.map(([path]) => path), ...xoa]) {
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
  if (!tep.length && !xoa.length) return
  // Simulate all deletions, including empty parents, before inspecting the new names.
  const folders = new Map(), removed = new Map(), plan = []
  const listing = at => {
    if (!folders.has(at)) {
      const names = new Map()
      for (const name of readdirSync(at)) {
        if (names.has(folded(name))) throw conflict(name)
        names.set(folded(name), name)
      }
      folders.set(at, names)
    }
    return folders.get(at)
  }
  function parent(path, create) {
    let at = dir
    for (const part of path.split('/').slice(0, -1)) {
      const names = listing(at), present = names.get(folded(part))
      if (present && present.normalize('NFC') !== part.normalize('NFC')) {
        if (!create) return null // replay of a rename
        throw conflict(path)
      }
      at = join(at, part)
      if (!present) {
        if (!create) return null
        names.set(folded(part), part)
        folders.set(at, new Map())
        plan.push({ op: 'mkdir', at })
      } else if (!folders.has(at)) {
        const info = lstatSync(at)
        if (!create && info.isFile()) return null
        if (!info.isDirectory()) throw new Refused('pack', `Đường dẫn đi qua một liên kết hoặc tệp: ${path.slice(0, 80)}`)
      }
    }
    return at
  }
  const directory = path => new Refused('pack', `Đã có thư mục ở ${path.slice(0, 80)}`)
  for (const path of xoa) {
    let at = parent(path, false)
    if (!at) continue
    const name = basename(path), key = folded(name), names = listing(at)
    if (names.get(key)?.normalize('NFC') !== name.normalize('NFC')) continue
    const full = join(at, name), info = lstatSync(full)
    if (info.isDirectory()) {
      if (incoming.get(folded(path))) continue
      throw directory(path)
    }
    if (info.isFile()) removed.set(folded(path), runs(info))
    plan.push({ op: 'remove', at: full })
    names.delete(key)
    while (dirname(at) !== dir && at !== dir && !listing(at).size) {
      plan.push({ op: 'rmdir', at })
      listing(dirname(at)).delete(folded(basename(at)))
      at = dirname(at)
    }
  }
  for (const [path, data, mode] of tep) {
    const at = parent(path, true), name = basename(path), full = join(at, name)
    const present = listing(at).get(folded(name))
    if (present && present.normalize('NFC') !== name.normalize('NFC')) throw conflict(path)
    const old = present && lstatSync(full)
    if (old?.isDirectory()) throw directory(path)
    plan.push({ op: 'write', at: full, data, old, executable: mode ?? (old?.isFile() ? runs(old) : removed.get(folded(path))) })
  }
  apply(dir, plan)
}

// Keep replaced files on the same volume until the last rename succeeds.
function apply(dir, plan) {
  if (!plan.length) return
  const staging = join(dir, randomBytes(12).toString('hex') + '.dang-ghi'), undo = []
  mkdirSync(staging)
  let restored = true
  try {
    for (const [i, { op, at, data, old, executable }] of plan.entries()) {
      if (op === 'mkdir') { mkdirSync(at); undo.push(() => rmdirSync(at)); continue }
      if (op === 'rmdir') { rmdirSync(at); undo.push(() => mkdirSync(at)); continue }
      const backup = join(staging, i + '.old')
      if (op === 'remove' || old) {
        renameSync(at, backup)
        undo.push(() => renameSync(backup, at))
      }
      if (op !== 'write') continue
      const tmp = join(staging, i + '.new')
      writeFileSync(tmp, Buffer.from(data, 'base64'), { flag: 'wx' })
      if (executable) chmodSync(tmp, 0o755)
      renameSync(tmp, at)
      undo.push(() => rmSync(at, { force: true }))
    }
  } catch (error) {
    for (const restore of undo.reverse()) {
      try { restore() } catch { restored = false }
    }
    if (!restored) throw new Error('Chưa khôi phục được gói, giữ bản sao tại ' + staging, { cause: error })
    throw error
  } finally {
    if (restored) rmSync(staging, { recursive: true, force: true, maxRetries: 3 })
  }
}
