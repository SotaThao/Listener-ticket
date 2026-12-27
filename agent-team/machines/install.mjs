// Runs on the new machine:  node cai-may.mjs <address of the gate> <code>
// It only fetches the program and starts it. Everything after that is worker.mjs.
import { spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { gunzipSync } from 'node:zlib'

const [url, code] = process.argv.slice(2), stop = text => { console.error(text); process.exit(1) }
if (!/^https?:\/\/[\w.:-]+$/.test(url || '') || !/^[\w-]{43}$/.test(code || '')) stop('Chép lại đủ lệnh cài trong Admin.')
const [major, minor] = process.versions.node.split('.').map(Number)
if (major < 22 || major === 22 && minor < 13) stop(`Cần Node 22.13 trở lên, máy đang có ${process.versions.node}.`)
const home = process.env.AGENT_TEAM_MAY_HOME || join(homedir(), '.agent-team'), app = join(home, 'app')
const worker = join(app, 'agent-team/machines/worker.mjs')
const register = () => process.exit(spawnSync(process.execPath, [worker, 'cai', url, code], { stdio: 'inherit', windowsHide: true }).status ?? 1)
// A live installation has a stable supervisor. Let it fetch any newer program after registration.
if (existsSync(worker)) {
  const probe = spawnSync(process.execPath, [worker, 'ban'], { encoding: 'utf8', timeout: 30000, windowsHide: true })
  if (probe.status === 0 && /^[0-9a-f]{16}$/.test(probe.stdout.trim())) register()
}
let found
try {
  const response = await fetch(url + '/chuong-trinh', { signal: AbortSignal.timeout(60000) })
  if (!response.ok) throw new Error('HTTP ' + response.status)
  found = JSON.parse(gunzipSync(Buffer.from(await response.arrayBuffer())))
} catch (error) { stop(`Không tới được cổng máy ${url}: ${error.cause?.code || error.message}. Kiểm tra Tailscale đang bật rồi chạy lại lệnh.`) }
if (!Array.isArray(found.tep) || createHash('sha256').update(JSON.stringify(found.tep)).digest('hex').slice(0, 16) !== found.ban
  || !found.tep.every(item => Array.isArray(item) && /^(?:[\w-]+\/)+[\w-]+\.mjs$/.test(item[0]) && typeof item[1] === 'string')) stop('Chương trình tải về không đúng.')
for (const [path, data] of found.tep) {
  mkdirSync(dirname(join(app, path)), { recursive: true })
  writeFileSync(join(app, path), Buffer.from(data, 'base64'))
}
writeFileSync(join(app, 'ban.txt'), found.ban)
register()
