// Files that travel between the host and a machine. What comes back from a machine is not trusted: it is only ever written
// as a plain file, inside the folder of the job, at a place that was allowed. Nothing of it is run here.
import { createHash } from 'node:crypto'
import { chmodSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { promisify } from 'node:util'
import { gunzip, gzip } from 'node:zlib'
import { Refused } from '../step-journal/note.mjs'

export const LIMIT = 256 << 20
export const encode = value => promisify(gzip)(JSON.stringify(value), { level: 3 })
export async function decode(buffer, limit = LIMIT) {
  try { return JSON.parse(await promisify(gunzip)(buffer, { maxOutputLength: limit })) } catch { throw new Refused('pack', 'Gói dữ liệu hỏng hoặc quá lớn.') }
}
const sha = data => createHash('sha256').update(data).digest('hex')

/** A path that means the same place on every system. `.git` in any spelling is refused: files in there can run things. */
export function safePath(path) {
  return typeof path === 'string' && path.length <= 400 && path.split('/').every(part =>
    part !== '' && !/^\.+$/.test(part) && !/[\\:*?"<>|\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/.test(part) && !/[. ]$/.test(part)
    && !/^(?:\.git|git~\d+)$/i.test(part) && !/^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(part))
}

/** Every plain file under `dir` that `wanted` takes: Map path → { size, time, sha }. `known`: an earlier look, so only what changed is read. */
export function look(dir, wanted, known = new Map()) {
  const found = new Map()
  const walk = (folder, prefix) => {
    let entries
    try { entries = readdirSync(folder, { withFileTypes: true }) } catch { return } // it may be deleted while an Agent works
    for (const entry of entries) {
      const path = prefix + entry.name
      if (!safePath(path) || !wanted(path, entry.isDirectory())) continue
      if (entry.isDirectory()) { walk(join(folder, entry.name), path + '/'); continue }
      if (!entry.isFile()) continue // a link is never followed
      const info = lstatSync(join(folder, entry.name), { throwIfNoEntry: false }), old = known.get(path)
      if (!info?.isFile()) continue
      const same = old && old.size === info.size && old.time === info.mtimeMs
      try { found.set(path, { size: info.size, time: info.mtimeMs, sha: same ? old.sha : sha(readFileSync(join(folder, entry.name))) }) } catch { /* gone again */ }
    }
  }
  walk(dir, '')
  return found
}
export const file = (dir, path) => { const full = join(dir, path); return [path, readFileSync(full).toString('base64'), lstatSync(full).mode & 0o111 ? 1 : 0] }
/** What is different from `before`: { tep: [[path, base64, runs]], xoa: [path] }. */
export function changes(dir, before, after) {
  const tep = []
  for (const [path, { sha }] of after) if (before.get(path)?.sha !== sha) try { tep.push(file(dir, path)) } catch { after.delete(path) }
  return { tep, xoa: [...before.keys()].filter(path => !after.has(path)) }
}

/** Write files into `dir`. Refuses all of them when one is not allowed. A link that is in the way is replaced, never followed. */
export function put(dir, { tep = [], xoa = [] }, allowed = () => true) {
  if (!Array.isArray(tep) || !Array.isArray(xoa)) throw new Refused('pack', 'Gói dữ liệu sai dạng.')
  const wrong = [...tep.map(item => Array.isArray(item) && typeof item[1] === 'string' ? item[0] : null), ...xoa].find(path => !safePath(path) || !allowed(path))
  if (wrong !== undefined) throw new Refused('pack', `Đường dẫn không được nhận: ${String(wrong).slice(0, 80)}`)
  const folder = path => {
    let at = dir
    for (const part of dirname(path).split('/')) {
      if (part === '.') continue
      at = join(at, part)
      const info = lstatSync(at, { throwIfNoEntry: false })
      if (info && !info.isDirectory()) throw new Refused('pack', `Đường dẫn đi qua một liên kết hoặc tệp: ${path.slice(0, 80)}`)
      if (!info) mkdirSync(at)
    }
    return at
  }
  for (const [path, data, runs] of tep) {
    folder(path)
    const full = join(dir, path), tmp = full + '.dang-ghi'
    if (lstatSync(full, { throwIfNoEntry: false })?.isDirectory()) throw new Refused('pack', `Đã có thư mục ở ${path.slice(0, 80)}`)
    rmSync(tmp, { force: true })
    writeFileSync(tmp, Buffer.from(data, 'base64'), { flag: 'wx' })
    if (runs) chmodSync(tmp, 0o755)
    renameSync(tmp, full)
  }
  for (const path of xoa) { folder(path); rmSync(join(dir, path), { force: true }) }
}
