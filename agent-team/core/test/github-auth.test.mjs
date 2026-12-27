// GitHub account connections (#135 part 2): fake gh CLI + fake localhost GitHub API. Never touches real GitHub or host gh config.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, symlinkSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { context } from '../../bots/context.mjs'
import { checkGitHub, withoutGitHub } from '../../bots/coordinator.mjs'
import { turn } from '../../bots/run.mjs'
import { tokenOf } from '../../bots/tg-triage.mjs'
import { addProject, CLEAR, place, PLAN, setup } from '../../bots/test/support.mjs'
import { desk as makeDesk } from '../../machines/gate.mjs'
import { openMachines } from '../../machines/registry.mjs'
import { checkAccount, DEVICE_URL, extractDeviceCode, githubView, loadAccounts, readLogin, removeAccount, REVOKE_OAUTH_URL, REVOKE_TOKEN_URL, saveToken, startLogin, verifyToken } from '../github-auth.mjs'
import { openTeam } from '../team.mjs'

const OWNER = fileURLToPath(new URL('../owner.mjs', import.meta.url))
const FAKE_GH_SCRIPT = `
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
const cfg = JSON.parse(readFileSync(process.env.FAKE_GH_CFG, 'utf8'))
const logFile = process.env.FAKE_GH_LOG
if (logFile) {
  writeFileSync(logFile, JSON.stringify({
    argv: process.argv.slice(2),
    ghConfigDir: process.env.GH_CONFIG_DIR || null,
    ghToken: process.env.GH_TOKEN || null,
    githubToken: process.env.GITHUB_TOKEN || null,
  }))
}
if (cfg.stderr) process.stderr.write(cfg.stderr)
if (cfg.stdout) process.stdout.write(cfg.stdout)
if (cfg.waitFile) {
  const end = Date.now() + (cfg.maxWait || 15000)
  while (!existsSync(cfg.waitFile) && Date.now() < end) await new Promise(r => setTimeout(r, 40))
} else if (cfg.sleepMs) {
  await new Promise(r => setTimeout(r, cfg.sleepMs))
}
if (cfg.exitCode) process.exit(cfg.exitCode)
if (cfg.token) {
  mkdirSync(process.env.GH_CONFIG_DIR, { recursive: true })
  const yaml = cfg.multiUser
    ? \`github.com:\\n    git_protocol: https\\n    users:\\n        \${cfg.user || 'octocat'}:\\n            oauth_token: \${cfg.token}\\n    user: \${cfg.user || 'octocat'}\\n\`
    : \`github.com:\\n    oauth_token: \${cfg.token}\\n    git_protocol: https\\n    user: \${cfg.user || 'octocat'}\\n\`
  writeFileSync(join(process.env.GH_CONFIG_DIR, 'hosts.yml'), yaml)
}
`

async function fakeApi(t, handler) {
  const requests = []
  const server = createServer((req, res) => {
    requests.push({ method: req.method, url: req.url, auth: req.headers.authorization || '' })
    const out = handler(req, res)
    if (out === undefined) return
    const { status = 200, headers = {}, body = {} } = out
    res.writeHead(status, { 'Content-Type': 'application/json', ...headers })
    res.end(typeof body === 'string' ? body : JSON.stringify(body))
  })
  await new Promise(done => server.listen(0, '127.0.0.1', done))
  t.after(() => { server.closeAllConnections(); server.close() })
  return { url: `http://127.0.0.1:${server.address().port}`, requests }
}

function makeHome(t, projects = { demo: { ma_repo: 101, repo: 'To-Chuc/demo' } }) {
  const root = mkdtempSync(join(tmpdir(), 'gh-auth-'))
  const home = join(root, 'home'), dbFile = join(home, 'team.sqlite'), fakeGh = join(root, 'fake-gh.mjs')
  mkdirSync(home, { recursive: true })
  writeFileSync(fakeGh, FAKE_GH_SCRIPT)
  const team = openTeam(dbFile)
  for (const [ma, more] of Object.entries(projects)) addProject(home, ma, more)
  t.after(() => { team.close(); rmSync(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }) })
  const runOwner = (request, extraEnv = {}) => new Promise(done => {
    const child = spawn(process.execPath, [OWNER, dbFile], { env: { ...process.env, ...extraEnv }, windowsHide: true })
    let stdout = '', stderr = ''
    child.stdout.setEncoding('utf8').on('data', d => { stdout += d })
    child.stderr.setEncoding('utf8').on('data', d => { stderr += d })
    child.on('close', status => done({ status, stderr, json: JSON.parse(stdout) }))
    child.stdin.end(JSON.stringify(request))
  })
  return { root, home, dbFile, team, fakeGh, runOwner }
}

