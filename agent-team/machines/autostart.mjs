// Starts the program of this machine by itself: when the computer starts on Linux, when the user signs in on Windows and macOS.
import { execFileSync } from 'node:child_process'
import { mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'

const NAME = 'agent-team-may'
const xml = text => text.replace(/[&<>"']/g, sign => `&#${sign.charCodeAt(0)};`)
const quoted = text => '"' + text.replace(/["\\$`%]/g, sign => sign === '%' ? '%%' : '\\' + sign) + '"'

/** What to write and what to run for one system, so that it can be read before anything is changed. */
export function plan(he, { node, worker, home = homedir(), uid = '' }) {
  if (he === 'linux') {
    const file = join(home, '.config', 'systemd', 'user', NAME + '.service')
    return { file, text: `[Unit]\nDescription=Agent team worker machine\nAfter=network-online.target\n\n[Service]\nExecStart=${quoted(node)} ${quoted(worker)} chay\nRestart=on-failure\nRestartSec=10\n\n[Install]\nWantedBy=default.target\n`,
      on: [['systemctl', '--user', 'daemon-reload'], ['systemctl', '--user', 'enable', '--now', NAME], ['loginctl', 'enable-linger']], off: [['systemctl', '--user', 'disable', '--now', NAME]] }
  }
  if (he === 'macos') {
    const file = join(home, 'Library', 'LaunchAgents', NAME + '.plist')
    return { file, text: `<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>\n<key>Label</key><string>${NAME}</string>\n<key>ProgramArguments</key><array><string>${xml(node)}</string><string>${xml(worker)}</string><string>chay</string></array>\n<key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>\n<key>RunAtLoad</key><true/>\n<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>\n</dict></plist>\n`,
      on: [['launchctl', 'bootstrap', 'gui/' + uid, file]], off: [['launchctl', 'bootout', `gui/${uid}/${NAME}`]] }
  }
  // Without a window. The task scheduler would ask for the rights of an administrator.
  const file = join(home, 'AppData', 'Roaming', 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup', NAME + '.vbs')
  return { file, text: `CreateObject("WScript.Shell").Run """${node}"" ""${worker}"" chay", 0, False\r\n`, utf16: true, on: [['wscript.exe', file]], off: [] }
}

const run = ([file, ...args]) => execFileSync(file, args, { stdio: ['ignore', 'ignore', 'pipe'], windowsHide: true })
export function turnOn(he, given) {
  const { file, text, utf16, on, off } = plan(he, given)
  mkdirSync(dirname(file), { recursive: true })
  writeFileSync(file, utf16 ? Buffer.from('\ufeff' + text, 'utf16le') : text) // Windows reads names with accents only like this
  if (he === 'macos') try { run(off[0]) } catch { /* it was not on */ }
  for (const command of on) run(command)
}
export function turnOff(he, given) {
  const { file, off } = plan(he, given)
  for (const command of off) try { run(command) } catch { /* it was not on */ }
  rmSync(file, { force: true })
}
