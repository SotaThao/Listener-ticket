// Private copies of the Microbig source. Git runs only on our own mirror, never on a folder the Agent has written to.
import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { cpSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { promisify } from 'node:util'

const run = promisify(execFile)
export const REPO = 'PersonalProjectJob/microbig'
export const PROJECT_ID = 1498903305
const REMOTE = `https://github.com/${REPO}.git`
const devNull = process.platform === 'win32' ? 'nul' : '/dev/null'
const GIT = process.env.MICROBIG_GIT || '/usr/bin/git'
// What Microbig's own .gitignore leaves out, plus our Git folder.
const IGNORED = /^(?:\.git|node_modules|\.next|out|public\/media|\.wrangler|\.mcb-admin|\.mcb-build|\.content-d1|\.parity|\.agent-tasks|\.e2e|test-results|playwright-report|coverage|next-env\.d\.ts|[^/]+\.tsbuildinfo|[^/]+\.log)$/
export const NEW_TEST = /^tests-unit\/[A-Za-z0-9_.-]{1,80}\.test\.mjs$/
// `next dev` writes these two by itself. They are left alone, and never delivered.
const GENERATED = /^(?:AGENTS|CLAUDE)\.md$/
const FILE_LIMIT = 120000
const MAX_CHANGED = 8

export class Refused extends Error {
  constructor(code, detail = '') {
    super(detail ? `${code}: ${detail}` : code)
    this.code = code
    this.detail = detail
  }
}

/** The same record the Listener uses. Read again for every use, so a withdrawn token stops working here too. */
export function projectToken(file) {
  const item = JSON.parse(readFileSync(file, 'utf8')).projects.find(p => p.id === PROJECT_ID)
  if (item?.mode !== 'live' || item.repo !== REPO || !item.token) throw new Refused('route')
  return item.token
}

/** A ticket-wide stop survives new messages, new plans and a new job id. */
export function ticketCancelled(state, number) {
  try {
    return Boolean(lstatSync(join(state, 'decisions', number + '.cancel.json'), { throwIfNoEntry: false }))
  } catch { return true } // never work when the stop cannot be checked
}

async function git(args, { token, env = {}, cwd, signal } = {}) {
  const auth = token ? {
    GIT_CONFIG_COUNT: '1',
    GIT_CONFIG_KEY_0: 'http.https://github.com/.extraheader',
    GIT_CONFIG_VALUE_0: 'Authorization: Basic ' + Buffer.from('x-access-token:' + token).toString('base64'),
  } : {}
  const base = { PATH: process.env.PATH, LC_ALL: 'C', GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: devNull, GIT_TERMINAL_PROMPT: '0' }
  if (process.platform === 'win32') base.SystemRoot = process.env.SystemRoot
  try {
    const { stdout } = await run(GIT, ['-c', 'core.autocrlf=false', '-c', 'core.hooksPath=' + devNull, ...args],
      { cwd, env: { ...base, ...auth, ...env }, maxBuffer: 32 << 20, timeout: 300000, signal })
    return stdout
  } catch (error) {
    // The command line and its environment stay out of logs and reports.
    throw new Refused('git', `${args.find(a => !a.startsWith('-'))} exit ${error.code ?? error.signal}`)
  }
}

/** Bring the mirror to the newest main and return its commit. */
export async function syncMirror({ mirror, token, remote = REMOTE, signal }) {
  if (!existsSync(join(mirror, 'HEAD'))) await git(['init', '--quiet', '--bare', mirror])
  await git(['--git-dir', mirror, 'fetch', '--quiet', '--no-tags', '--prune', remote, '+refs/heads/main:refs/heads/main'], { token, signal })
  return (await git(['--git-dir', mirror, 'rev-parse', 'refs/heads/main'])).trim()
}

export async function treeOf(mirror, sha) {
  const files = new Map()
  for (const row of (await git(['--git-dir', mirror, 'ls-tree', '-r', '-z', sha])).split('\0')) {
    const match = /^(\d{6}) (\w+) ([0-9a-f]{40})\t([\s\S]+)$/.exec(row)
    if (match) files.set(match[4], { mode: match[1], sha: match[3] })
  }
  if (!files.size) throw new Refused('git', 'empty tree')
  return files
}

export async function exportTree(mirror, sha, dir) {
  mkdirSync(dir, { recursive: true })
  const index = dir + '.index'
  const env = { GIT_INDEX_FILE: index }
  try {
    await git(['--git-dir', mirror, '--work-tree', dir, 'read-tree', sha], { env })
    await git(['--git-dir', mirror, '--work-tree', dir, 'checkout-index', '-a', '-f'], { env, cwd: dir })
  } finally {
    rmSync(index, { force: true })
  }
}

/** Give the Agent a repository of its own to diff in. Done before it has touched anything. */
export async function commitBaseline(dir) {
  const who = ['-c', 'user.name=microbig', '-c', 'user.email=microbig@localhost']
  await git(['init', '--quiet', '--initial-branch=main', dir])
  await git(['add', '-A'], { cwd: dir })
  await git([...who, 'commit', '--quiet', '-m', 'main'], { cwd: dir })
}

const blobSha = data => createHash('sha1').update(`blob ${data.length}\0`).update(data).digest('hex')

/** Compare the folder with main byte by byte. Returns { path: text } or refuses what the Owner did not approve. */
export function changedFiles(dir, tree, scope) {
  const seen = new Set()
  const changes = {}
  const outside = []
  const walk = (folder, prefix) => {
    for (const entry of readdirSync(folder, { withFileTypes: true })) {
      const path = prefix + entry.name
      if (IGNORED.test(path)) continue
      if (entry.isDirectory()) { walk(join(folder, entry.name), path + '/'); continue }
      seen.add(path)
      const known = tree.get(path)
      if (!known && GENERATED.test(path)) continue
      if (known?.mode === '120000' && entry.isSymbolicLink()) continue
      if (!entry.isFile()) throw new Refused('file_type', path)
      const file = join(folder, entry.name)
      const size = lstatSync(file).size
      const data = known || size <= FILE_LIMIT ? readFileSync(file) : null
      if (known && blobSha(data) === known.sha) continue
      if (!(known ? scope.includes(path) : NEW_TEST.test(path))) { outside.push(path); continue }
      const text = data === null ? '' : data.toString('utf8')
      if (!text.trim() || data.length > FILE_LIMIT || text.includes('\0') || !Buffer.from(text).equals(data)) throw new Refused('file_content', path)
      changes[path] = text
    }
  }
  walk(dir, '')
  for (const path of tree.keys()) if (!seen.has(path) && !IGNORED.test(path) && !path.startsWith('public/media/')) outside.push(path)
  if (outside.length) throw new Refused('scope', outside.sort().slice(0, 6).join(', '))
  const paths = Object.keys(changes)
  if (!paths.some(path => tree.has(path))) throw new Refused('no_change')
  if (paths.length > MAX_CHANGED) throw new Refused('scope', `${paths.length} tệp`)
  return changes
}

/** node_modules for this lock file, installed once and copied, so one Agent cannot leave anything for the next. */
export async function dependencies({ cache, dir, install }) {
  const key = createHash('sha256').update(readFileSync(join(dir, 'package-lock.json'))).digest('hex').slice(0, 24)
  const ready = join(cache, key)
  if (!existsSync(ready)) {
    const tmp = join(cache, key + '.tmp')
    rmSync(tmp, { recursive: true, force: true })
    mkdirSync(tmp, { recursive: true })
    for (const name of ['package.json', 'package-lock.json']) writeFileSync(join(tmp, name), readFileSync(join(dir, name)))
    await install(tmp)
    renameSync(tmp, ready)
    for (const old of readdirSync(cache)) if (old !== key) rmSync(join(cache, old), { recursive: true, force: true })
  }
  cpSync(join(ready, 'node_modules'), join(dir, 'node_modules'), { recursive: true, verbatimSymlinks: true })
}

/** The line of the Agent: what the Owner moved up on Admin first, then the oldest ticket. */
export function inOrder(state, items, numberOf) {
  let order = []
  try {
    const given = JSON.parse(readFileSync(join(state, 'decisions', 'queue-order.json'), 'utf8')).order
    if (Array.isArray(given)) order = given
  } catch { /* no order yet, or one that cannot be read: the work goes on, oldest first */ }
  const place = item => { const at = order.indexOf(numberOf(item)); return at < 0 ? order.length : at }
  return [...items].sort((a, b) => place(a) - place(b) || numberOf(a) - numberOf(b))
}

export function writeFiles(dir, files) {
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(dir, path)), { recursive: true })
    writeFileSync(join(dir, path), text)
  }
}
