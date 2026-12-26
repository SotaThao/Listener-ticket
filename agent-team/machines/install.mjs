// Runs on the new machine:  node cai-may.mjs <address of the gate> <code>
// It only fetches the program and starts it. Everything after that is worker.mjs.
import { spawnSync } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { gunzipSync } from 'node:zlib'

const [url, code] = process.argv.slice(2), stop = text => { console.error(text); process.exit(1) }
if (!/^https?:\/\/[\w.:-]+$/.test(url || '') || !/^[\w-]{43}$/.test(code || '')) stop('Chép lại đủ lệnh cài trong Admin.')
if (Number(process.versions.node.split('.')[0]) < 22) stop(`Cần Node 22 trở lên, máy đang có ${process.versions.node}.`)
const app = join(process.env.AGENT_TEAM_MAY_HOME || join(homedir(), '.agent-team'), 'app')
let found
try {
  const response = await fetch(url + '/chuong-trinh', { signal: AbortSignal.timeout(60000) })
  if (!response.ok) throw new Error('HTTP ' + response.status)
  found = JSON.parse(gunzipSync(Buffer.from(await response.arrayBuffer())))
} catch (error) { stop(`Không tới được cổng máy ${url}: ${error.cause?.code || error.message}. Kiểm tra Tailscale đang bật rồi chạy lại lệnh.`) }
for (const [path, data] of found.tep) {
  if (!/^(?:[\w-]+\/)+[\w-]+\.mjs$/.test(path)) stop('Chương trình tải về không đúng.')
  mkdirSync(dirname(join(app, path)), { recursive: true })
  writeFileSync(join(app, path), Buffer.from(data, 'base64'))
}
writeFileSync(join(app, 'ban.txt'), found.ban)
process.exit(spawnSync(process.execPath, [join(app, 'agent-team/machines/worker.mjs'), 'cai', url, code], { stdio: 'inherit' }).status ?? 1)
