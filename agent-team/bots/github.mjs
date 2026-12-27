import { spawn } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const PYTHON = process.env.AGENT_TEAM_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')

/** One request to github_cli.py. The token goes through stdin: neither the arguments nor the environment show it. */
export function askGitHub(request, token) {
  return new Promise((resolve, reject) => {
    const env = { PATH: process.env.PATH, PYTHONPATH: join(HERE, '..', '..', 'listener', 'src'), PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1' }
    if (process.platform === 'win32') env.SystemRoot = process.env.SystemRoot
    const child = spawn(PYTHON, [join(HERE, 'github_cli.py')], { env, stdio: ['pipe', 'pipe', 'inherit'], windowsHide: true })
    let out = ''
    child.stdout.setEncoding('utf8').on('data', data => { out += data })
    child.stdin.on('error', () => {}) // it ended early: `close` says so
    child.on('error', reject)
    child.on('close', code => {
      try { resolve(JSON.parse(out)) } catch { reject(new Error(`github_cli kết thúc với mã ${code}`)) }
    })
    // Left open: when this program is gone the pipe closes, and the other one must not write to GitHub any more.
    child.stdin.write(JSON.stringify({ ...request, token }) + '\n')
  })
}
