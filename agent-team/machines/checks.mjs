// What a machine looks at before it says that it can work. `dat`: true, false, or null when this system does not tell.
import { execFile } from 'node:child_process'
import { existsSync, mkdtempSync, readdirSync, rmSync, statSync } from 'node:fs'
import { statfs } from 'node:fs/promises'
import { homedir, hostname, platform, release, tmpdir, type, userInfo } from 'node:os'
import { delimiter, join } from 'node:path'

const DISK = 10 // GB
const WIN = process.platform === 'win32'
export const system = (name = platform()) => ({ win32: 'windows', darwin: 'macos' })[name] ?? name
/** Runs a program without a shell. Never throws: { ok, out }. */
export const run = (file, args, { timeout = 30000, env } = {}) => new Promise(done => execFile(file, args, { timeout, windowsHide: true, env: { ...process.env, ...env } }, (error, stdout, stderr) => done({ ok: !error, out: `${stdout}\n${stderr}`.trim() })))

/** Where the tools of the guide are. What is not there is looked for in PATH. */
export function tools(home) {
  const modules = join(home, 'tools', 'node_modules'), playwright = join(modules, 'playwright', 'cli.js')
  const inPath = names => (process.env.PATH || '').split(delimiter).flatMap(folder => names.map(name => join(folder, name))).find(file => existsSync(file) && statSync(file).isFile())
  // The package of Codex starts a program of its own for each system. On Windows only that one can be started without a shell.
  const native = (folder = modules, deep = 0) => {
    for (const entry of existsSync(folder) && deep < 9 ? readdirSync(folder, { withFileTypes: true }) : []) {
      const full = join(folder, entry.name)
      if (entry.isFile() && entry.name === (WIN ? 'codex.exe' : 'codex')) return full
      if (entry.isDirectory() && (deep > 1 || ['@openai', '.bin'].includes(entry.name) || /^codex/.test(entry.name))) { const found = native(full, deep + 1); if (found) return found }
    }
  }
  return {
    codex: process.env.AGENT_TEAM_CODEX || native(join(modules, '@openai'), 1) || inPath(WIN ? ['codex.exe'] : ['codex']) || '',
    playwright: process.env.GD2_PLAYWRIGHT_CLI || (existsSync(playwright) ? playwright : ''),
    browsers: process.env.PLAYWRIGHT_BROWSERS_PATH || join(home, 'browsers'),
    codexHome: process.env.CODEX_HOME || join(homedir(), '.codex'),
  }
}

export const sleepOff = {
  // The words are translated, the numbers are not. The last two are: on power, on battery.
  windows: out => { const found = [...out.matchAll(/0x([0-9a-f]{8})/gi)].map(match => parseInt(match[1], 16)); return found.length < 2 ? null : found.at(-2) === 0 },
  macos: out => { const found = /^\s*sleep\s+(\d+)/m.exec(out); return found ? found[1] === '0' : null },
  linux: out => /^masked/m.test(out) ? true : null, // without a desktop it does not sleep either, but nothing says so
}
async function sleeping(he) {
  const command = { windows: ['powercfg', ['/query', 'SCHEME_CURRENT', 'SUB_SLEEP', 'STANDBYIDLE']], macos: ['pmset', ['-g']], linux: ['systemctl', ['is-enabled', 'sleep.target']] }[he]
  return command ? sleepOff[he]((await run(...command)).out) : null
}
/** Rights over the whole computer: not for something an Agent runs in. */
const powerful = async he => he === 'windows' ? /S-1-16-(?:12288|16384)\b/.test((await run(join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'whoami.exe'), ['/groups'])).out) : process.getuid() === 0

