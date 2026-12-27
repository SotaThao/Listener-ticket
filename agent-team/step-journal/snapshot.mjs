// The code of a step, taken from and put back into the Agent's own copy of the product. The copy's own Git settings count:
// they decide on line endings, so a patch from Windows and one from Linux are the same.
import { execFile } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { copyFileSync, existsSync, rmSync, statSync, utimesSync } from 'node:fs'
import { resolve } from 'node:path'
import { Refused } from './note.mjs'

function git(cwd, args, { input, env } = {}) {
  return new Promise((done, reject) => {
    const child = execFile('git', args, { cwd, encoding: 'buffer', maxBuffer: 256 << 20, windowsHide: true, env: { ...process.env, LC_ALL: 'C', ...env } },
      (error, stdout, stderr) => error ? reject(new Refused('git', `git ${args[0]}: ${stderr.toString().trim().split('\n').at(-1) || error.code}`)) : done(stdout))
    child.stdin.on('error', () => {})
    child.stdin.end(input ?? '')
  })
}
const line = async (...args) => (await git(...args)).toString().trim()

/** Work on a private index beside the real one, so what the Agent has staged stays as it is. */
async function aside(dir, work) {
  const top = await line(dir, ['rev-parse', '--show-toplevel'])
  const real = resolve(dir, await line(dir, ['rev-parse', '--git-path', 'index'])), own = `${real}.journal-${process.pid}`
  try {
    return await work({ top, real, own, env: { GIT_INDEX_FILE: own } })
  } finally {
    for (const file of [own, own + '.lock']) rmSync(file, { force: true })
  }
}

/** All that differs from `base`, new files too, whether committed, staged or neither. */
export function take(dir, base) {
  return aside(dir, async ({ top, real, own, env }) => {
    await git(top, ['cat-file', '-e', base + '^{commit}']).catch(() => { throw new Refused('base', `Bản sao này không có phiên bản gốc ${base}.`) })
    if (existsSync(real)) {
      copyFileSync(real, own)
      // Git reads a file again when it is as new as the index. A copy with a newer time would hide an edit of the same length.
      const time = Math.floor(statSync(real).mtimeMs / 1000) - 1
      utimesSync(own, time, time)
    }
    await git(top, ['add', '-A'], { env })
    const cay = await line(top, ['write-tree'], { env })
    return { cay, patch: await git(top, ['diff-tree', '-p', '--binary', '--full-index', '--no-renames', '--no-ext-diff', '--no-textconv', '--no-color', base, cay]) }
  })
}

/** Put the code of a step into a clean copy that stands at its base. Nothing is touched unless the result is exactly that code. */
export function restore(dir, { base, cay, patch }) {
  return aside(dir, async ({ top, env }) => {
    if (await line(top, ['status', '--porcelain'])) throw new Refused('dirty', 'Bản sao này đang có thay đổi. Dùng một bản sao sạch để không ghi đè.')
    if (await line(top, ['rev-parse', 'HEAD']) !== base) throw new Refused('base', `Bản sao phải ở đúng phiên bản gốc. Chạy: git switch --detach ${base}`)
    await git(top, ['read-tree', base], { env })
    if (patch.length) await git(top, ['apply', '--cached', '--binary', '--whitespace=nowarn', '-'], { env, input: patch })
    if (await line(top, ['write-tree'], { env }) !== cay) throw new Refused('patch', 'Code dựng lại không khớp bản đã lưu. Chưa thay đổi gì trong bản sao.')
    await git(top, ['read-tree', '-m', '-u', 'HEAD', cay])
    await git(top, ['reset', '--quiet', '--mixed', 'HEAD']) // the changes stay, as changes the next Agent can see in `git diff`
  })
}

const DIFF = ['diff-tree', '-p', '--binary', '--full-index', '--no-renames', '--no-ext-diff', '--no-textconv', '--no-color']
const devNull = process.platform === 'win32' ? 'nul' : '/dev/null'
/** The same from outside, for a folder an Agent has written to: Git takes everything from our own bare `store`, never the
 *  settings or hooks the Agent may have left in that folder. */
async function outside(store, dir, work) {
  const own = resolve(store, `journal-${process.pid}-${randomBytes(6).toString('hex')}.index`)
  const env = { GIT_DIR: resolve(store), GIT_WORK_TREE: resolve(dir), GIT_INDEX_FILE: own, GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: devNull }
  const run = (args, input) => git(dir, ['-c', 'core.autocrlf=false', '-c', 'core.hooksPath=' + devNull, '-c', 'core.bare=false', ...args], { env, input })
  try {
    return await work(run, async (...args) => (await run(...args)).toString().trim())
  } finally {
    for (const file of [own, own + '.lock']) rmSync(file, { force: true })
  }
}

export const takeFrom = (store, base, dir) => outside(store, dir, async (run, say) => {
  await run(['read-tree', base])
  await run(['add', '-A'])
  const cay = await say(['write-tree'])
  return { cay, patch: await run([...DIFF, base, cay]) }
})

/** Make the folder exactly the code of a step, whatever changes it has now. Ignored files, the libraries, stay. */
export const putBack = (store, { base, cay, patch }, dir) => outside(store, dir, async (run, say) => {
  await run(['read-tree', base])
  if (patch.length) await run(['apply', '--cached', '--binary', '--whitespace=nowarn', '-'], patch)
  if (await say(['write-tree']) !== cay) throw new Refused('patch', 'Code dựng lại không khớp bản đã lưu.')
  await run(['read-tree', base])
  await run(['add', '-A'])
  await run(['read-tree', '-m', '-u', await say(['write-tree']), cay])
})
