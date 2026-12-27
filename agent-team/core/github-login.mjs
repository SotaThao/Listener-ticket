// Detached helper for `gh auth login --web`: keeps waiting after owner.mjs exits, writes safe state atomically,
// and moves the staged GH_CONFIG_DIR into <home>/github/tk/<id> only after GitHub confirms the account.
import { spawn } from 'node:child_process'
import { existsSync, readFileSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { assertSafePath, cleanGhEnv, DEVICE_URL, extractDeviceCode, finishOAuthStage, githubDir, scrubSecret, writeJsonAtomic } from './github-auth.mjs'

const [home, id, expiresArg, teamFile] = process.argv.slice(2)
if (!home || !/^[0-9a-f]{16}$/.test(id || '')) process.exit(2)

const base = githubDir(home)
const stateFile = join(base, 'dang-nhap.json')
const stageDir = join(base, `.login-${id}`)
const cancelFile = join(base, `.huy-${id}`)
const expiresAt = Number(expiresArg) || Date.now() + 15 * 60 * 1000
const startedAt = Date.now()

let current = {
  id,
  pid: process.pid,
  trang_thai: 'khoi-tao',
  ma: null,
  url: null,
  bat_dau: startedAt,
  het_han: expiresAt,
  ket_thuc: null,
  ten: null,
  id_nguoi: null,
  du_an_ghi: [],
  ghi_chu: null,
  loi: null,
}

/** The Owner has not cancelled this sign-in or begun another one. */
function wanted() {
  if (existsSync(cancelFile)) return false
  try {
    const state = JSON.parse(readFileSync(stateFile, 'utf8'))
    return state.id === id && ['khoi-tao', 'cho'].includes(state.trang_thai)
  } catch (error) { return error.code !== 'ENOENT' } // it may be replaced at this moment
}
function publish(patch) {
  if (!wanted()) return
  current = { ...current, ...patch }
  writeJsonAtomic(base, stateFile, current)
}

function cleanup() {
  rmSync(stageDir, { recursive: true, force: true })
  rmSync(cancelFile, { force: true })
}

function classifyFailure(text, errorCode) {
  if (errorCode === 'ENOENT') return 'Máy chủ chưa cài GitHub CLI (gh). Cài gh rồi thử lại.'
  const lower = scrubSecret(text).toLowerCase()
  if (/unknown (?:flag|command)/.test(lower)) return 'GitHub CLI (gh) trên máy chủ không hợp với bản này. Cập nhật gh rồi thử lại.'
  if (/expired|timed out|timeout/.test(lower)) return 'Mã xác nhận đã hết hạn. Bấm Kết nối GitHub để tạo mã mới.'
  if (/access_denied|denied|refused|rejected|declined/.test(lower)) return 'Bạn đã từ chối xác nhận trên GitHub.'
  if (/cancel|interrupt|aborted/.test(lower)) return 'Đã hủy kết nối GitHub.'
  if (/no such host|econnrefused|enotfound|enetunreach|dial tcp|network|connection refused|tls|eof/.test(lower)) {
    return 'Không kết nối được tới GitHub. Kiểm tra mạng trên máy chủ rồi thử lại.'
  }
  return 'Đăng nhập GitHub không thành công. Thử lại sau.'
}

async function main() {
  assertSafePath(base, stageDir)
  if (!wanted()) return cleanup()
  publish({ pid: process.pid })

  const bin = process.env.AGENT_TEAM_GH || 'gh'
  const isScript = /\.mjs$/i.test(bin)
  // Ubuntu ships gh 2.46, which has no --skip-ssh-key. With https gh asks nothing about SSH keys, so it is not needed.
  const ghArgs = ['auth', 'login', '--hostname', 'github.com', '--web', '--git-protocol', 'https', '--insecure-storage']
  const child = spawn(isScript ? process.execPath : bin, isScript ? [bin, ...ghArgs] : ghArgs, {
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
    env: cleanGhEnv({ GH_CONFIG_DIR: stageDir }),
  })

  let output = '', reason = null
  const stopChild = why => {
    if (reason) return
    reason = why
    try { child.kill('SIGTERM') } catch { /* already exited */ }
    setTimeout(() => { try { child.kill('SIGKILL') } catch { /* ignore */ } }, 1500).unref()
  }

  const onChunk = chunk => {
    output = (output + chunk.toString('utf8')).slice(-8192)
    if (current.trang_thai === 'khoi-tao') {
      const code = extractDeviceCode(output)
      if (code) publish({ trang_thai: 'cho', ma: code, url: DEVICE_URL })
    }
  }
  child.stdout?.on('data', onChunk)
  child.stderr?.on('data', onChunk)

  const expireTimer = setTimeout(() => stopChild('expired'), Math.max(200, expiresAt - Date.now()))
  const cancelPoll = setInterval(() => { if (!wanted()) stopChild('cancelled') }, 150)
  for (const sig of ['SIGTERM', 'SIGINT']) process.on(sig, () => stopChild('cancelled'))

  const exit = await new Promise(resolveExit => {
    child.on('error', error => resolveExit({ code: null, error }))
    child.on('close', code => resolveExit({ code, error: null }))
  })
  clearTimeout(expireTimer)
  clearInterval(cancelPoll)

  if (reason === 'cancelled' || !wanted()) {
    publish({ trang_thai: 'huy', ma: null, url: null, ket_thuc: Date.now(), loi: 'Đã hủy kết nối GitHub.' })
    cleanup()
    return
  }
  if (reason === 'expired' || Date.now() >= expiresAt) {
    cleanup()
    publish({ trang_thai: 'loi', ma: null, url: null, ket_thuc: Date.now(), loi: 'Mã xác nhận đã hết hạn. Bấm Kết nối GitHub để tạo mã mới.' })
    return
  }
  if (exit.error || exit.code !== 0) {
    cleanup()
    publish({ trang_thai: 'loi', ma: null, url: null, ket_thuc: Date.now(), loi: classifyFailure(output, exit.error?.code) })
    return
  }

  try {
    const finished = await finishOAuthStage(home, stageDir, { wanted })
    if (finished.huy) return cleanup()
    if (!finished.ok) {
      cleanup()
      publish({ trang_thai: 'loi', ma: null, url: null, ket_thuc: Date.now(), loi: finished.loi })
      return
    }
    rmSync(cancelFile, { force: true })
    if (teamFile) try {
      const { openTeam } = await import('./team.mjs'), team = openTeam(teamFile)
      // Another key: what the old one was refused says nothing about it, and its first failure is told again.
      try { for (const name of [finished.id, ...finished.du_an_ghi]) team.connectionWorks('github:' + name) } finally { team.close() }
    } catch { /* the account is connected all the same; an old error goes away with the next success */ }
    publish({
      trang_thai: 'xong',
      ma: null,
      url: null,
      ket_thuc: Date.now(),
      ten: finished.ten,
      id_nguoi: finished.id,
      du_an_ghi: finished.du_an_ghi,
      ghi_chu: finished.ghi_chu,
      loi: null,
    })
  } catch (error) {
    cleanup()
    publish({ trang_thai: 'loi', ma: null, url: null, ket_thuc: Date.now(), loi: scrubSecret(error.message || 'Không lưu được tài khoản GitHub.') })
  }
}

await main()