async function browser({ playwright, browsers }) {
  if (!playwright) return { dat: false, ghi_chu: 'Chưa có Playwright.' }
  const dir = mkdtempSync(join(tmpdir(), 'kiem-may-')), picture = join(dir, 'a.png')
  try {
    const { ok, out } = await run(process.execPath, [playwright, 'screenshot', '--browser', 'chromium', 'data:text/html,<h1>ok</h1>', picture], { timeout: 60000, env: { PLAYWRIGHT_BROWSERS_PATH: browsers } })
    return ok && existsSync(picture) ? { dat: true, ghi_chu: 'Trình duyệt chụp được ảnh.' } : { dat: false, ghi_chu: 'Trình duyệt không chạy: ' + (out.split('\n').find(line => /error|exist|install/i.test(line)) || 'không rõ lý do').slice(0, 160) }
  } finally { rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }) }
}

/** { that, kiem }: what this machine is, and each condition. `gate`: true when it has just answered. */
export async function look(home, { gate = null } = {}) {
  const he = system(), found = tools(home)
  const [disk, sleep, power, git, shot, login, orca] = await Promise.all([
    statfs(home).then(info => Math.floor(info.bavail * info.bsize / 1e9), () => null), sleeping(he), powerful(he), run(process.env.MICROBIG_GIT || 'git', ['--version']), browser(found),
    found.codex ? run(found.codex, ['login', 'status'], { env: { CODEX_HOME: found.codexHome } }) : null,
    run(WIN ? join(process.env.LOCALAPPDATA || '', 'Programs', 'orca', 'resources', 'bin', 'orca.exe') : he === 'linux' ? 'orca-ide' : 'orca', ['--version'], { timeout: 15000 }),
  ])
  const orcaVersion = orca.ok ? orca.out.split('\n')[0].slice(0, 40) : ''
  return {
    that: { ten_may: hostname(), he, he_dieu_hanh: `${type()} ${release()}`, tai_khoan: userInfo().username, dia_con: disk, orca: orcaVersion, ai: login?.ok ? 'Codex' : '' },
    kiem: [
      { ma: 'dia', ten: 'Ổ đĩa', bat_buoc: true, dat: disk === null ? null : disk >= DISK, ghi_chu: disk === null ? 'Không đọc được.' : `Còn trống ${disk} GB, cần ít nhất ${DISK} GB.` },
      { ma: 'ngu', ten: 'Không tự ngủ', bat_buoc: false, dat: sleep, ghi_chu: sleep === null ? 'Hệ điều hành không cho biết. Bạn tự xem trong cài đặt nguồn.' : sleep ? 'Đã tắt chế độ ngủ.' : 'Máy còn tự ngủ, việc sẽ bị ngắt.' },
      { ma: 'mang', ten: 'Mạng tới cổng máy', bat_buoc: true, dat: gate, ghi_chu: gate ? 'Đã nối được.' : 'Chưa nối được cổng máy. Kiểm tra Tailscale.' },
      { ma: 'tai-khoan', ten: 'Tài khoản cho agent', bat_buoc: true, dat: !power, ghi_chu: power ? 'Đang chạy bằng quyền quản trị. Dùng tài khoản thường, riêng cho agent.' : 'Tài khoản thường. Bạn tự kiểm tra tài khoản này không có dữ liệu cá nhân.' },
      { ma: 'orca', ten: 'Orca', bat_buoc: false, dat: orca.ok, ghi_chu: orca.ok ? orcaVersion : 'Chưa thấy Orca. Máy vẫn nhận việc được, nhưng bạn không xem được máy này trong Orca.' },
      { ma: 'git', ten: 'Git', bat_buoc: true, dat: git.ok, ghi_chu: git.ok ? git.out.split('\n')[0].slice(0, 80) : 'Chưa có Git.' },
      { ma: 'trinh-duyet', ten: 'Trình duyệt chụp ảnh', bat_buoc: true, ...shot },
      { ma: 'ai', ten: 'Đăng nhập AI', bat_buoc: true, dat: Boolean(login?.ok), ghi_chu: !login ? 'Chưa có Codex.' : login.ok ? 'Codex đã đăng nhập.' : 'Codex chưa đăng nhập trên máy này.' },
    ],
  }
}
