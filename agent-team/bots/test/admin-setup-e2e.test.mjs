// Cross-platform full E2E: empty home -> real supervisor + 6 bots -> GitHub -> project -> Telegram -> unassigned chat -> assign -> report /start -> test report -> customer message in queue + full secret scan including OS process list (#140).
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { openTeam } from '../../core/team.mjs'

const RUN = fileURLToPath(new URL('../run.mjs', import.meta.url))
const OWNER = fileURLToPath(new URL('../../core/owner.mjs', import.meta.url))

async function until(check, label, ms = 15000) {
  for (const end = Date.now() + ms; Date.now() < end; await wait(60)) {
    const v = await check()
    if (v) return v
  }
  assert.fail('timeout: ' + label)
}

function readProcessCommandLines() {
  if (process.platform === 'win32') {
    const out = spawnSync('powershell', ['-NoProfile', '-Command', 'Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }'], { encoding: 'utf8', timeout: 8000 })
    return out.stdout || ''
  }
  const out = spawnSync('ps', ['-eo', 'args'], { encoding: 'utf8', timeout: 5000 })
  return out.stdout || ''
}

function walkFiles(dir) {
  if (!existsSync(dir)) return []
  const out = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name)
    if (entry.isDirectory()) out.push(...walkFiles(full))
    else if (entry.isFile()) out.push(full)
  }
  return out
}

