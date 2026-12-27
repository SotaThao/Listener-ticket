// Project management via Admin: du-an-doc, du-an-luu, du-an-bo, and command parsing (#140 part D).
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { EventEmitter } from 'node:events'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { startSupervisor } from '../../bots/supervisor.mjs'
import { saveToken } from '../github-auth.mjs'
import { parseCommandLine, projectHash, readProject } from '../projects.mjs'
import { readOwnerSettings } from '../settings.mjs'
import { openTeam } from '../team.mjs'

const OWNER = fileURLToPath(new URL('../owner.mjs', import.meta.url))

function noopSpawn() {
  const child = new EventEmitter()
  child.connected = true
  child.send = () => { queueMicrotask(() => child.emit('exit', 0, null)) }
  child.kill = () => { queueMicrotask(() => child.emit('exit', 0, 'SIGTERM')) }
  return child
}

const SAMPLE_PROFILE = {
  ten: 'Cửa hàng A',
  repo: 'To-Chuc/shop-a',
  ma_repo: 4242,
  trang_that: 'https://shop-a.example/',
  tep: {
    duoc_sua: 'src/[a-zA-Z0-9_./-]+\\.tsx?',
    khong_tu_sua: 'src/secret\\.ts',
    kiem_thu_moi: 'tests/[a-zA-Z0-9_.-]+\\.test\\.mjs',
    bo_qua: 'node_modules|dist',
    tu_sinh: 'AGENTS\\.md',
  },
  cai_dat: { khoa: 'package-lock.json', can: ['package.json', 'package-lock.json'], lenh: ['npm', 'ci'], ra: 'node_modules' },
  chuan_bi: [['node', 'scripts/prepare.mjs']],
  kiem_tra: [{ ten: 'test', lenh: ['npm', 'test'] }],
  phat_hanh: {
    workflow_id: 9001,
    workflow: '.github/workflows/deploy.yml',
    job: 'Build and deploy',
    buoc_dua_len: 'Deploy site',
    buoc_kiem: 'Smoke check',
    phien_ban: 'https://shop-a.example/version.txt',
  },
}

async function setupEnv(t, { ghApiUrl = null, routes = null } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'proj-setup-'))
  const home = join(root, 'home')
  const settingsFile = join(root, 'settings.json')
  const dbFile = join(home, 'team.sqlite')
  mkdirSync(home, { recursive: true })
  let routesFile = null
  if (routes) {
    routesFile = join(root, 'routes.json')
    writeFileSync(routesFile, JSON.stringify(routes))
  }
  writeFileSync(settingsFile, JSON.stringify({ home, ...(routesFile ? { routes: routesFile } : {}) }))
  const prevApi = process.env.AGENT_TEAM_GITHUB_API
  if (ghApiUrl) process.env.AGENT_TEAM_GITHUB_API = ghApiUrl
  const sup = await startSupervisor(settingsFile, { spawn: noopSpawn, pollReqMs: 25, heartbeatMs: 1000, watchMs: 10000 })
  const team = openTeam(dbFile)
  t.after(async () => {
    if (prevApi === undefined) delete process.env.AGENT_TEAM_GITHUB_API
    else process.env.AGENT_TEAM_GITHUB_API = prevApi
    await sup.close()
    team.close()
    rmSync(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 })
  })
  const runOwner = request => new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [OWNER, dbFile], { windowsHide: true })
    let stdout = '', stderr = ''
    child.stdout.setEncoding('utf8').on('data', d => { stdout += d })
    child.stderr.setEncoding('utf8').on('data', d => { stderr += d })
    child.on('error', reject)
    child.on('close', status => {
      try {
        assert.equal(status, 0, stderr)
        resolve(JSON.parse(stdout))
      } catch (e) { reject(e) }
    })
    child.stdin.end(JSON.stringify(request))
  })
  const act = (action, data = {}) => runOwner({ op: 'do', action, id: null, seen: null, data, actor: 'admin' })
  return { root, home, dbFile, team, sup, runOwner, act }
}

