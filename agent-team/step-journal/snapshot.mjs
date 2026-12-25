// The code of a step, taken from and put back into the Agent's own copy of the product. The copy's own Git settings count:
// they decide on line endings, so a patch from Windows and one from Linux are the same.
import { execFile } from 'node:child_process'
import { copyFileSync, existsSync, rmSync } from 'node:fs'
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
    if (existsSync(real)) copyFileSync(real, own)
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