test('full E2E setup from empty home to queued customer message and test report, with zero token leaks everywhere including process list', async t => {
  const ghSecret = 'ghp_NodeE2EGitHubSecretToken445566'
  const tgSecret = '888999:AANodeE2ETelegramSecretToken778899'
  const unassignedSecretText = 'TIN_NHOM_CHUA_GAN_KHONG_LUU_554433'
  const customerText = 'Nút thanh toán bị che trên màn hình nhỏ'

  const tgUpdates = []
  const tgSent = []

  const ghServer = createServer((req, res) => {
    if (req.headers.authorization !== `Bearer ${ghSecret}`) {
      res.writeHead(401, { 'Content-Type': 'application/json' })
      return res.end(JSON.stringify({ message: 'Bad credentials' }))
    }
    const send = (body, headers = {}) => {
      res.writeHead(200, { 'Content-Type': 'application/json', ...headers })
      res.end(JSON.stringify(body))
    }
    if (req.url === '/user') return send({ login: 'owner-ci' }, { 'x-oauth-scopes': 'repo' })
    if (req.url === '/repos/PersonalProjectJob/microbig') return send({ id: 1498903305, full_name: 'PersonalProjectJob/microbig', name: 'microbig', private: true, archived: false, permissions: { push: true } })
    if (req.url === '/repos/To-Chuc/web-a') return send({ id: 6060, full_name: 'To-Chuc/web-a', name: 'web-a', homepage: 'https://weba.example/', private: true, archived: false, permissions: { push: true } })
    if (req.url.startsWith('/repos/To-Chuc/web-a/actions/workflows?')) return send({ workflows: [{ id: 7001, name: 'Deploy', path: '.github/workflows/deploy.yml', state: 'active' }] })
    if (req.url.startsWith('/repos/To-Chuc/web-a/actions/workflows/7001/runs')) return send({ workflow_runs: [{ id: 7002 }] })
    if (req.url.startsWith('/repos/To-Chuc/web-a/actions/runs/7002/jobs')) return send({ jobs: [{ name: 'Release', steps: [{ name: 'Deploy Site' }, { name: 'Verify Site' }] }] })
    res.writeHead(404)
    res.end('{}')
  })

  const tgServer = createServer((req, res) => {
    let raw = ''
    req.setEncoding('utf8')
    req.on('data', d => { raw += d })
    req.on('end', () => {
      const prefix = `/bot${tgSecret}/`
      if (!req.url?.startsWith(prefix)) {
        res.writeHead(401, { 'Content-Type': 'application/json' })
        return res.end(JSON.stringify({ ok: false }))
      }
      const method = req.url.slice(prefix.length)
      const body = raw ? JSON.parse(raw) : {}
      const send = result => {
        res.writeHead(200, { 'Content-Type': 'application/json' })
        res.end(JSON.stringify({ ok: true, result }))
      }
      if (method === 'getMe') return send({ id: 888999, username: 'ci_nam_bot', can_read_all_group_messages: true })
      if (method === 'getWebhookInfo') return send({ url: '' })
      if (method === 'getUpdates') {
        const offset = Number(body.offset || 0)
        return send(tgUpdates.filter(u => u.update_id >= offset))
      }
      if (method === 'sendMessage') {
        tgSent.push(body)
        return send({ message_id: 200 + tgSent.length })
      }
      res.writeHead(404)
      res.end('{"ok":false}')
    })
  })

  await new Promise(done => ghServer.listen(0, '127.0.0.1', done))
  await new Promise(done => tgServer.listen(0, '127.0.0.1', done))
  t.after(() => {
    ghServer.closeAllConnections(); ghServer.close()
    tgServer.closeAllConnections(); tgServer.close()
  })

  const root = mkdtempSync(join(tmpdir(), 'team-e2e-'))
  const home = join(root, 'home')
  const settingsFile = join(root, 'settings.json')
  const dbFile = join(home, 'team.sqlite')
  writeFileSync(settingsFile, JSON.stringify({ home }))

  let supLogs = ''
  const sup = spawn(process.execPath, [RUN, settingsFile, 'tat-ca'], {
    windowsHide: true,
    env: {
      ...process.env,
      NODE_NO_WARNINGS: '1',
      AGENT_TEAM_GITHUB_API: `http://127.0.0.1:${ghServer.address().port}`,
      AGENT_TEAM_TELEGRAM_API: `http://127.0.0.1:${tgServer.address().port}`,
      AGENT_TEAM_TG_POLL_SECONDS: '1',
    },
  })
  sup.stdout.setEncoding('utf8').on('data', d => { supLogs += d })
  sup.stderr.setEncoding('utf8').on('data', d => { supLogs += d })

  t.after(async () => {
    if (sup.exitCode === null) {
      sup.kill('SIGTERM')
      await new Promise(done => {
        const timer = setTimeout(() => { try { sup.kill('SIGKILL') } catch {} done() }, 6000)
        sup.once('exit', () => { clearTimeout(timer); done() })
      })
    }
    rmSync(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 })
  })

  await until(() => existsSync(join(home, 'trang-thai.json')) && existsSync(dbFile), 'supervisor initialized home')

  const replies = []
  const askOwner = req => new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [OWNER, dbFile], { windowsHide: true })
    let stdout = '', stderr = ''
    child.stdout.setEncoding('utf8').on('data', d => { stdout += d })
    child.stderr.setEncoding('utf8').on('data', d => { stderr += d })
    child.on('error', reject)
    child.on('close', status => {
      try {
        assert.equal(status, 0, stderr)
        replies.push(stdout)
        resolve(JSON.parse(stdout))
      } catch (e) { reject(e) }
    })
    child.stdin.end(JSON.stringify(req))
  })
  const act = (action, data = {}) => askOwner({ op: 'do', action, id: null, seen: null, data, actor: 'admin' })

  // 1. Connect GitHub, inspect repo, save project.
  const ghAdded = await act('gh-khoa', { khoa: ghSecret })
  assert.equal(ghAdded.ok, true, ghAdded.message)
  const inspected = await act('du-an-doc', { repo: 'To-Chuc/web-a' })
  assert.equal(inspected.ok, true, inspected.message)
  const wf = inspected.ket_qua.workflows[0], job = wf.jobs[0]
  const savedProj = await act('du-an-luu', {
    ma: 'web-a',
    da_xem: null,
    mo_ta: 'Dự án web-a.',
    nhat_ky: '',
    ho_so: {
      ten: 'Web A',
      repo: inspected.ket_qua.repo,
      ma_repo: inspected.ket_qua.ma_repo,
      trang_that: inspected.ket_qua.trang_that,
      tep: { duoc_sua: 'src/.+' },
      cai_dat: null,
      chuan_bi: [],
      kiem_tra: [{ ten: 'test', lenh: ['npm', 'test'] }],
      phat_hanh: { workflow_id: wf.id, workflow: wf.path, job: job.name, buoc_dua_len: job.steps[0], buoc_kiem: job.steps[1], phien_ban: 'https://weba.example/version.txt' },
    },
  })
  assert.equal(savedProj.ok, true, savedProj.message)

  // 2. Add Telegram bot.
  const tgAdded = await act('ket-noi-them', { ten: 'tg', token: tgSecret })
  assert.equal(tgAdded.ok, true, tgAdded.message)

  // 3. Unassigned chat message -> seen without storing content -> assign channel.
  tgUpdates.push({
    update_id: 1,
    message: { message_id: 10, chat: { id: -100555, type: 'supergroup', title: 'Nhóm Web A' }, from: { id: 3301, first_name: 'Khách' }, text: unassignedSecretText },
  })
  const seen = await until(async () => (await askOwner({ op: 'view' })).kenh_thay.find(c => c.ma === 'tg:-100555'), 'unassigned group detected')
  assert.equal(seen.nguoi_thay[0].ma, '3301')
  const assigned = await act('kenh', { ma: seen.ma, du_an: 'web-a', nguoi_gui: ['3301'], chi_doc: false, bat: true })
  assert.equal(assigned.ok, true, assigned.message)

  // 4. Report destination via /start + test report.
  const link = await act('bao-cao-chon', { ket_noi: 'tg' })
  assert.equal(link.ok, true, link.message)
  const code = new URL(link.ket_qua.url).searchParams.get('start')
  tgUpdates.push({
    update_id: 2,
    message: { message_id: 20, chat: { id: 99001, type: 'private' }, from: { id: 99001, first_name: 'Owner' }, text: `/start ${code}` },
  })
  await until(async () => (await askOwner({ op: 'view' })).cai_dat.bao_cao?.den === '99001', 'report destination set')
  const tested = await act('bao-cao-thu', {})
  assert.equal(tested.ok, true, tested.message)
  assert.ok(tgSent.some(m => m.chat_id === 99001 && m.text.includes('Tin thử')))

  // 5. Customer message enters queue in SQLite.
  tgUpdates.push({
    update_id: 3,
    message: { message_id: 30, chat: { id: -100555, type: 'supergroup', title: 'Nhóm Web A' }, from: { id: 3301, first_name: 'Khách' }, text: customerText },
  })
  await until(() => {
    const team = openTeam(dbFile, { readOnly: true })
    try { return team.incoming('tg:-100555', 'moi').some(m => m.noi_dung === customerText) } finally { team.close() }
  }, 'customer message queued')

  // 6. Scan OS process list while supervisor and bots are still running!
  const procLines = readProcessCommandLines()
  for (const secret of [ghSecret, tgSecret]) {
    assert.ok(!procLines.includes(secret), 'token must never appear in process command lines')
  }

  // 7. Scan Admin replies, SQLite, status, requests, cai-dat.json, and supervisor logs.
  const allReplies = replies.join('\n')
  for (const secret of [ghSecret, tgSecret]) {
    assert.ok(!allReplies.includes(secret), 'token leaked in Admin answers')
    assert.ok(!supLogs.includes(secret), 'token leaked in supervisor logs')
  }
  assert.ok(!allReplies.includes(unassignedSecretText), 'unassigned message text leaked in Admin answers')

  for (const file of ['team.sqlite', 'team.sqlite-wal', 'trang-thai.json', 'cai-dat.json'].map(n => join(home, n)).filter(existsSync)) {
    const raw = readFileSync(file).toString('latin1')
    for (const secret of [ghSecret, tgSecret]) assert.ok(!raw.includes(secret), `token leaked in ${file}`)
    assert.ok(!raw.includes(unassignedSecretText), `unassigned text stored in ${file}`)
  }
  for (const file of walkFiles(join(home, 'yeu-cau'))) {
    const raw = readFileSync(file).toString('latin1')
    for (const secret of [ghSecret, tgSecret]) assert.ok(!raw.includes(secret), `token leaked in ${file}`)
  }
})