test('du-an-doc reads repo id, workflows, and latest run jobs/steps read-only via connected GitHub or routes', async t => {
  const secret = 'ghp_InspectRepoSecretToken1234567'
  const routeSecret = 'ghp_RouteOnlyInspectToken12345678'
  const requests = []
  const server = createServer((req, res) => {
    requests.push({ method: req.method, url: req.url })
    const auth = req.headers.authorization || ''
    if (auth !== `Bearer ${secret}` && auth !== `Bearer ${routeSecret}`) {
      res.writeHead(401, { 'Content-Type': 'application/json' })
      return res.end(JSON.stringify({ message: 'Bad credentials' }))
    }
    const send = body => { res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(body)) }
    if (req.url === '/user') return send({ login: 'alice' })
    if (req.url === '/repos/PersonalProjectJob/microbig') return send({ id: 1498903305, full_name: 'PersonalProjectJob/microbig', name: 'microbig', permissions: { push: true } })
    if (req.url === '/repos/To-Chuc/shop-a') return send({ id: 4242, full_name: 'To-Chuc/shop-a', name: 'shop-a', homepage: 'https://shop-a.example/', permissions: { push: true } })
    if (req.url.startsWith('/repos/To-Chuc/shop-a/actions/workflows?')) {
      return send({ workflows: [{ id: 9001, name: 'Deploy Prod', path: '.github/workflows/deploy.yml', state: 'active' }] })
    }
    if (req.url.startsWith('/repos/To-Chuc/shop-a/actions/workflows/9001/runs')) {
      return send({ workflow_runs: [{ id: 777 }] })
    }
    if (req.url.startsWith('/repos/To-Chuc/shop-a/actions/runs/777/jobs')) {
      return send({ jobs: [{ name: 'Build and deploy', steps: [{ name: 'Checkout' }, { name: 'Deploy site' }, { name: 'Smoke check' }] }] })
    }
    res.writeHead(404, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({ message: 'Not Found' }))
  })
  await new Promise(done => server.listen(0, '127.0.0.1', done))
  t.after(() => { server.closeAllConnections(); server.close() })
  const apiUrl = `http://127.0.0.1:${server.address().port}`

  // Without any GitHub account or routes -> clear refusal.
  const f1 = await setupEnv(t, { ghApiUrl: apiUrl })
  const noAuth = await f1.act('du-an-doc', { repo: 'To-Chuc/shop-a' })
  assert.equal(noAuth.ok, false)
  assert.match(noAuth.message, /Chưa kết nối tài khoản GitHub/)

  // With connected GitHub account -> returns repo id, workflow, jobs & steps; only GET calls made.
  await saveToken(f1.home, secret, { api: apiUrl })
  const info = await f1.act('du-an-doc', { repo: 'To-Chuc/shop-a' })
  assert.equal(info.ok, true)
  assert.equal(info.ket_qua.ma_repo, 4242)
  assert.equal(info.ket_qua.trang_that, 'https://shop-a.example/')
  assert.equal(info.ket_qua.workflows[0].id, 9001)
  assert.deepEqual(info.ket_qua.workflows[0].jobs, [{ name: 'Build and deploy', steps: ['Checkout', 'Deploy site', 'Smoke check'] }])
  assert.ok(requests.every(r => r.method === 'GET'), 'du-an-doc must never write to GitHub')

  // Unknown repo -> refused cleanly.
  const missing = await f1.act('du-an-doc', { repo: 'To-Chuc/khong-co' })
  assert.equal(missing.ok, false)
  assert.match(missing.message, /Không đọc được kho mã/)

  // Works via routes file even without connected GitHub accounts in home.
  const f2 = await setupEnv(t, { ghApiUrl: apiUrl, routes: { projects: [{ id: 4242, repo: 'To-Chuc/shop-a', mode: 'live', token: routeSecret }] } })
  const viaRoutes = await f2.act('du-an-doc', { repo: 'To-Chuc/shop-a' })
  assert.equal(viaRoutes.ok, true)
  assert.equal(viaRoutes.ket_qua.ma_repo, 4242)
})

