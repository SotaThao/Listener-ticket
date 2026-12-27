// Supervisor for the five-bot system: `node run.mjs <settings.json> tat-ca`.
// Owns all network-facing Admin actions (GitHub, Telegram, project GitHub inspect) and manages one child process per bot.
import { spawn as defaultSpawn } from 'node:child_process'
import { createHash, randomBytes } from 'node:crypto'
import { chmodSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { fileURLToPath } from 'node:url'
import { assertSafePath, checkAccount, inspectGitHubRepo, saveToken, startLogin, writeJsonAtomic } from '../core/github-auth.mjs'
import { cleanOldResultFiles, recordRecentResult, removeRequestSecret, reqDir, secretDir, takeRequestSecret, writeSupervisorStatus } from '../core/requests.mjs'
import { CONN_NAME_RE, readOwnerSettings, readServerSettings, scrubAllSecrets, settingsOf, updateOwnerSettings, writeConnectionToken } from '../core/settings.mjs'
import { openTeam } from '../core/team.mjs'
import { cleanUp, forgetConnection, keyFile, readLogin, REAL, writeLogin } from '../core/telegram-user.mjs'
import { Refused } from '../step-journal/note.mjs'
import { inspectTelegramBot, telegramCall } from './channels/telegram-bot.mjs'
import { askGate } from './channels/telegram-user.mjs'

const RUN_SCRIPT = fileURLToPath(new URL('./run.mjs', import.meta.url))
const BASE_BOTS = ['listener', 'ba', 'dev', 'qa', 'giao', 'dieu-phoi']
const GATE = 'telegram' // only there while a real Telegram account is connected or logs in
const INITIAL_BACKOFF_MS = 5000
const MAX_BACKOFF_MS = 5 * 60 * 1000
const STEADY_MS = 10 * 60 * 1000
const HEARTBEAT_MS = 3000
const WATCH_MS = 1000
const POLL_REQ_MS = 200
const MAX_ERROR_LEN = 300
const isPosix = () => process.platform !== 'win32'

function lockPathOf(home) {
  const file = join(home, 'bo-chay.khoa')
  assertSafePath(home, file)
  return file
}

/** One supervisor for each `home`. The system itself holds this lock and lets go of it when the process ends in any way, so
 *  nothing is left behind by a crash or a power cut. A process number in a file would: after a restart of the machine it may
 *  belong to another program, and the supervisor would never start again. */
export function acquireLock(home) {
  mkdirSync(home, { recursive: true, mode: 0o700 })
  if (isPosix()) chmodSync(home, 0o700)
  const db = new DatabaseSync(lockPathOf(home), { timeout: 0 })
  try { db.exec('BEGIN EXCLUSIVE') } catch (error) {
    db.close()
    if (error.errcode === 5) throw new Refused('running', `Bộ chạy cho thư mục "${home}" đang chạy.`) // SQLITE_BUSY
    throw error
  }
  return { release() { try { db.close() } catch { /* closed before */ } } }
}

function sha256(text) {
  return createHash('sha256').update(text).digest('hex')
}

function fileHash(path) {
  try {
    if (!path || !existsSync(path)) return 'MISSING'
    return sha256(readFileSync(path))
  } catch {
    return 'ERR'
  }
}

function fingerprintsOf(settings) {
  const ketNoiEntries = Object.entries(settings.ket_noi || {})
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, cfg]) => [name, cfg?.loai, cfg?.khoa, fileHash(cfg?.khoa)]) // not when it was checked: that restarts nobody
  return {
    ket_noi: sha256(JSON.stringify(ketNoiEntries)),
    bao_cao: sha256(JSON.stringify(settings.bao_cao ?? null)),
    bot_orca: sha256(JSON.stringify(settings.bot_orca ?? null)),
    nhat_ky: sha256(JSON.stringify(settings.nhat_ky || {})),
  }
}

function modelsReady(modelsFile) {
  if (!modelsFile || !existsSync(modelsFile)) return false
  try {
    const data = JSON.parse(readFileSync(modelsFile, 'utf8'))
    return Boolean(data && typeof data === 'object' && Object.keys(data).length > 0)
  } catch {
    return false
  }
}

function routeRepos(routesFile) {
  if (!routesFile || !existsSync(routesFile)) return []
  try {
    const data = JSON.parse(readFileSync(routesFile, 'utf8'))
    return (data?.projects || [])
      .filter(p => p?.mode === 'live' && typeof p.repo === 'string' && typeof p.token === 'string' && p.token.trim())
      .map(p => p.repo)
  } catch {
    return []
  }
}

function tokenBotId(path) {
  try {
    if (!path || !existsSync(path)) return null
    const raw = readFileSync(path, 'utf8').trim()
    const match = /^(\d{5,15}):/.exec(raw)
    return match ? Number(match[1]) : null
  } catch { return null }
}

