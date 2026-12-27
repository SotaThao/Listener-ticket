// A real supervisor and worker under a disposable HOME, with a loopback gate and no OS startup changes.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'
import { installer, program } from '../gate.mjs'
import { decode, encode, put, versionOf } from '../pack.mjs'
import { fake } from './play.mjs'

export const worker = 'agent-team/machines/worker.mjs'
export async function until(check, label) {
  for (const end = Date.now() + 20000; Date.now() < end; await wait(25)) if (check()) return
  assert.fail('timeout: ' + label)
}
export function build(inject) {
  const { tep } = program(), entry = tep.find(([path]) => path === worker)
  const source = Buffer.from(entry[1], 'base64').toString('utf8')
  entry[1] = Buffer.from(source.replace('\n', '\n' + inject + '\n')).toString('base64')
  return { ban: versionOf(tep), tep }
}
export function installAt(root, code) {
  mkdirSync(root, { recursive: true })
  put(root, code)
  writeFileSync(join(root, 'ban.txt'), code.ban)
}
export async function station(t) {
  const root = mkdtempSync(join(tmpdir(), 'station-')), home = join(root, 'worker'), app = join(home, 'app'), used = join(home, 'ban.txt')
  const original = program(), config = join(home, 'may.json'), script = join(root, 'setup.mjs'), state = join(root, 'fake.json')
  const env = { ...process.env, AGENT_TEAM_MAY_HOME: home, AGENT_TEAM_MAY_AUTOSTART: '0', AGENT_TEAM_MAY_BEAT: '60',
    AGENT_TEAM_ORCA: fake, FAKE_ORCA: state, HOME: root, USERPROFILE: root, APPDATA: root, GD2_PLAYWRIGHT_CLI: '' }
  installAt(app, original)
  writeFileSync(script, installer())
  writeFileSync(state, JSON.stringify({ accounts: { system: 10 }, selected: 'system', home }))
  const f = { root, home, app, used, config, original, env, offer: original, starts: [], beats: 0, downloads: 0, removed: false }
  const children = new Set(), errors = []
  const server = createServer(async (req, res) => {
    const reply = async (value, status = 200) => { res.writeHead(status); res.end(await encode(value)) }
    try {
      if (req.url === '/chuong-trinh') { f.downloads++; return await reply(f.offer) }
      const parts = []
      for await (const chunk of req) parts.push(chunk)
      const data = parts.length ? await decode(Buffer.concat(parts)) : {}
      if (req.url === '/ghi-ten') {
        await f.register?.()
        if (f.reject) return await reply({ loi: 'refused' }, 400)
        f.replacement = data.khoa
        await f.registered?.()
        return await reply({ ten: 'A2' })
      }
      if (req.url === '/nhip') {
        const fresh = Boolean(f.replacement && req.headers.authorization === 'Bearer ' + f.replacement)
        if (data.that) f.starts.push({ ban: data.that.ban, fresh })
        f.beats++
        const extra = await f.beat?.(data)
        if (extra === 503) return await reply({}, 503)
        if (f.removed || f.replacement && !fresh || extra === 401) return await reply({}, 401)
        return await reply({ trang_thai: 'san-sang', ban: f.offer.ban, ...extra })
      }
      if (req.url === '/viec/j' && f.job) return f.job(req, res)
      await reply({}, 410)
    } catch (error) { errors.push(error); res.destroy() }
  })
  await new Promise(done => server.listen(0, '127.0.0.1', done))
  const url = 'http://127.0.0.1:' + server.address().port
  writeFileSync(config, JSON.stringify({ url, khoa: 'first', ten: 'A' }))
  f.start = (what = 'lam') => {
    const args = what === 'cai' ? [script, url, 'x'.repeat(43)] : [join(app, worker), what]
    // On Linux and macOS the program that the installer started would outlive it. Stop both, as a closed terminal does.
    const group = what === 'cai' && process.platform !== 'win32'
    const child = spawn(process.execPath, args, { env, windowsHide: true, detached: group, stdio: ['ignore', 'pipe', 'pipe'] })
    if (group) child.kill = signal => { try { return process.kill(-child.pid, signal) } catch { return false } }
    children.add(child)
    const processTest = { text: '', kill: () => child.kill() }
    for (const out of [child.stdout, child.stderr]) out.setEncoding('utf8').on('data', text => { processTest.text += text })
    child.on('close', code => { children.delete(child); processTest.code = code })
    processTest.end = async (code = 0) => {
      await until(() => !children.has(child), 'stop ' + what)
      assert.equal(processTest.code, code)
    }
    return processTest
  }
  f.stop = async child => { f.removed = true; await child.end(); assert.ok(!existsSync(config)) }
  f.version = () => existsSync(used) ? readFileSync(used, 'utf8').trim() : null
  t.after(async () => {
    for (const child of children) child.kill()
    server.closeAllConnections()
    server.close()
    await until(() => !children.size, 'close processes')
    rmSync(root, { recursive: true, force: true, maxRetries: 12, retryDelay: 100 })
    assert.deepEqual(errors, [])
  })
  return f
}