async function until(check, label, ms = 12000) {
  for (const end = Date.now() + ms; Date.now() < end; await wait(40)) {
    const value = await check()
    if (value) return value
  }
  assert.fail('timeout: ' + label)
}

function walkFiles(dir) {
  if (!existsSync(dir)) return []
  const out = []
  for (const name of readdirSync(dir)) {
    const full = join(dir, name), info = lstatSync(full, { throwIfNoEntry: false })
    if (!info || info.isSymbolicLink()) continue
    if (info.isDirectory()) out.push(...walkFiles(full))
    else if (info.isFile()) out.push(full)
  }
  return out
}

test('gh device sign-in runs detached in its own GH_CONFIG_DIR, strips host tokens, ignores hostile URLs and sets 700/600 permissions', async t => {
  const f = makeHome(t, { demo: { ma_repo: 101, repo: 'To-Chuc/demo' }, kho: { ma_repo: 202, repo: 'To-Chuc/kho' } })
  const secret = 'gho_AliceSecretToken1234567890'
  const api = await fakeApi(t, req => {
    if (req.headers.authorization !== `Bearer ${secret}`) return { status: 401, body: { message: 'Bad credentials' } }
    if (req.url === '/user') return { status: 200, headers: { 'x-oauth-scopes': 'repo, read:org, gist' }, body: { login: 'alice' } }
    if (req.url === '/repos/To-Chuc/demo') return { status: 200, body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
    if (req.url === '/repos/To-Chuc/kho') return { status: 200, body: { id: 202, full_name: 'To-Chuc/kho', private: true, archived: false, permissions: { push: false } } }
    return { status: 404 }
  })

  const ghCfg = join(f.root, 'gh-cfg.json'), ghLog = join(f.root, 'gh-log.json'), release = join(f.root, 'release')
  writeFileSync(ghCfg, JSON.stringify({
    stderr: '! First copy your one-time code: AB12-CD34\nOpen this URL to continue in your web browser: https://evil.example/phish\n',
    waitFile: release,
    token: secret,
    user: 'spoofed-in-hosts',
    multiUser: true,
  }))
  const env = {
    AGENT_TEAM_GH: f.fakeGh,
    AGENT_TEAM_GITHUB_API: api.url,
    FAKE_GH_CFG: ghCfg,
    FAKE_GH_LOG: ghLog,
    GH_TOKEN: 'ghp_PersonalTokenMustNotBeInherited1234',
    GITHUB_TOKEN: 'ghp_PersonalTokenMustNotBeInherited5678',
  }

  const started = await f.runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, env)
  assert.equal(started.status, 0, started.stderr)
  assert.equal(started.json.ok, true)
  assert.deepEqual([started.json.ket_qua.trang_thai, started.json.ket_qua.ma, started.json.ket_qua.url], ['cho', 'AB12-CD34', DEVICE_URL])
  assert.ok(!JSON.stringify(started.json).includes('evil.example'))

  // A second sign-in while one is waiting is refused clearly.
  const second = await f.runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, env)
  assert.deepEqual([second.json.ok, second.json.code], [false, 'busy'])
  assert.match(second.json.message, /Đang có một phiên kết nối GitHub/)

  // Let fake gh finish; the detached helper finishes by itself after owner.mjs has exited.
  writeFileSync(release, 'ok')
  const finished = await until(async () => {
    const view = (await f.runOwner({ op: 'view' }, env)).json
    return view.github.dang_nhap?.trang_thai === 'xong' ? view : null
  }, 'detached login completion')

  assert.equal(finished.github.dang_nhap.ten, 'alice', 'account name comes from GitHub API, not hosts.yml')
  assert.deepEqual(finished.github.dang_nhap.du_an_ghi, ['demo'])
  assert.equal(finished.github.ds.length, 1)
  assert.equal(finished.github.du_an.find(p => p.ma === 'demo').trang_thai, 'ok')
  assert.equal(finished.github.du_an.find(p => p.ma === 'demo').nguoi, 'alice')
  assert.equal(finished.github.du_an.find(p => p.ma === 'kho').trang_thai, 'chua')
  assert.ok(api.requests.every(r => r.method === 'GET'), 'verification never writes to GitHub')

  // Verify gh CLI flags and stripped personal env vars.
  const logged = JSON.parse(readFileSync(ghLog, 'utf8'))
  assert.deepEqual(logged.argv, ['auth', 'login', '--hostname', 'github.com', '--web', '--git-protocol', 'https', '--skip-ssh-key', '--insecure-storage'])
  assert.ok(logged.ghConfigDir.startsWith(join(f.home, 'github')))
  assert.deepEqual([logged.ghToken, logged.githubToken], [null, null])

  // On POSIX, check 700 directory and 600 file permissions.
  if (process.platform !== 'win32') {
    const ghRoot = join(f.home, 'github'), acctDir = join(ghRoot, 'tk', 'gh-alice')
    assert.equal(statSync(ghRoot).mode & 0o777, 0o700)
    assert.equal(statSync(acctDir).mode & 0o777, 0o700)
    assert.equal(statSync(join(acctDir, 'hosts.yml')).mode & 0o777, 0o600)
    assert.equal(statSync(join(acctDir, 'meta.json')).mode & 0o777, 0o600)
  }

  // tokenOf reads from <home>/github/ when routes file is missing.
  assert.equal(tokenOf(undefined, { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home), secret)
  assert.equal(tokenOf(join(f.root, 'no-routes.json'), { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home), secret)
})

test('two accounts add without replacing each other, routes wins, overlapping choice is stable and shown, and remove works at once', async t => {
  const f = makeHome(t, { demo: { ma_repo: 101, repo: 'To-Chuc/demo' }, kho: { ma_repo: 202, repo: 'To-Chuc/kho' } })
  const tokenA = 'ghp_AccountAToken1234567890'
  const tokenB = 'github_pat_AccountBFineGrained123456'
  const api = await fakeApi(t, req => {
    const tok = req.headers.authorization.replace(/^Bearer /, '')
    if (tok === tokenA) {
      if (req.url === '/user') return { status: 200, headers: { 'x-oauth-scopes': 'repo' }, body: { login: 'alice' } }
      if (req.url === '/repos/To-Chuc/demo') return { status: 200, body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
      return { status: 404 }
    }
    if (tok === tokenB) {
      // Fine-grained token: no X-OAuth-Scopes header
      if (req.url === '/user') return { status: 200, body: { login: 'bob' } }
      if (req.url === '/repos/To-Chuc/demo') return { status: 200, body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
      if (req.url === '/repos/To-Chuc/kho') return { status: 200, body: { id: 202, full_name: 'To-Chuc/kho', private: true, archived: false, permissions: { push: true } } }
      return { status: 404 }
    }
    return { status: 401 }
  })

  const a = await saveToken(f.home, tokenA, { api: api.url, now: 1000 })
  const b = await saveToken(f.home, tokenB, { api: api.url, now: 2000 })
  assert.equal(a.ten, 'alice')
  assert.equal(b.ten, 'bob')
  assert.match(b.ghi_chu, /fine-grained.*chưa xác nhận được quyền ghi/i, 'honest note for fine-grained token')

  // Both accounts coexist; demo stably picks alice (first added) and shows bob as alternate; kho picks bob.
  const view = githubView(f.home, 3000)
  assert.equal(view.ds.length, 2)
  const demoRow = view.du_an.find(p => p.ma === 'demo'), khoRow = view.du_an.find(p => p.ma === 'kho')
  assert.deepEqual([demoRow.nguoi, demoRow.khac, demoRow.ten_trang_thai], ['alice', ['bob'], 'Dùng được'])
  assert.deepEqual([khoRow.nguoi, khoRow.khac, khoRow.ten_trang_thai], ['bob', [], 'Dùng được'])
  assert.match(khoRow.ghi_chu, /fine-grained/i)
  assert.equal(tokenOf(null, { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home), tokenA)
  assert.equal(tokenOf(null, { ma_repo: 202, repo: 'To-Chuc/kho' }, f.home), tokenB)

  // Explicit entry in routes file still wins over connected accounts.
  const routes = join(f.root, 'routes.json'), routeToken = 'ghp_RouteFileWins1234567890'
  writeFileSync(routes, JSON.stringify({ projects: [{ id: 101, repo: 'To-Chuc/demo', mode: 'live', token: routeToken }] }))
  assert.equal(tokenOf(routes, { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home), routeToken)
  assert.equal(tokenOf(routes, { ma_repo: 202, repo: 'To-Chuc/kho' }, f.home), tokenB, 'projects absent from routes still use connected accounts')

  // Removing alice takes effect immediately and says where to revoke on GitHub.
  const removed = removeAccount(f.home, a.id)
  assert.equal(removed.thu_hoi_url, REVOKE_TOKEN_URL)
  assert.match(removed.thong_bao, /Đã xóa khóa của @alice.*settings\/tokens/)
  assert.equal(tokenOf(null, { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home), tokenB)

  // Removing bob leaves demo without a token immediately.
  removeAccount(f.home, b.id)
  assert.throws(() => tokenOf(null, { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home), { code: 'route' })
})

test('clear Vietnamese messages for missing gh, expired code, refused, cancelled, killed helper, wrong account, moved repo, archived repo and no network', async t => {
  const f = makeHome(t, { demo: { ma_repo: 101, repo: 'To-Chuc/demo' } })

  // 1. Missing gh binary
  const missing = await f.runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, { AGENT_TEAM_GH: join(f.root, 'no-such-gh-bin') })
  assert.equal(missing.json.ok, false)
  assert.match(missing.json.message, /chưa cài GitHub CLI \(gh\)/)

  // 2. Refused on GitHub
  const ghCfg = join(f.root, 'gh-err.json')
  writeFileSync(ghCfg, JSON.stringify({ stderr: '! First copy your one-time code: EF56-GH78\nerror: access_denied by user\n', exitCode: 1 }))
  const refused = await f.runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, { AGENT_TEAM_GH: f.fakeGh, FAKE_GH_CFG: ghCfg })
  assert.equal(refused.json.ok, false)
  assert.match(refused.json.message, /từ chối xác nhận/)

  // 3. Expired code (helper exits by itself)
  writeFileSync(ghCfg, JSON.stringify({ stderr: '! First copy your one-time code: JK12-LM34\n', sleepMs: 10000 }))
  const expiring = await f.runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, { AGENT_TEAM_GH: f.fakeGh, FAKE_GH_CFG: ghCfg, AGENT_TEAM_GH_LOGIN_MS: '1000' })
  assert.equal(expiring.json.ok, true)
  const expired = await until(() => {
    const st = readLogin(f.home)
    return st?.trang_thai === 'loi' ? st : null
  }, 'login expiry')
  assert.match(expired.loi, /hết hạn/)

  // 4. Cancelled by Owner
  writeFileSync(ghCfg, JSON.stringify({ stderr: '! First copy your one-time code: PQ12-RS34\n', sleepMs: 15000 }))
  const active = await f.runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, { AGENT_TEAM_GH: f.fakeGh, FAKE_GH_CFG: ghCfg })
  assert.equal(active.json.ok, true)
  const cancelled = await f.runOwner({ op: 'do', action: 'gh-huy', id: null, seen: null, data: {}, actor: 'admin' })
  assert.equal(cancelled.json.ok, true)
  assert.equal(cancelled.json.ket_qua.trang_thai, 'huy')
  assert.match(cancelled.json.ket_qua.loi, /Đã hủy/)

  // 5. Stale state left by a killed helper does NOT block the next sign-in
  writeFileSync(join(f.home, 'github', 'dang-nhap.json'), JSON.stringify({ id: '0123456789abcdef', pid: 99999999, trang_thai: 'cho', ma: 'AAAA-BBBB', url: DEVICE_URL, bat_dau: Date.now() - 5000, het_han: Date.now() + 600000 }))
  const stale = readLogin(f.home)
  assert.equal(stale.trang_thai, 'loi')
  assert.match(stale.loi, /dừng giữa chừng/)
  // Starting a new login now succeeds instead of being blocked.
  writeFileSync(ghCfg, JSON.stringify({ stderr: '! First copy your one-time code: TU12-VW34\n', sleepMs: 15000 }))
  const afterStale = await f.runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, { AGENT_TEAM_GH: f.fakeGh, FAKE_GH_CFG: ghCfg })
  assert.equal(afterStale.json.ok, true)
  await f.runOwner({ op: 'do', action: 'gh-huy', id: null, seen: null, data: {}, actor: 'admin' })

  // 6. Wrong account (no write permission on any project), moved/renamed repo (301 and mismatched id/name), archived repo
  let mode = 'no-push'
  const api = await fakeApi(t, req => {
    if (req.url === '/user') return { status: 200, headers: { 'x-oauth-scopes': 'repo' }, body: { login: 'wronguser' } }
    if (req.url !== '/repos/To-Chuc/demo') return { status: 404 }
    if (mode === 'no-push') return { status: 200, body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: false } } }
    if (mode === 'moved-301') return { status: 301, headers: { location: 'https://api.github.com/repositories/101' }, body: {} }
    if (mode === 'renamed-body') return { status: 200, body: { id: 999, full_name: 'To-Chuc/demo-moi', private: true, archived: false, permissions: { push: true } } }
    if (mode === 'archived') return { status: 200, body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: true, permissions: { push: true } } }
    return { status: 200, body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
  })
  await assert.rejects(saveToken(f.home, 'ghp_WrongUserToken1234567890', { api: api.url }), /không có quyền ghi trên dự án nào/)
  mode = 'moved-301'
  await assert.rejects(saveToken(f.home, 'ghp_WrongUserToken1234567890', { api: api.url }), /đổi tên hoặc chuyển vị trí/)
  mode = 'renamed-body'
  await assert.rejects(saveToken(f.home, 'ghp_WrongUserToken1234567890', { api: api.url }), /đổi tên hoặc không khớp mã kho/)
  mode = 'archived'
  await assert.rejects(saveToken(f.home, 'ghp_WrongUserToken1234567890', { api: api.url }), /lưu trữ hoặc khóa/)
  assert.equal(loadAccounts(f.home).length, 0, 'failed accounts are never stored')

  // 7. No network: fails clearly when adding, and does NOT mark an existing working account as broken
  mode = 'ok'
  const saved = await saveToken(f.home, 'ghp_GoodToken12345678901234', { api: api.url })
  const deadUrl = 'http://127.0.0.1:1'
  await assert.rejects(saveToken(f.home, 'ghp_GoodToken12345678901234', { api: deadUrl }), /Không kết nối được tới GitHub/)
  const netCheck = await checkAccount(f.home, saved.id, { api: deadUrl })
  assert.equal(netCheck.mang, true)
  assert.equal(githubView(f.home).du_an.find(p => p.ma === 'demo').trang_thai, 'ok', 'network fault never marks key broken')
})