/** Only these say that the token itself is wrong. A limit or a fault of Telegram must not make a good one look broken. */
const badToken = error => [401, 404].includes(error.status)

function privacyGuide(username) {
  const who = username ? '@' + username : 'bot'
  return `Chế độ riêng tư (Privacy) của ${who} đang bật nên bot chỉ đọc được tin nhắc tên nó trong nhóm. Mở @BotFather, gửi /setprivacy, chọn ${who}, chọn Disable, rồi xóa và thêm lại bot vào nhóm.`
}

/** A login sends several secrets at once, as JSON. */
function secretsIn(secret) {
  try { return [secret, ...Object.values(JSON.parse(secret)).map(String)] } catch { return secret ? [secret] : [] }
}

function shortError(text, secrets = []) {
  const clean = scrubAllSecrets(String(text ?? ''), secrets)
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter(Boolean)
    .at(-1) || ''
  return clean.length > MAX_ERROR_LEN ? clean.slice(0, MAX_ERROR_LEN - 1) + '…' : clean || null
}

/**
 * Start the supervisor programmatically. Returns a controller `{ home, session, bots, status, restartBot, close }`.
 * Options allow tests to inject fast backoff/heartbeat timings, custom spawner, or extra request handlers.
 */
export async function startSupervisor(settingsFile, {
  spawn = defaultSpawn,
  initialBackoffMs = INITIAL_BACKOFF_MS,
  maxBackoffMs = MAX_BACKOFF_MS,
  steadyMs = STEADY_MS,
  heartbeatMs = HEARTBEAT_MS,
  watchMs = WATCH_MS,
  pollReqMs = POLL_REQ_MS,
  stopGraceMs = 3000,
  extraHandlers = {},
  log = console.error,
} = {}) {
  const server = readServerSettings(settingsFile)
  const home = server.home
  const lock = acquireLock(home)
  let team = null
  try {
    const dbFile = join(home, 'team.sqlite')
    team = openTeam(dbFile)
    const session = randomBytes(12).toString('hex')
    const startedAt = Date.now()
    let currentSettings
    try {
      currentSettings = settingsOf(settingsFile)
    } catch (error) {
      log(`[bo-chay] Tệp cai-dat.json bị lỗi khi khởi động: ${error.message}`)
      currentSettings = { ...server }
    }
    let lastFingerprints = fingerprintsOf(currentSettings)

    const bots = [...BASE_BOTS, ...(server.cong_may ? ['cong-may'] : [])]
    const newState = () => ({
      child: null,
      trang_thai: 'dang-khoi-dong',
      tu: null,
      so_lan_chay_lai: 0,
      loi_lien_tiep: 0,
      loi_gan_nhat: null,
      cho_den: null,
      stderrBuf: '',
      timer: null,
      steadyTimer: null,
      stopping: false,
      exitWaiters: [],
    })
    const states = new Map(bots.map(bot => [bot, newState()]))

    let shuttingDown = false
    const inFlightReqs = new Set()

    const snapshotStatus = () => ({
      phien: session,
      pid: process.pid,
      nhip: Date.now(),
      bat_dau: startedAt,
      cong_may: Boolean(server.cong_may),
      co_models: modelsReady(server.models),
      routes_du_an: routeRepos(server.routes),
      bot: Object.fromEntries(bots.map(bot => {
        const s = states.get(bot)
        return [bot, {
          trang_thai: s.trang_thai,
          tu: s.tu,
          so_lan_chay_lai: s.so_lan_chay_lai,
          loi_gan_nhat: s.loi_gan_nhat,
          cho_den: s.cho_den,
        }]
      })),
    })

    const publishStatus = () => {
      try { writeSupervisorStatus(home, snapshotStatus()) } catch (error) { log(`[bo-chay] Không ghi được trạng thái: ${error.message}`) }
    }

    // Discard any requests and secret files left over from before this supervisor started.
    const cleanupStaleRequests = () => {
      const dir = reqDir(home)
      if (!existsSync(dir)) return
      for (const name of readdirSync(dir)) {
        const match = /^(?:yc|dang)-([0-9a-f]{16,32})\.json$/.exec(name)
        if (!match) continue
        const file = join(dir, name)
        try {
          const req = JSON.parse(readFileSync(file, 'utf8'))
          if (req?.tep_bi_mat) removeRequestSecret(home, req.tep_bi_mat)
        } catch { /* ignore */ }
        rmSync(file, { force: true })
        try {
          writeJsonAtomic(home, join(dir, `kq-${match[1]}.json`), {
            ok: false,
            code: 'restarted',
            message: 'Bộ chạy vừa khởi động lại, yêu cầu trước đó không được chạy muộn.',
          })
        } catch { /* ignore */ }
      }
      const sDir = secretDir(home)
      if (existsSync(sDir)) {
        for (const name of readdirSync(sDir)) {
          try { rmSync(join(sDir, name), { force: true }) } catch { /* ignore */ }
        }
      }
    }

    const startBot = bot => {
      if (shuttingDown) return
      const s = states.get(bot)
      if (!s || s.child) return
      if (s.timer) { clearTimeout(s.timer); s.timer = null }
      s.stopping = false
      s.cho_den = null
      s.stderrBuf = ''
      const child = spawn(process.execPath, [RUN_SCRIPT, settingsFile, bot], {
        stdio: ['ignore', 'pipe', 'pipe', 'ipc'],
        windowsHide: true,
        env: { ...process.env, AGENT_TEAM_SUPERVISED: '1' },
      })
      s.child = child
      s.trang_thai = 'dang-chay'
      s.tu = Date.now()
      s.steadyTimer = setTimeout(() => {
        if (s.child === child) s.loi_lien_tiep = 0
      }, steadyMs)
      s.steadyTimer.unref?.()

      child.stderr?.on('data', chunk => {
        s.stderrBuf = (s.stderrBuf + chunk).slice(-4096)
        const latest = shortError(s.stderrBuf)
        if (latest) s.loi_gan_nhat = latest
      })
      // What a bot says goes on to the log of the service, whole lines and without secrets.
      for (const stream of [child.stdout, child.stderr]) {
        if (!stream) continue
        let rest = ''
        const tell = text => { if (text.trim()) log(scrubAllSecrets(text)) }
        stream.setEncoding('utf8')
        stream.on('data', chunk => {
          const lines = (rest + chunk).split(/\r?\n/)
          rest = lines.pop().slice(-4096)
          lines.forEach(tell)
        })
        stream.on('end', () => tell(rest))
      }

      const onFinished = (code, signal, spawnError) => {
        if (s.child !== child) return
        s.child = null
        if (s.steadyTimer) { clearTimeout(s.steadyTimer); s.steadyTimer = null }
        const waiters = s.exitWaiters.splice(0)
        for (const resolve of waiters) resolve()
        if (bot === GATE) writeLogin(home, null) // its half of a login is gone with it

        if (shuttingDown || s.stopping) {
          s.trang_thai = 'dung'
          s.tu = null
          publishStatus()
          return
        }
        const reason = spawnError
          ? shortError(spawnError.message)
          : shortError(s.stderrBuf) || (signal ? `Dừng do tín hiệu ${signal}` : `Thoát với mã ${code ?? 1}`)
        s.loi_gan_nhat = reason
        s.tu = null
        const delay = Math.min(maxBackoffMs, initialBackoffMs * (2 ** Math.min(s.loi_lien_tiep, 10)))
        s.loi_lien_tiep++
        s.so_lan_chay_lai++
        s.trang_thai = 'cho-chay-lai'
        s.cho_den = Date.now() + delay
        publishStatus()
        s.timer = setTimeout(() => {
          s.timer = null
          startBot(bot)
        }, delay)
        s.timer.unref?.()
      }

      child.on('error', err => onFinished(null, null, err))
      child.on('exit', (code, signal) => onFinished(code, signal, null))
      publishStatus()
    }

    const stopBot = async bot => {
      const s = states.get(bot)
      if (!s) return
      if (s.timer) { clearTimeout(s.timer); s.timer = null }
      if (s.steadyTimer) { clearTimeout(s.steadyTimer); s.steadyTimer = null }
      s.cho_den = null
      const child = s.child
      if (!child) {
        s.trang_thai = 'dung'
        s.tu = null
        publishStatus()
        return
      }
      s.stopping = true
      s.trang_thai = 'dang-dung'
      publishStatus()
      const exited = new Promise(resolve => s.exitWaiters.push(resolve))
      let sentIpc = false
      if (child.connected) {
        try {
          child.send({ lenh: 'dung' })
          sentIpc = true
        } catch { /* channel closed */ }
      }
      if (!sentIpc) {
        try { child.kill('SIGTERM') } catch { /* already gone */ }
      }
      const killTimer = setTimeout(() => {
        if (s.child !== child) return
        try { child.kill('SIGTERM') } catch { /* ignore */ }
      }, sentIpc ? Math.min(stopGraceMs, 2000) : 100)
      const hardTimer = setTimeout(() => {
        if (s.child !== child) return
        try { child.kill('SIGKILL') } catch { /* ignore */ }
      }, stopGraceMs + 1500)
      killTimer.unref?.()
      hardTimer.unref?.()
      await exited
      clearTimeout(killTimer)
      clearTimeout(hardTimer)
    }

    const restartBot = async bot => {
      const s = states.get(bot)
      if (!s) throw new Refused('data', `Không có bot "${bot}".`)
      await stopBot(bot)
      s.loi_lien_tiep = 0
      s.loi_gan_nhat = null
      s.cho_den = null
      if (!shuttingDown) startBot(bot)
    }

    const restartMany = async list => {
      const unique = [...new Set(list)].filter(b => states.has(b))
      await Promise.all(unique.map(restartBot))
    }

    let gateUsers = 0, gateTurn = Promise.resolve()
    /** Start or stop the gate, one change after the other. */
    const syncGate = () => {
      gateTurn = gateTurn.then(async () => {
        const wanted = gateUsers > 0 || Boolean(readLogin(home)) || Object.values(currentSettings.ket_noi || {}).some(entry => entry?.loai === REAL)
        if (shuttingDown || wanted === states.has(GATE)) return
        if (wanted) {
          states.set(GATE, newState())
          bots.push(GATE)
          startBot(GATE)
        } else {
          await stopBot(GATE)
          states.delete(GATE)
          bots.splice(bots.indexOf(GATE), 1)
          publishStatus()
        }
      }).catch(error => log(`[bo-chay] ${error.message}`))
      return gateTurn
    }
    /** One question to the gate, which is there until the answer has come. */
    const gate = async (request, options) => {
      gateUsers++
      try {
        await syncGate()
        return await askGate(home, request, options)
      } catch (error) {
        throw Object.assign(new Refused(error.ma || (error.network ? 'network' : 'telegram'), error.message), { again: error.con })
      } finally { gateUsers-- }
    }

    /** One step of a login. What the page needs to show it again after a reload is in a file, without anything secret. */
    const loginStep = async (phien, request) => {
      const step = readLogin(home)
      if (!step || typeof phien !== 'string' || step.phien !== phien) throw new Refused('expired', 'Lượt đăng nhập này đã hết hạn hoặc đã hủy. Hãy bắt đầu lại.')
      try {
        const answer = await gate({ ...request, phien })
        if (answer.buoc === 'xong') return await keepAccount(step, answer.tai_khoan)
        writeLogin(home, { ...step, buoc: answer.buoc, loi: null })
        return { ten: step.ten, phien, buoc: answer.buoc, het_han: step.het_han }
      } catch (error) {
        writeLogin(home, error.again ? { ...step, loi: error.message } : null)
        throw error
      }
    }
    /** The account is logged in. The same rules as for a bot: never connected twice, and a name stays with its account. */
    const keepAccount = async ({ phien, ten }, account) => {
      const who = account.username ? '@' + account.username : account.ten || 'này'
      try {
        const connections = settingsOf(settingsFile).ket_noi || {}
        const other = Object.entries(connections).find(([name, entry]) => name !== ten && entry?.bot_id === account.id)
        if (other) throw new Refused('telegram', `Tài khoản ${who} đã được kết nối dưới tên "${other[0]}". Một tài khoản không thể kết nối hai lần.`)
        const before = team.botOf(ten) ?? connections[ten]?.bot_id
        if (before && before !== account.id) throw new Refused('telegram', `Tên "${ten}" đã dùng cho một tài khoản hoặc bot khác. Hãy kết nối ${who} với tên mới, rồi gán lại kênh.`)
      } catch (error) {
        await gate({ lenh: 'huy', phien }).catch(() => {})
        throw error
      }
      await gate({ lenh: 'giu-lai', phien })
      try {
        team.rememberBot(ten, account.id)
        updateOwnerSettings(home, data => ({ ...data, ket_noi: { ...data.ket_noi, [ten]: { loai: REAL, khoa: keyFile(home, ten), bot_id: account.id, ten_bot: account.username, ten_hien: account.ten, so_cuoi: account.so_cuoi, kiem_luc: Date.now() } } }))
      } catch (error) {
        await gate({ lenh: 'go', ten }).catch(() => {})
        throw error
      }
      writeLogin(home, null)
      team.connectionWorks(ten)
      return { ten, buoc: 'xong', ten_bot: account.username, ten_hien: account.ten }
    }

    let checkingConfig = false
    const checkConfigChanges = async () => {
      if (shuttingDown || checkingConfig) return
      checkingConfig = true
      try {
        let nextSettings
        try {
          nextSettings = settingsOf(settingsFile)
        } catch (error) {
          log(`[bo-chay] Tệp cai-dat.json không hợp lệ: ${error.message}`)
          return
        }
        const nextFp = fingerprintsOf(nextSettings)
        const toRestart = []
        if (nextFp.ket_noi !== lastFingerprints.ket_noi) toRestart.push('listener', 'dieu-phoi')
        if (nextFp.bao_cao !== lastFingerprints.bao_cao) toRestart.push('dieu-phoi')
        if (nextFp.bot_orca !== lastFingerprints.bot_orca) toRestart.push('dieu-phoi')
        if (nextFp.nhat_ky !== lastFingerprints.nhat_ky) {
          toRestart.push('dev')
          if (states.has('cong-may')) toRestart.push('cong-may')
        }
        lastFingerprints = nextFp
        currentSettings = nextSettings
        await syncGate()
        if (toRestart.length) await restartMany(toRestart)
      } finally {
        checkingConfig = false
      }
    }

    const handlers = {
      'gh-bat-dau': async () => startLogin(home, { team: dbFile }),
      'gh-khoa': async (_data, secret) => {
        const saved = await saveToken(home, secret)
        for (const ma of saved.du_an_ghi) team.connectionWorks('github:' + ma)
        return saved
      },
      'gh-kiem': async ({ id }) => {
        const checked = await checkAccount(home, id)
        if (checked.mang) throw new Refused('network', checked.loi)
        if (checked.doi) throw new Refused('behind', 'Tài khoản vừa được gỡ, kết nối lại hoặc kiểm bởi lượt khác. Tải lại trang để xem kết quả mới.')
        if (checked.trang_thai === 'ok') {
          team.connectionWorks('github:' + checked.id)
          for (const ma of checked.du_an_ghi || []) team.connectionWorks('github:' + ma)
        }
        return checked
      },
      'he-chay-lai': async ({ bot }) => {
        if (bot === 'tat-ca') {
          await restartMany(bots)
          return { bot: 'tat-ca', da_chay_lai: true }
        }
        if (typeof bot !== 'string' || !states.has(bot)) {
          throw new Refused('data', 'Không có bot này trong bộ chạy.')
        }
        await restartBot(bot)
        return { bot, da_chay_lai: true }
      },
      'ket-noi-them': async ({ ten }, secret) => {
        if (typeof ten !== 'string' || !CONN_NAME_RE.test(ten)) {
          throw new Refused('data', 'Tên kết nối chỉ gồm chữ thường, số và dấu gạch ngang, bắt đầu bằng chữ cái (tối đa 31 ký tự).')
        }
        if (!secret) throw new Refused('data', 'Thiếu token Telegram.')
        // Fail fast if Owner settings file is corrupt before touching anything.
        const ownerBefore = readOwnerSettings(home).data
        let info
        try {
          info = await inspectTelegramBot(secret)
        } catch (error) {
          if (!badToken(error)) throw new Refused('network', 'Telegram chưa trả lời được. Kiểm tra mạng trên máy chủ rồi thử lại sau ít phút.')
          throw new Refused('telegram', 'Token Telegram không đúng hoặc đã bị thu hồi.')
        }
        if (info.webhook_url) {
          throw new Refused('telegram', `Bot @${info.username || info.id} đang bật webhook, tức là đang được hệ thống khác dùng. Hãy gỡ webhook hoặc tạo bot riêng ở @BotFather.`)
        }
        const activeConnections = ( () => { try { return settingsOf(settingsFile).ket_noi || {} } catch { return ownerBefore.ket_noi || {} } })()
        for (const [otherName, otherCfg] of Object.entries(activeConnections)) {
          if (otherName === ten) continue
          const otherId = otherCfg?.bot_id ?? tokenBotId(otherCfg?.khoa)
          if (otherId && otherId === info.id) {
            throw new Refused('telegram', `Bot @${info.username || info.id} đã được kết nối dưới tên "${otherName}". Một bot không thể kết nối hai lần.`)
          }
        }
        // Places and messages are numbered by each bot for itself. Under the same name the new bot would go on from the numbers
        // of the old one, and what customers write would be taken for known and be lost.
        const before = team.botOf(ten) ?? activeConnections[ten]?.bot_id ?? tokenBotId(activeConnections[ten]?.khoa)
        if (before && before !== info.id) {
          throw new Refused('telegram', `Tên "${ten}" đã dùng cho một bot khác. Hãy thêm @${info.username || info.id} với tên mới, rồi gán lại kênh.`)
        }
        team.rememberBot(ten, info.id)
        const tokenFile = writeConnectionToken(home, ten, secret)
        const now = Date.now()
        updateOwnerSettings(home, data => ({
          ...data,
          ket_noi: {
            ...(data.ket_noi || {}),
            [ten]: {
              loai: 'telegram-bot',
              khoa: tokenFile,
              bot_id: info.id,
              ten_bot: info.username || '',
              quyen_doc_nhom: info.can_read_all_group_messages,
              kiem_luc: now,
            },
          },
        }))
        team.connectionWorks(ten)
        return {
          ten,
          bot_id: info.id,
          ten_bot: info.username || '',
          quyen_doc_nhom: info.can_read_all_group_messages,
          canh_bao_privacy: !info.can_read_all_group_messages,
          huong_dan_privacy: info.can_read_all_group_messages ? null : privacyGuide(info.username),
        }
      },
      'ket-noi-kiem': async ({ ten }) => {
        if (typeof ten !== 'string' || !CONN_NAME_RE.test(ten)) {
          throw new Refused('data', 'Tên kết nối không hợp lệ.')
        }
        const merged = (() => { try { return settingsOf(settingsFile) } catch { return currentSettings } })()
        const cfg = merged.ket_noi?.[ten]
        if (!cfg) throw new Refused('data', `Không tìm thấy kết nối "${ten}".`)
        if (cfg.loai === REAL) {
          let account
          try { account = await gate({ lenh: 'kiem', ten }) } catch (error) {
            if (error.code !== 'mat-phien') throw error
            team.connectionFailed(ten, error.message, true)
            return { ten, trang_thai: 'hong', loi: error.message }
          }
          team.connectionWorks(ten)
          updateOwnerSettings(home, data => data.ket_noi?.[ten] ? { ...data, ket_noi: { ...data.ket_noi, [ten]: { ...data.ket_noi[ten], ten_bot: account.username, ten_hien: account.ten, kiem_luc: Date.now() } } } : data)
          return { ten, trang_thai: 'ok', ten_bot: account.username, ten_hien: account.ten }
        }
        let token
        try {
          token = readFileSync(cfg.khoa, 'utf8').trim()
          if (!token) throw new Error('empty')
        } catch {
          const loi = 'Thiếu hoặc không đọc được tệp token của kết nối này.'
          team.connectionFailed(ten, loi, true)
          return { ten, trang_thai: 'hong', loi }
        }
        let info
        try {
          info = await inspectTelegramBot(token)
        } catch (error) {
          if (!badToken(error)) throw new Refused('network', 'Telegram chưa trả lời được. Kiểm tra mạng trên máy chủ rồi thử lại sau ít phút.')
          const loi = 'Token Telegram không đúng hoặc đã bị thu hồi.'
          team.connectionFailed(ten, loi, true)
          return { ten, trang_thai: 'hong', loi }
        }
        if (info.webhook_url) {
          const loi = `Bot @${info.username || info.id} đang bật webhook, tức là đang được hệ thống khác dùng.`
          team.connectionFailed(ten, loi, true)
          return { ten, trang_thai: 'hong', loi, co_webhook: true }
        }
        team.connectionWorks(ten)
        const now = Date.now()
        try {
          const ownerData = readOwnerSettings(home).data
          if (ownerData.ket_noi?.[ten]) {
            updateOwnerSettings(home, data => ({
              ...data,
              ket_noi: {
                ...data.ket_noi,
                [ten]: {
                  ...data.ket_noi[ten],
                  bot_id: info.id,
                  ten_bot: info.username || '',
                  quyen_doc_nhom: info.can_read_all_group_messages,
                  kiem_luc: now,
                },
              },
            }))
          }
        } catch { /* host-only or corrupt settings left untouched */ }
        return {
          ten,
          trang_thai: 'ok',
          bot_id: info.id,
          ten_bot: info.username || '',
          quyen_doc_nhom: info.can_read_all_group_messages,
          canh_bao_privacy: !info.can_read_all_group_messages,
          huong_dan_privacy: info.can_read_all_group_messages ? null : privacyGuide(info.username),
        }
      },
      'tk-them': async ({ ten }, secret) => {
        if (typeof ten !== 'string' || !CONN_NAME_RE.test(ten)) throw new Refused('data', 'Tên kết nối không hợp lệ.')
        const { api_id, api_hash, so } = JSON.parse(secret || '{}')
        const now = readOwnerSettings(home).data.ket_noi?.[ten]
        if (now && now.loai !== REAL) throw new Refused('data', `Tên "${ten}" đang dùng cho một bot. Hãy chọn tên khác.`)
        writeLogin(home, null)
        gateUsers++ // until the file says that a login is going on
        try {
          const { phien, het_han } = await gate({ lenh: 'dang-nhap', ten, api_id, api_hash, so })
          const step = { phien, ten, buoc: 'ma', so_cuoi: so.slice(-2), het_han, loi: null }
          writeLogin(home, step)
          return step
        } finally { gateUsers-- }
      },
      'tk-ma': async ({ phien }, secret) => loginStep(phien, { lenh: 'ma', ma: JSON.parse(secret || '{}').ma }),
      'tk-mat-khau': async ({ phien }, secret) => loginStep(phien, { lenh: 'mat-khau', mat_khau: JSON.parse(secret || '{}').mat_khau }),
      'tk-huy': async ({ phien }) => {
        if (readLogin(home)?.phien !== phien) return { da_huy: false }
        writeLogin(home, null)
        await gate({ lenh: 'huy', phien }, { reachMs: 3000 }).catch(() => {}) // it forgets the login by itself later
        return { da_huy: true }
      },
      'ket-noi-go': async ({ ten }) => {
        if (readOwnerSettings(home).data.ket_noi?.[ten]?.loai !== REAL) throw new Refused('data', 'Không tìm thấy tài khoản Telegram này.')
        // Logged out or not, the files go. Telegram may be out of reach, and the Owner does not want the account here any more.
        const out = await gate({ lenh: 'go', ten }, { reachMs: 8000, timeoutMs: 30000 }).catch(error => { log(`[bo-chay] ${error.message}`); return null })
        const wasReport = forgetConnection(home, team, ten)
        return { ten, da_go: true, tat_bao_cao: wasReport, da_dang_xuat: Boolean(out?.da_dang_xuat),
          huong_dan: out?.da_dang_xuat ? null : 'Chưa đăng xuất được khỏi Telegram. Tệp phiên đã xóa. Mở ứng dụng Telegram, vào Cài đặt, Thiết bị, rồi gỡ thiết bị của Agent system.' }
      },
      'kenh-quet': async ({ ten } = {}) => {
        const ownerData = readOwnerSettings(home).data
        const allReal = Object.entries(ownerData.ket_noi || {}).filter(([, cfg]) => cfg?.loai === REAL).map(([name]) => name)
        const targets = ten ? [ten] : allReal
        if (ten && !allReal.includes(ten)) throw new Refused('data', `Không tìm thấy tài khoản Telegram "${ten}".`)
        if (!targets.length) throw new Refused('data', 'Chưa có tài khoản Telegram thật nào để quét nhóm.')
        const assigned = new Set(team.channels().map(c => c.ma))
        const nhom = [], loi = []
        const now = Date.now()
        for (const connName of targets) {
          try {
            const res = await gate({ lenh: 'nhom', ten: connName }, { timeoutMs: 45000 })
            for (const item of res?.nhom || []) {
              const ma = `${connName}:${item.chat}`
              const da_gan = assigned.has(ma)
              if (!da_gan) team.recordUnassigned({ kenh: ma, ten: item.ten, loai: 'nhom', luc: now })
              nhom.push({ ma, ten: item.ten || ma, ket_noi: connName, da_gan })
            }
          } catch (error) {
            loi.push(`${connName}: ${error.message}`)
          }
        }
        if (!nhom.length && loi.length) throw new Refused('telegram', loi[0])
        nhom.sort((a, b) => Number(a.da_gan) - Number(b.da_gan) || a.ten.localeCompare(b.ten, 'vi'))
        return { nhom, loi }
      },
      'bao-cao-thu': async () => {
        const merged = (() => { try { return settingsOf(settingsFile) } catch { return currentSettings } })()
        const to = merged.bao_cao
        if (!to?.ket_noi || !to?.den) {
          throw new Refused('data', 'Chưa chọn nơi nhận báo cáo.')
        }
        const cfg = merged.ket_noi?.[to.ket_noi]
        if (!cfg) throw new Refused('data', `Không tìm thấy kết nối "${to.ket_noi}" cho báo cáo.`)
        const text = 'Tin thử từ Agent system. Nơi nhận báo cáo đang hoạt động.'
        if (cfg.loai === REAL) return { da_gui: true, ket_noi: to.ket_noi, den: to.den, ma_tin: (await gate({ lenh: 'gui', ten: to.ket_noi, den: to.den, noi_dung: text, tra_loi: null }, { timeoutMs: 300000 })).ma }
        let token
        try {
          token = readFileSync(cfg.khoa, 'utf8').trim()
          if (!token) throw new Error('empty')
        } catch {
          throw new Refused('telegram', 'Không đọc được tệp token của kết nối báo cáo.')
        }
        try {
          const sent = await telegramCall(token, 'sendMessage', {
            chat_id: Number(to.den),
            text,
            link_preview_options: { is_disabled: true },
          })
          return { da_gui: true, ket_noi: to.ket_noi, den: to.den, ma_tin: String(sent.message_id) }
        } catch (error) {
          if (error.network) throw new Refused('network', 'Không kết nối được tới Telegram để gửi tin thử.')
          throw new Refused('telegram', 'Không gửi được tin thử tới nơi nhận báo cáo. Kiểm tra lại bot và cuộc trò chuyện.')
        }
      },
      'du-an-doc': async ({ repo }) => inspectGitHubRepo(home, repo, { routesFile: server.routes }),
      ...extraHandlers,
    }

    const handleOneRequest = async (req, secret, claimFile) => {
      const dir = reqDir(home)
      const resFile = join(dir, `kq-${req.id}.json`)
      let reply
      try {
        if (req.phien !== session) {
          throw new Refused('restarted', 'Bộ chạy vừa khởi động lại, yêu cầu trước đó không được chạy muộn.')
        }
        if (!Object.hasOwn(handlers, req.action)) {
          throw new Refused('data', `Bộ chạy không hỗ trợ yêu cầu "${req.action}".`)
        }
        const ket_qua = await handlers[req.action](req.data || {}, secret, {
          home,
          settingsFile,
          settings: () => {
            try { return settingsOf(settingsFile) } catch { return currentSettings }
          },
          team,
          restartMany,
          checkConfigChanges,
        })
        reply = { ok: true, ket_qua: ket_qua ?? null }
      } catch (error) {
        const secrets = secretsIn(secret)
        reply = error instanceof Refused
          ? { ok: false, code: error.code, message: scrubAllSecrets(error.message, secrets) }
          : { ok: false, code: 'failed', message: scrubAllSecrets(error.message || 'Yêu cầu thất bại.', secrets) }
      } finally {
        rmSync(claimFile, { force: true })
      }
      try {
        writeJsonAtomic(home, resFile, reply)
        recordRecentResult(home, {
          id: req.id,
          action: req.action,
          ok: reply.ok,
          ...(reply.ok ? { ket_qua: reply.ket_qua } : { code: reply.code, message: reply.message }),
        })
      } catch (error) {
        log(`[bo-chay] Không ghi được kết quả yêu cầu ${req.id}: ${error.message}`)
      }
      // Refresh fingerprints if a request may have edited cai-dat.json or tokens.
      await checkConfigChanges()
    }

    const pollRequests = () => {
      if (shuttingDown) return
      const dir = reqDir(home)
      if (!existsSync(dir)) return
      let entries
      try { entries = readdirSync(dir) } catch { return }
      for (const name of entries) {
        const match = /^yc-([0-9a-f]{16,32})\.json$/.exec(name)
        if (!match) continue
        const src = join(dir, name)
        const claim = join(dir, `dang-${match[1]}.json`)
        try {
          renameSync(src, claim)
        } catch {
          continue // another turn or deleted
        }
        let req
        try {
          req = JSON.parse(readFileSync(claim, 'utf8'))
        } catch {
          rmSync(claim, { force: true })
          continue
        }
        let secret = null
        let secretError = null
        if (req.tep_bi_mat) {
          try {
            secret = takeRequestSecret(home, req.tep_bi_mat)
          } catch (error) {
            secretError = error
          }
        }
        const task = (async () => {
          if (secretError) {
            const resFile = join(dir, `kq-${match[1]}.json`)
            rmSync(claim, { force: true })
            writeJsonAtomic(home, resFile, { ok: false, code: secretError.code || 'data', message: secretError.message })
            return
          }
          await handleOneRequest(req, secret, claim)
        })().catch(error => log(`[bo-chay] ${error.message}`)).finally(() => inFlightReqs.delete(task))
        inFlightReqs.add(task)
      }
      cleanOldResultFiles(home)
    }

    cleanupStaleRequests()
    try { cleanUp(home) } catch (error) { log(`[bo-chay] ${error.message}`) }
    publishStatus()
    for (const bot of bots) startBot(bot)
    await syncGate()

    const hbTimer = setInterval(publishStatus, heartbeatMs)
    const watchTimer = setInterval(() => { checkConfigChanges().catch(error => log(`[bo-chay] ${error.message}`)) }, watchMs)
    const reqTimer = setInterval(pollRequests, pollReqMs)
    hbTimer.unref?.()
    watchTimer.unref?.()
    reqTimer.unref?.()

    const close = async () => {
      if (shuttingDown) return
      shuttingDown = true
      clearInterval(hbTimer)
      clearInterval(watchTimer)
      clearInterval(reqTimer)
      await gateTurn
      await Promise.all(bots.map(stopBot))
      if (inFlightReqs.size) await Promise.allSettled([...inFlightReqs])
      // Mark status stopped so Admin immediately knows the supervisor is down.
      try {
        writeSupervisorStatus(home, { ...snapshotStatus(), nhip: 0 })
      } catch { /* ignore */ }
      try { team?.close() } catch { /* ignore */ }
      lock.release()
    }

    return {
      home,
      session,
      bots,
      status: snapshotStatus,
      restartBot,
      checkConfigChanges,
      close,
    }
  } catch (error) {
    try { team?.close() } catch { /* ignore */ }
    lock.release()
    throw error
  }
}

/** CLI entry point for `node run.mjs <settings.json> tat-ca`. */
export async function runSupervisor(settingsFile) {
  let sup
  try {
    sup = await startSupervisor(settingsFile)
  } catch (error) {
    console.error(error instanceof Refused ? error.message : error.stack)
    process.exit(1)
  }
  console.log(`[bo-chay] Đang chạy ${sup.bots.length} tiến trình cho ${sup.home} (PID ${process.pid})`)
  let closing = false
  const shutdown = async () => {
    if (closing) return
    closing = true
    await sup.close()
    process.exit(0)
  }
  for (const signal of ['SIGTERM', 'SIGINT']) {
    process.on(signal, () => { void shutdown() })
  }
  // All bots may be waiting for their next try at once. Then only this keeps the program going.
  setInterval(() => {}, 1 << 30)
  await new Promise(() => {})
}
