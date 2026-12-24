// A small local repository, a fake Agent and fake checks. No network, no Codex, no GitHub.
import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { syncMirror } from '../microbig-workspace.mjs'

export const git = (dir, ...args) => execFileSync('git', ['-c', 'core.autocrlf=false', '-c', 'user.name=t', '-c', 'user.email=t@t', ...args],
  { cwd: dir, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })
export const MAIN = {
  'src/a.tsx': 'const a = 1;\nconst b = 2;\n', 'src/b.tsx': 'const c = 3;\n', 'package.json': '{}\n', 'package-lock.json': '{}\n',
  'scripts/prototype/media.mjs': '// media\n', 'tests-unit/old.test.mjs': '// old\n', 'README.md': 'Đọc\n', '.gitignore': 'node_modules/\n',
}

export function png(shade = 1, width = 1440, height = 1080) {
  const data = Buffer.alloc(4000, shade)
  Buffer.from('\x89PNG\r\n\x1a\n\0\0\0\rIHDR', 'latin1').copy(data)
  data.writeUInt32BE(width, 16)
  data.writeUInt32BE(height, 20)
  return data
}

export function place(dir, files) {
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(dir, path)), { recursive: true })
    writeFileSync(join(dir, path), text)
  }
}

export function fixture(files = MAIN) {
  const root = mkdtempSync(join(tmpdir(), 'gd3-test-'))
  const remote = join(root, 'remote')
  mkdirSync(remote)
  git(remote, 'init', '-q', '-b', 'main')
  place(remote, files)
  git(remote, 'add', '-A')
  git(remote, 'commit', '-q', '-m', 'main')
  const cfg = { jobs: join(root, 'state', 'jobs'), progressDir: join(root, 'state', 'progress', 'gd3'), data: join(root, 'data'),
    tickets: join(root, 'tickets'), routes: join(root, 'routes.json'), sandbox: '' }
  for (const dir of [cfg.jobs, cfg.data, cfg.tickets]) mkdirSync(dir, { recursive: true })
  const main = git(remote, 'rev-parse', 'HEAD').trim()
  return { root, remote, cfg, main, close: () => rmSync(root, { recursive: true, force: true }) }
}

export const DONE = { status: 'fixed', reason: '', paths: [], cause: 'Sai số', change: 'Đổi số', page: '/san-pham', steps: ['Mở trang'],
  reply: 'phần hiển thị ảnh trên điện thoại' }

/** What a good Agent leaves behind. `extra` runs last and may spoil it. */
export function agent(extra = () => {}, result = DONE) {
  return async ({ ticketDir, prompt, onProgress }) => {
    const step = (action, detail) => onProgress({ stage: 'codex', provider: 'codex', action, detail, evidence_count: 0, tool_calls_count: 1,
      step: { seq: 1, item_id: action, round: 1, kind: 'tool', tool: 'shell', status: 'completed', summary: detail } })
    step('open', 'mở trang')
    place(ticketDir, { 'evidence/before.png': png(1) })
    step('edit', 'sửa')
    if (prompt.includes('MỤC LỤC')) throw new Error('unexpected')
    const file = join(ticketDir, 'repo', 'src/a.tsx')
    writeFileSync(file, readFileSync(file, 'utf8').replace(/const a = \d+;/, 'const a = 10;'))
    place(ticketDir, { 'evidence/after.png': png(2) })
    step('look', 'chụp lại')
    writeFileSync(join(ticketDir, 'RESULT.json'), JSON.stringify(result))
    await extra(ticketDir)
    return { usage: { tokens_in: 5 } }
  }
}

export function fakes({ remote }, more = {}) {
  const calls = []
  return { calls, token: () => 't', sync: o => syncMirror({ ...o, token: '', remote }),
    run: async (work, cwd, command) => { calls.push(command.join(' ')); return { code: 0, tail: '' } },
    install: async (work, folder) => place(folder, { 'node_modules/x/index.js': 'x' }),
    upload: async ({ pngs }) => pngs.map((name, i) => ({ name, url: `https://github.com/user-attachments/assets/0000000${i}-0000-0000-0000-000000000000` })),
    agent: agent(), ...more }
}

export const job = (main, more = {}) => ({ schema: 1, id: '101-fix-0123456789abcdef', number: 101, kind: 'fix', main, title: 'Ảnh lệch',
  scope: ['src/a.tsx'], plan: { summary: 's', proposed: ['p'], findings: [], checks: ['c'], questions: [] }, model: 'm', effort: 'high', ...more })