test('du-an-luu validates before replacing, enforces da_xem concurrency, blocks repo change with open tickets, and du-an-bo enforces safety rules', async t => {
  const f = await setupEnv(t)

  // Invalid profile on creation is refused without creating files.
  const badCreate = await f.act('du-an-luu', { ma: 'shop-a', ho_so: { ...SAMPLE_PROFILE, trang_that: 'http://insecure/' }, mo_ta: 'Mô tả', nhat_ky: '', da_xem: null })
  assert.equal(badCreate.ok, false)
  assert.match(badCreate.message, /trang_that/)
  assert.equal(existsSync(join(f.home, 'projects', 'shop-a.json')), false)

  // Valid creation writes both files into <home>/projects/ and saves nhat_ky into cai-dat.json.
  const created = await f.act('du-an-luu', { ma: 'shop-a', ho_so: SAMPLE_PROFILE, mo_ta: 'Dự án thử nghiệm.', nhat_ky: 'https://git.example/journal.git', da_xem: null })
  assert.equal(created.ok, true)
  assert.equal(readProject(f.home, 'shop-a').repo, 'To-Chuc/shop-a')
  assert.equal(readOwnerSettings(f.home).data.nhat_ky['shop-a'], 'https://git.example/journal.git')
  const hash1 = created.ket_qua.da_xem
  assert.equal(hash1, projectHash(f.home, 'shop-a', 'https://git.example/journal.git'))

  // Saving an invalid update keeps the existing files intact.
  const badUpdate = await f.act('du-an-luu', { ma: 'shop-a', ho_so: { ...SAMPLE_PROFILE, kiem_tra: [] }, mo_ta: 'Mới', da_xem: hash1 })
  assert.equal(badUpdate.ok, false)
  assert.equal(readProject(f.home, 'shop-a').mo_ta, 'Dự án thử nghiệm.')

  // Stale da_xem is refused without overwriting.
  const stale = await f.act('du-an-luu', { ma: 'shop-a', ho_so: { ...SAMPLE_PROFILE, ten: 'Tên khác' }, mo_ta: 'Mới', da_xem: 'stale-hash' })
  assert.equal(stale.ok, false)
  assert.equal(stale.code, 'behind')
  assert.equal(readProject(f.home, 'shop-a').ten, 'Cửa hàng A')

  // Open ticket blocks changing repo AND blocks removing project.
  const ticket = f.team.create('owner', { du_an: 'shop-a', so: 1, tieu_de: 'Lỗi', noi_dung: 'Mô tả lỗi' })
  const repoChangeBlocked = await f.act('du-an-luu', { ma: 'shop-a', ho_so: { ...SAMPLE_PROFILE, repo: 'To-Chuc/shop-b' }, mo_ta: 'Mô tả', da_xem: hash1 })
  assert.equal(repoChangeBlocked.ok, false)
  assert.equal(repoChangeBlocked.code, 'busy')
  assert.match(repoChangeBlocked.message, /ticket đang mở/)

  const removeWithTicket = await f.act('du-an-bo', { ma: 'shop-a' })
  assert.equal(removeWithTicket.ok, false)
  assert.equal(removeWithTicket.code, 'busy')

  // Stop the ticket; now repo change works, and enabled channel still blocks removal.
  f.team.event('owner', ticket.id, 'dung', { ly_do: 'Xong thử' })
  const repoChanged = await f.act('du-an-luu', { ma: 'shop-a', ho_so: { ...SAMPLE_PROFILE, repo: 'To-Chuc/shop-b' }, mo_ta: 'Mô tả mới', da_xem: hash1 })
  assert.equal(repoChanged.ok, true)
  assert.equal(readProject(f.home, 'shop-a').repo, 'To-Chuc/shop-b')

  f.team.setChannel('owner', { ma: 'tg:-1', du_an: 'shop-a', bat: true })
  const removeWithChannel = await f.act('du-an-bo', { ma: 'shop-a' })
  assert.equal(removeWithChannel.ok, false)
  assert.match(removeWithChannel.message, /kênh đang bật/)

  // Disable channel -> removal succeeds and cleans files + nhat_ky.
  f.team.setChannel('owner', { ma: 'tg:-1', du_an: 'shop-a', bat: false })
  const removed = await f.act('du-an-bo', { ma: 'shop-a' })
  assert.equal(removed.ok, true)
  assert.equal(existsSync(join(f.home, 'projects', 'shop-a.json')), false)
  assert.equal(existsSync(join(f.home, 'projects', 'shop-a.md')), false)
  assert.equal(readOwnerSettings(f.home).data.nhat_ky?.['shop-a'], undefined)

  // Shipped project cannot be removed from Admin.
  const view = await f.runOwner({ op: 'view' })
  const shipped = view.du_an.find(p => p.kem_ma_nguon && !p.trong_home)
  assert.ok(shipped, 'a shipped project exists')
  const removeShipped = await f.act('du-an-bo', { ma: shipped.ma })
  assert.equal(removeShipped.ok, false)
  assert.match(removeShipped.message, /đi kèm mã nguồn/)
})

test('parseCommandLine splits argv with quotes and rejects unclosed quotes without shell execution', () => {
  assert.deepEqual(parseCommandLine('npm run "test:unit" -- --grep \'a b\''), ['npm', 'run', 'test:unit', '--', '--grep', 'a b'])
  assert.deepEqual(parseCommandLine('node "scripts/a \\"b\\".mjs"'), ['node', 'scripts/a "b".mjs'])
  assert.deepEqual(parseCommandLine('   '), [])
  assert.throws(() => parseCommandLine('npm run "unclosed'), { code: 'project' })
  assert.throws(() => parseCommandLine("npm run 'unclosed"), { code: 'project' })
})