test('coordinator checks once a day, ignores network faults, alerts Owner once when broken, and holds only the tickets of that project', async t => {
  const s = await setup(t)
  const secret = 'ghp_CoordCheckToken123456789'
  let state = 'ok'
  const api = await fakeApi(t, req => {
    if (state === 'down') return { status: 503, body: { message: 'down' } }
    if (state === 'revoked') return { status: 401, body: { message: 'Bad credentials' } }
    if (req.url === '/user') return { status: 200, headers: { 'x-oauth-scopes': 'repo' }, body: { login: 'alice' } }
    if (req.url === '/repos/To-Chuc/demo') return { status: 200, body: { id: 1, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
    return { status: 404 }
  })

  const t0 = 1_700_000_000_000
  await saveToken(s.ctx.home, secret, { api: api.url, now: t0 })

  // Within 24h: periodic check skips without calling API.
  const callsBefore = api.requests.length
  assert.equal((await checkGitHub(s.ctx, { now: t0 + 1000, api: api.url })).checked, 0)
  assert.equal(api.requests.length, callsBefore)

  // After 24h during a network/503 outage: NOT marked broken, zero Owner alerts.
  state = 'down'
  const netOut = await checkGitHub(s.ctx, { now: t0 + 90_000_000, api: api.url })
  assert.equal(netOut.mang, true)
  assert.equal(githubView(s.ctx.home).du_an.find(p => p.ma === 'demo').trang_thai, 'ok')
  assert.deepEqual(s.told(), [])

  // Key revoked after 24h: marked broken and Owner gets exactly ONE notice even across multiple rounds.
  state = 'revoked'
  await checkGitHub(s.ctx, { now: t0 + 90_000_000, api: api.url })
  assert.equal(githubView(s.ctx.home).du_an.find(p => p.ma === 'demo').trang_thai, 'hong')
  await checkGitHub(s.ctx, { now: t0 + 180_000_000, api: api.url })
  await checkGitHub(s.ctx, { now: t0 + 270_000_000, api: api.url })
  const notices = s.told().filter(([kind]) => kind === 'kenh-loi')
  assert.equal(notices.length, 1, 'Owner hears once when a connection breaks, not once per round')
  assert.match(notices[0][1], /github:demo.*hết hạn hoặc bị thu hồi/)

  // A ticket of that project waits in the queue, also when it is the first one. Another project goes on.
  addProject(s.ctx.home, 'kho', { ma_repo: 2, repo: 'To-Chuc/kho' })
  s.team.beat('M1')
  const [id, other] = ['demo', 'kho'].map((du_an, i) => {
    const { id } = s.team.create('owner', { du_an, so: 70 + i, tieu_de: 'Việc', noi_dung: 'Việc' })
    s.team.event('ba', id, 'ro-viec', CLEAR, s.team.claim('ba', 'ba').key)
    s.team.event('dev', id, 'de-xuat', { main: s.main, nguyen_nhan: 'a', cach_sua: 'b', tep: ['src/a.tsx'], ke_hoach: PLAN }, s.team.claim('dev', 'dev').key)
    s.team.event('owner', id, 'duyet')
    return id
  })
  const go = () => turn(s.ctx, 'dieu-phoi', 'dp', { leave: withoutGitHub(s.ctx) })
  await go()
  assert.deepEqual([s.team.get(id).trang_thai, s.team.get(other).may], ['san-sang', 'M1'])
  s.team.beat('M2')
  await go()
  assert.equal(s.team.get(id).trang_thai, 'san-sang')

  // Looked at again after ten minutes. Then it goes on, and the next break is told again.
  state = 'ok'
  assert.equal((await checkGitHub(s.ctx, { now: t0 + 270_000_000 + 599_000, api: api.url })).checked, 0)
  assert.equal((await checkGitHub(s.ctx, { now: t0 + 270_000_000 + 600_000, api: api.url })).checked, 1)
  await go()
  assert.deepEqual([s.team.get(id).trang_thai, s.team.get(id).may], ['dang-lam', 'M2'])
  state = 'revoked'
  await checkGitHub(s.ctx, { now: t0 + 400_000_000, api: api.url })
  assert.equal(s.told().filter(([kind]) => kind === 'kenh-loi').length, 1)
  // An entry in the routes file still works while the connected account is broken.
  const routes = join(s.root, 'routes-song.json')
  writeFileSync(routes, JSON.stringify({ projects: [{ id: 1, repo: 'To-Chuc/demo', mode: 'live', token: 'x' }] }))
  assert.equal(withoutGitHub(s.ctx)({ du_an: 'demo' }), true)
  s.ctx.cfg.routes = routes
  assert.equal(withoutGitHub(s.ctx)({ du_an: 'demo' }), false)
})

test('safety: key never appears in Admin answers, SQLite files, logs, stderr, argv, errors, handoff docs, job folder or worker gate payload', async t => {
  const s = await setup(t)
  const secret = 'ghp_UltraSecretSentinelKey987654321'
  const api = await fakeApi(t, req => {
    if (req.headers.authorization !== `Bearer ${secret}`) return { status: 401, body: { message: 'Bad ' + secret } }
    if (req.url === '/user') return { status: 200, headers: { 'x-oauth-scopes': 'repo' }, body: { login: 'alice' } }
    if (req.url === '/repos/To-Chuc/demo') return { status: 200, body: { id: 1, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
    return { status: 404 }
  })

  const dbFile = join(s.ctx.home, 'team.sqlite')
  const machinesFile = join(s.ctx.home, 'machines.sqlite')
  const machines = openMachines(machinesFile)
  machines.close()

  // Add key via owner.mjs through stdin only (never argv).
  const runOwner = (request, extraEnv = {}) => new Promise(done => {
    const child = spawn(process.execPath, [OWNER, dbFile], {
      env: { ...process.env, AGENT_TEAM_GITHUB_API: api.url, ...extraEnv },
      windowsHide: true,
    })
    let stdout = '', stderr = ''
    child.stdout.setEncoding('utf8').on('data', d => { stdout += d })
    child.stderr.setEncoding('utf8').on('data', d => { stderr += d })
    child.on('close', status => done({ status, stdout, stderr }))
    child.stdin.end(JSON.stringify(request))
  })
  const added = await runOwner({ op: 'do', action: 'gh-khoa', id: null, seen: null, data: { khoa: secret }, actor: 'admin' })
  assert.equal(added.status, 0)
  assert.ok(!added.stdout.includes(secret) && !added.stderr.includes(secret), 'add answer and stderr hold no key')

  const acctId = JSON.parse(added.stdout).ket_qua.id
  const view = await runOwner({ op: 'view' })
  const checked = await runOwner({ op: 'do', action: 'gh-kiem', id: null, seen: null, data: { id: acctId }, actor: 'admin' })
  assert.ok(!view.stdout.includes(secret) && !view.stderr.includes(secret), 'view holds no key')
  assert.ok(!checked.stdout.includes(secret) && !checked.stderr.includes(secret), 'check holds no key')

  // Create a ticket, generate handoff documents, job folder, and worker gate handoff payload.
  const id = s.toFix()
  const ticketRes = await runOwner({ op: 'ticket', id })
  assert.ok(!ticketRes.stdout.includes(secret) && !ticketRes.stderr.includes(secret), 'ticket view holds no key')

  // Check SQLite databases (including WAL files) for the key.
  for (const name of ['team.sqlite', 'team.sqlite-wal', 'machines.sqlite', 'machines.sqlite-wal']) {
    const file = join(s.ctx.home, name)
    if (existsSync(file)) assert.ok(!readFileSync(file).toString('latin1').includes(secret), `${name} holds no key`)
  }

  // Check handoff docs and job folders for the key.
  for (const folder of [join(s.ctx.home, 'tickets'), join(s.ctx.home, 'data'), join(s.ctx.home, 'jobs'), join(s.ctx.home, 'fixes')]) {
    for (const file of walkFiles(folder)) {
      assert.ok(!readFileSync(file).toString('latin1').includes(secret), `${file} holds no key`)
    }
  }

  // Check what the gate sends to a worker machine.
  const desk = makeDesk({ machines: { working() {} } })
  const jobDir = join(s.ctx.home, 'tickets', 'demo', 'ticket-' + s.team.get(id).so)
  place(jobDir, { 'repo/src/a.tsx': 'const a = 1;\n' })
  desk.give('A', { id: 'v1', dir: jobDir, model: 'gpt', prompt: 'fix', bo_qua: '^(?:node_modules)$', chuan_bi: [] }, { events() {}, answer() {} })
  const handed = await desk.hand('A', 'v1')
  assert.ok(!JSON.stringify(handed).includes(secret), 'gate payload to worker machine holds no key')

  // Even when gh prints a token on stderr and fails, dang-nhap.json and error messages scrub it.
  const ghCfg = join(s.root, 'gh-leak.json'), fakeGh = join(s.root, 'fake-gh.mjs')
  writeFileSync(fakeGh, FAKE_GH_SCRIPT)
  writeFileSync(ghCfg, JSON.stringify({ stderr: `error with ${secret}\n`, exitCode: 1 }))
  const failed = await runOwner({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' }, { AGENT_TEAM_GH: fakeGh, FAKE_GH_CFG: ghCfg })
  assert.ok(!failed.stdout.includes(secret) && !failed.stderr.includes(secret), 'failed login scrubs secret')
  const stateJson = readFileSync(join(s.ctx.home, 'github', 'dang-nhap.json'), 'utf8')
  assert.ok(!stateJson.includes(secret), 'dang-nhap.json holds no key')

  const removed = await runOwner({ op: 'do', action: 'gh-go', id: null, seen: null, data: { id: acctId }, actor: 'admin' })
  assert.ok(!removed.stdout.includes(secret) && !removed.stderr.includes(secret), 'remove holds no key')
})

test('safety: symlinks, traversal IDs, malicious GitHub logins and untrusted gh codes cannot escape <home>/github/ or inject URLs', async t => {
  const f = makeHome(t, { demo: { ma_repo: 101, repo: 'To-Chuc/demo' } })

  // Untrusted gh output: only strict XXXX-XXXX code is accepted.
  assert.equal(extractDeviceCode('! First copy your one-time code: <script>alert(1)</script>'), null)
  assert.equal(extractDeviceCode('! First copy your one-time code: 12345-67890'), null)
  assert.equal(extractDeviceCode('! First copy your one-time code: abcd-efgh'), null)
  assert.equal(extractDeviceCode('! First copy your one-time code: A1B2-C3D4\nhttps://evil.example'), 'A1B2-C3D4')

  // Malicious account IDs are refused on check and remove.
  for (const bad of ['../outside', 'gh-../x', 'gh-a/b', 'pat-x-1234', '', null, 'CON']) {
    await assert.rejects(checkAccount(f.home, bad), { code: 'data' })
    assert.throws(() => removeAccount(f.home, bad), { code: 'data' })
  }

  // Malicious login returned by GitHub API is refused before creating any folder.
  const evilApi = await fakeApi(t, req => {
    if (req.url === '/user') return { status: 200, headers: { 'x-oauth-scopes': 'repo' }, body: { login: '../escape' } }
    return { status: 404 }
  })
  await assert.rejects(saveToken(f.home, 'ghp_MaliciousLoginToken123456', { api: evilApi.url }), /không hợp lệ/)
  assert.equal(existsSync(join(f.root, 'escape')), false)

  // Symlink inside <home>/github/ is refused and never followed.
  const outside = mkdtempSync(join(tmpdir(), 'gh-outside-'))
  t.after(() => rmSync(outside, { recursive: true, force: true }))
  const goodApi = await fakeApi(t, req => {
    if (req.url === '/user') return { status: 200, headers: { 'x-oauth-scopes': 'repo' }, body: { login: 'alice' } }
    if (req.url === '/repos/To-Chuc/demo') return { status: 200, body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
    return { status: 404 }
  })
  const ghFolder = join(f.home, 'github')
  rmSync(ghFolder, { recursive: true, force: true })
  try { symlinkSync(outside, ghFolder, 'junction') } catch { return t.skip('no links here') }
  await assert.rejects(saveToken(f.home, 'ghp_SymlinkTestToken12345678', { api: goodApi.url }), /liên kết/)
  assert.equal(readdirSync(outside).length, 0, 'nothing written through symlink')
  assert.throws(() => tokenOf(null, { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home), { code: 'route' })
})

test('a cancelled sign-in stops gh, keeps no key, and never touches the account that is already connected', async t => {
  const f = makeHome(t), good = 'ghp_AlreadyConnected1234567890', late = 'gho_ArrivesAfterCancel12345678'
  let hold = false, asked = 0
  const waiting = []
  const api = await fakeApi(t, (req, res) => {
    const reply = req.url === '/user' ? { headers: { 'x-oauth-scopes': 'repo' }, body: { login: 'ten_congty' } }
      : { body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } }
    if (!hold) return reply
    asked++
    waiting.push(() => { res.writeHead(200, { 'Content-Type': 'application/json', ...reply.headers }); res.end(JSON.stringify(reply.body)) })
  })
  const cfg = join(f.root, 'gh.json'), release = join(f.root, 'release')
  const env = { AGENT_TEAM_GH: f.fakeGh, AGENT_TEAM_GITHUB_API: api.url, FAKE_GH_CFG: cfg }
  const act = action => f.runOwner({ op: 'do', action, id: null, seen: null, data: {}, actor: 'admin' }, env)
  const login = token => writeFileSync(cfg, JSON.stringify({ stderr: '! First copy your one-time code: AB12-CD34\n', waitFile: release, token }))
  const ended = () => until(() => !readdirSync(join(f.home, 'github')).some(name => /^\.(?:login|huy)-/.test(name)), 'helper ended')
  const key = () => tokenOf(null, { ma_repo: 101, repo: 'To-Chuc/demo' }, f.home)

  // A company account has `_` in its name.
  login(good)
  assert.equal((await act('gh-bat-dau')).json.ket_qua.trang_thai, 'cho')
  writeFileSync(release, '')
  await until(() => readLogin(f.home).trang_thai === 'xong', 'connected')
  assert.equal(key(), good)
  rmSync(release)

  // Cancelled while gh waits for the browser: gh is gone, so a later confirmation there stores nothing.
  login(late)
  await act('gh-bat-dau')
  assert.equal((await act('gh-huy')).json.ket_qua.trang_thai, 'huy')
  await ended()
  writeFileSync(release, '')
  await wait(500)
  assert.ok(!walkFiles(join(f.home, 'github')).some(file => readFileSync(file, 'utf8').includes(late)))

  // Cancelled while GitHub is being asked about the new key.
  hold = true
  await act('gh-bat-dau')
  await until(() => asked, 'GitHub is asked')
  await act('gh-huy')
  hold = false
  waiting.forEach(answer => answer())
  await ended()
  assert.equal(readLogin(f.home).trang_thai, 'huy')
  assert.equal(key(), good)
  assert.equal(loadAccounts(f.home)[0].ten, 'ten_congty')
})

test('a process number left from before a restart is never killed', async t => {
  const f = makeHome(t), other = spawn(process.execPath, ['-e', 'setInterval(() => {}, 1000)'], { windowsHide: true })
  t.after(() => other.kill())
  mkdirSync(join(f.home, 'github'))
  const left = het_han => writeFileSync(join(f.home, 'github', 'dang-nhap.json'), JSON.stringify({ id: '0123456789abcdef', pid: other.pid, trang_thai: 'cho', ma: 'AAAA-BBBB', bat_dau: Date.now() - 5000, het_han }))
  left(Date.now() - 1)
  assert.match(readLogin(f.home).loi, /hết hạn/)
  left(Date.now() + 60000)
  await f.runOwner({ op: 'do', action: 'gh-huy', id: null, seen: null, data: {}, actor: 'admin' })
  await wait(300)
  assert.equal(other.exitCode ?? other.signalCode, null)
})

test('GitHub limiting the number of calls is not a broken key', async t => {
  const f = makeHome(t)
  let limited = null
  const api = await fakeApi(t, req => limited && req.url === limited.url ? limited
    : req.url === '/user' ? { headers: { 'x-oauth-scopes': 'repo' }, body: { login: 'alice' } }
    : { body: { id: 101, full_name: 'To-Chuc/demo', private: true, archived: false, permissions: { push: true } } })
  const { id } = await saveToken(f.home, 'ghp_LimitedToken1234567890', { api: api.url })
  for (const url of ['/user', '/repos/To-Chuc/demo']) for (const answer of [{ status: 429 }, { status: 403, headers: { 'x-ratelimit-remaining': '0' } }, { status: 403, headers: { 'retry-after': '60' } }]) {
    limited = { url, ...answer }
    const checked = await checkAccount(f.home, id, { api: api.url })
    assert.equal(checked.mang, true)
    assert.match(checked.loi, /giới hạn số lần gọi/)
    assert.equal(githubView(f.home).du_an[0].trang_thai, 'ok')
  }
})
