// The commands of Orca, for a program. Orca runs on this computer and does the work; nothing here goes to another machine.
import { execFile } from 'node:child_process'
import { join } from 'node:path'

const WIN = process.platform === 'win32'
/** On Linux a bare `orca` is a screen reader. */
export const orcaBin = () => process.env.AGENT_TEAM_ORCA || (WIN ? join(process.env.LOCALAPPDATA || '', 'Programs', 'orca', 'resources', 'bin', 'orca.exe') : process.platform === 'linux' ? 'orca-ide' : 'orca')
/** The variables of a session of Orca make a command speak for that session. A program speaks for itself, or for `handle`. */
const clean = handle => ({ ...Object.fromEntries(Object.entries(process.env).filter(([name]) => !name.startsWith('ORCA_'))), ...(handle ? { ORCA_TERMINAL_HANDLE: handle } : {}) })

/** Runs one command and gives its result. The error carries the code of Orca, or `orca_missing` when there is no answer at all. */
export function orca(args, { handle, timeout = 60000, signal } = {}) {
  const bin = orcaBin(), script = /\.mjs$/.test(bin), given = [...args, ...(['account', 'status'].includes(args[0]) ? [] : ['--environment', 'local']), '--json']
  return new Promise((done, fail) => execFile(script ? process.execPath : bin, script ? [bin, ...given] : given, { timeout, signal, windowsHide: true, maxBuffer: 64 << 20, env: clean(handle) }, (error, stdout) => {
    let answer
    try { answer = JSON.parse(stdout) } catch { return fail(Object.assign(new Error('Orca không trả lời'), { code: 'orca_missing', reason: `Orca không trả lời lệnh "${args.slice(0, 2).join(' ')}".` })) }
    if (answer.ok) return done(answer.result)
    const { code = 'orca_error', message = '' } = answer.error || {}
    fail(Object.assign(new Error(message || code), { code, reason: `Orca: ${message || code}`.slice(0, 300) }))
  }))
}
