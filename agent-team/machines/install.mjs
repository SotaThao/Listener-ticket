// Runs on the new machine:  node cai-may.mjs <address of the gate> <code>
// It only fetches the program and starts it. Everything after that is worker.mjs.
import { spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { gunzipSync } from 'node:zlib'

const [url, code] = process.argv.slice(2), stop = text => { console.error(text); process.exit(1) }
if (!/^https?:\/\/[\w.:-]+$/.test(url || '') || !/^[\w-]{43}$/.test(code || '')) stop('Chép lại đủ lệnh cài trong Admin.')
const [major, minor] = process.versions.node.split('.').map(Number)
if (major < 22 || major === 22 && minor < 13) stop(`Cần Node 22.13 trở lên, máy đang có ${process.versions.node}.`)
const home = process.env.AGENT_TEAM_MAY_HOME || join(homedir(), '.agent-team'), app = join(home, 'app')
const worker = root => join(root, 'agent-team/machines/worker.mjs')
const register = root => process.exit(spawnSync(process.execPath, [worker(root), 'cai', url, code], { stdio: 'inherit', windowsHide: true }).status ?? 1)
const used = join(home, 'ban.txt'), versions = join(home, 'ban')
const active = existsSync(used) ? readFileSync(used, 'utf8').trim() : ''
const probe = root => {
  if (!existsSync(worker(root))) return ''
  const result = spawnSync(process.execPath, [worker(root), 'ban', 'cai'], { encoding: 'utf8', timeout: 30000, windowsHide: true })
  return result.status === 0 ? result.stdout.trim() : ''
}
// Older supervisors can launch a newer worker, but their registration would overwrite the live key.
const current = /^[0-9a-f]{16}$/.test(active) ? join(versions, active) : app
const version = probe(current)
if (/^[0-9a-f]{16} pending$/.test(version)) register(current)
const legacy = /^[0-9a-f]{16}$/.test(version)
let found
try {
  const response = await fetch(url + '/chuong-trinh', { signal: AbortSignal.timeout(60000) })
  if (!response.ok) throw new Error('HTTP ' + response.status)
  const parts = []
  let size = 0
  for await (const part of response.body) {
    if ((size += part.length) > (257 << 20)) stop('Gói cài đặt quá lớn.')
    parts.push(part)
  }
  found = JSON.parse(gunzipSync(Buffer.concat(parts), { maxOutputLength: 256 << 20 }))
} catch (error) { stop(`Không tới được cổng máy ${url}: ${error.cause?.code || error.message}. Kiểm tra Tailscale đang bật rồi chạy lại lệnh.`) }
if (!Array.isArray(found.tep) || createHash('sha256').update(JSON.stringify(found.tep)).digest('hex').slice(0, 16) !== found.ban
  || !found.tep.every(item => Array.isArray(item) && /^(?:[\w-]+\/)+[\w-]+\.mjs$/.test(item[0]) && typeof item[1] === 'string')) stop('Chương trình tải về không đúng.')
if (legacy) mkdirSync(versions, { recursive: true })
const target = legacy ? mkdtempSync(join(versions, 'cai-')) : app
for (const [path, data] of found.tep) {
  mkdirSync(dirname(join(target, path)), { recursive: true })
  writeFileSync(join(target, path), Buffer.from(data, 'base64'))
}
writeFileSync(join(target, 'ban.txt'), found.ban)
if (legacy) {
  const next = join(versions, found.ban)
  writeFileSync(join(target, 'truoc.txt'), version)
  // An update that was cut off may have left a folder that does not start. The one just downloaded has been checked.
  const good = () => probe(next) === found.ban + ' pending'
  if (good()) rmSync(target, { recursive: true, force: true })
  else {
    rmSync(next, { recursive: true, force: true })
    renameSync(target, next)
  }
  if (!good()) stop('Chưa thể dùng bản mới để ghi tên. Cấu hình cũ được giữ nguyên.')
  writeFileSync(used + '.cai', found.ban)
  renameSync(used + '.cai', used)
  register(next)
}
register(app)
