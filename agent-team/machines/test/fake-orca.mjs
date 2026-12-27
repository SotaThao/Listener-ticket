// Orca as machines see it: the same answers, with real worktrees, and an agent that is played from a file.
// FAKE_ORCA is its state: { accounts, selected, plays: [{ files, says, ends, wait, uses }], log }.
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'

// A poll may overlap a stop or another process reading the state. Publish a whole reply at a time.
const FILE = process.env.FAKE_ORCA
if (!FILE || !existsSync(FILE)) throw new Error('missing fake Orca state')
const lock = new DatabaseSync(FILE + '.sqlite')
lock.exec('PRAGMA busy_timeout=10000; BEGIN EXCLUSIVE')
const state = JSON.parse(readFileSync(FILE, 'utf8')), args = process.argv.slice(2)
const flag = name => { const i = args.indexOf('--' + name); return i < 0 ? undefined : args[i + 1] }
const what = args.slice(0, args[0] === 'status' ? 1 : 2).join(' ')
function reply(value, code = 0) {
  writeFileSync(FILE + '.tmp', JSON.stringify(state))
  renameSync(FILE + '.tmp', FILE)
  lock.close()
  process.stdout.write(JSON.stringify(value))
  process.exit(code)
}
// "lost" applies the command but drops the reply. Other faults fail before it is applied.
const fault = state.faults?.[what]?.shift()
const no = (code, message = code) => reply({ ok: false, error: { code, message } }, 1)
const ok = result => fault === 'lost' ? no('orca_missing') : reply({ ok: true, result })
const git = (cwd, ...given) => execFileSync(process.env.MICROBIG_GIT || 'git', given, { cwd, encoding: 'utf8' })
;(state.log ??= []).push(what + (flag('account') ? ' ' + flag('account') : flag('worktree') && what.startsWith('worktree') ? ' ' + flag('worktree') : ''))
if (args.at(-1) !== '--json') no('usage', 'a program always asks for JSON')
if (state.record && ['worktree create', 'account select', 'orchestration worker-start'].includes(what)) {
  ;(state.before ??= []).push([what, JSON.parse(readFileSync(join(state.home, 'orca.json'), 'utf8'))])
}
if (fault && fault !== 'lost') no(fault)
if (state.waitFor === what) {
  writeFileSync(join(state.home, 'waiting'), what)
  await new Promise(done => setTimeout(done, 20000))
}

const limits = used => ({ status: 'ok', session: { usedPercent: used, resetsAt: 2e12 }, weekly: { usedPercent: 1, resetsAt: 3e12 } })
if (what === 'status') ok({ app: { running: state.running !== false }, runtime: { appVersion: '1.0.0' } })
if (what === 'account list') {
  const { system, ...managed } = state.accounts
  ok({ codex: { accounts: Object.keys(managed).map(id => ({ id, email: `${id}@example.org`, workspaceLabel: 'Team' })), activeAccountId: state.selected === 'system' ? null : state.selected, systemDefault: { hasAuth: system !== undefined, email: 'system@example.org' } },
    claude: { accounts: [], activeAccountId: null }, rateLimits: { codex: { ...limits(state.accounts[state.selected]), usageMetadata: { readingAccount: { accountId: state.selected === 'system' ? null : state.selected } } },
      inactiveCodexAccounts: Object.keys(state.accounts).filter(id => id !== state.selected).map(id => ({ accountId: id === 'system' ? null : id, rateLimits: limits(state.accounts[id]) })) } })
}
if (what === 'account select') { state.selected = flag('account'); ok({}) }
if (what === 'repo add') { const path = flag('path'); git(path, 'rev-parse', 'HEAD'); state.repo = { id: 'r1', path }; ok({ repo: state.repo }) }
if (what === 'repo list') ok({ repos: [state.repo, ...(state.otherRepos || [])].filter(Boolean) })
if (what === 'terminal create') { state.title = flag('title'); state.terminal = 'term_' + state.log.length; ok({ terminal: { handle: state.terminal } }) }
if (what === 'terminal list') ok({ terminals: [{ title: state.title, handle: state.terminal }, ...(state.otherTerminals || [])] })
if (what === 'terminal close') { (state.closed ??= []).push(flag('terminal')); ok({}) }
if (what === 'project setup-delete') { (state.deleted ??= []).push(flag('setup')); ok({}) }
if (what === 'worktree create') {
  const path = join(dirname(FILE), 'cay', flag('name')), repo = JSON.parse(readFileSync(state.home + '/orca.json', 'utf8')).kho
  const kho = join(state.home, 'kho', Object.keys(repo).at(-1))
  mkdirSync(dirname(path), { recursive: true })
  git(kho, 'worktree', 'add', '-q', '-b', flag('name'), path, flag('base-branch'))
  ok({ worktree: { path, branch: 'refs/heads/' + flag('name') } })
}
if (what === 'worktree rm') { rmSync(flag('worktree').slice(5), { recursive: true, force: true }); ok({}) }
if (what === 'orchestration worker-start') {
  if (process.env.ORCA_TERMINAL_HANDLE !== state.terminal) no('terminal_handle_stale')
  const play = state.plays.shift(), dir = flag('worktree').slice(5), id = 'ctx_' + state.log.length
  state.spec = readFileSync(flag('spec-file'), 'utf8')
  state.used = [...(state.used || []), [state.selected, flag('agent'), flag('model'), flag('effort')]]
  for (const [path, text] of Object.entries(play.files || {})) { mkdirSync(dirname(join(dir, path)), { recursive: true }); writeFileSync(join(dir, path), text) }
  if (play.uses !== undefined) state.accounts[state.selected] = play.uses
  state.work = { id, dir, ...play, looks: 0 }
  ok({ dispatchId: id })
}
const work = state.work
if (what === 'orchestration worker-show') {
  if (work?.id !== flag('dispatch')) no('dispatch_not_found')
  // Without --full Orca gives a short view with other names. A program that reads the long one from it would see nothing.
  if (!args.includes('--full')) ok({ dispatchId: work.id, state: 'ready', stage: 'input_accepted', liveness: 'live', activity: 'working' })
  const over = ++work.looks > (work.wait ?? 0) && work.ends
  if (over) for (const [path, text] of Object.entries(work.later || {})) writeFileSync(join(work.dir, path), text)
  ok({ dispatch: { status: over ? 'completed' : 'dispatched' }, projection: { stage: { worker: over ? work.ends : 'ready', dispatch: 'dispatched', activity: over ? 'done' : work.idle ? 'done' : 'working' } }, observation: { status: 'live', ...(work.asks ? { agentWait: { message: work.asks } } : {}) } })
}
if (what === 'orchestration worker-read') ok({ transcript: { messages: flag('cursor') ? [] : [{ role: 'user', blocks: [{ type: 'text', text: 'việc' }] }, { role: 'assistant', blocks: [{ type: 'text', text: work.says || 'Đang làm' }] }] }, cursor: 'c1' })
if (what === 'orchestration worker-stop') { state.stopped = [...(state.stopped || []), flag('dispatch')]; ok({}) }
if (what === 'orchestration send') { if (state.noBot) no('runtime_error', 'There is no bot named x'); state.mail = [...(state.mail || []), { to: flag('to'), subject: flag('subject'), body: readFileSync(flag('body-file'), 'utf8') }]; ok({}) }
no('unknown_command', what)
