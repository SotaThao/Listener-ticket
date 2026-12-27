// Real Git, real processes, local folders. No network and no Agent.
import assert from 'node:assert/strict'
import { execFile, execFileSync } from 'node:child_process'
import { appendFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, utimesSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { describe, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { parseNote, readFields, STEP } from '../note.mjs'
import { holdsSecret } from '../secret.mjs'
import { answer, init, open, push, status } from '../store.mjs'

const CLI = join(dirname(fileURLToPath(import.meta.url)), '..', 'journal.mjs')
const git = (cwd, ...args) => execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@t', ...args], { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim()
const cli = (cwd, ...args) => new Promise(done => execFile(process.execPath, [CLI, ...args], { cwd, encoding: 'utf8' }, (error, out, err) => done({ code: error?.code ?? 0, out, err })))
const note = (title, more = {}) => `# ${title}\n` + STEP.map(h => `\n## ${h}\n\n${more[h] || 'Nội dung ' + h}\n`).join('')
const FINAL = '# Sửa xong ảnh\n\n## Nguyên nhân\n\nSai số\n\n## Cách sửa\n\nĐổi số\n\n## Đã thử nhưng không được\n\nKhông có\n\n## Bài học\n\nKiểm số trước\n'

async function fixture({ crlf = 'false' } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'journal-test-'))
  const at = (...names) => join(root, ...names)
  mkdirSync(at('origin'))
  git(at('origin'), 'init', '-q', '-b', 'main')
  git(at('origin'), 'config', 'core.autocrlf', 'false')
  for (const [name, data] of Object.entries({ 'a.txt': 'một\nhai\nba\n', 'gone.txt': 'x\n', 'p.bin': Buffer.from([0, 1, 2, 255, 0, 13, 10]), '.gitignore': 'node_modules/\n' })) writeFileSync(at('origin', name), data)
  git(at('origin'), 'add', '-A')
  git(at('origin'), 'commit', '-q', '-m', 'main')
  const base = git(at('origin'), 'rev-parse', 'HEAD')
  const copy = (name, autocrlf = 'false') => { git(root, 'clone', '-q', '-c', 'core.autocrlf=' + autocrlf, at('origin'), at(name)); return at(name) }
  git(root, 'init', '-q', '--bare', '-b', 'main', at('github'))
  await init({ home: at('home'), project: 'demo', remote: at('github') })
  const start = async (out, more = {}) => {
    const lease = await open(at('home'), { ticket: 92, title: 'Ảnh bị méo', year: 2026, base, machine: 'máy A', agent: 'claude', model: 'm1', ...more })
    writeFileSync(at(out), JSON.stringify({ ...lease, store: [process.execPath, CLI, 'serve', '--home', at('home')] }))
    return { ...lease, file: at(out) }
  }
  const send = (lease, request) => answer(at('home'), JSON.stringify({ op: 'put', ticket: lease.ticket, token: lease.token, note: note('Bước'), cay: 'a'.repeat(40), ...request }))
  const written = path => git(at('home', 'journal.git'), 'show', 'main:' + path)
  return { at, base, copy, start, send, written, a: copy('a', crlf), close: () => rmSync(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }) }
}
const given = (options, body) => async () => { const f = await fixture(options); try { await body(f) } finally { await new Promise(r => setTimeout(r, 300)); f.close() } }

/** Every file as Git would store it: line endings of the machine do not count, everything else does. */
const code = dir => { git(dir, 'add', '-A'); return git(dir, 'write-tree') }

describe('step journal', { concurrency: 6 }, () => {
  test('another Agent goes on from the last step with exactly the same code', given({}, async f => {
    const first = await f.start('one.json')
    writeFileSync(f.at('n1.md'), note('Đã tái hiện lỗi'))
    let ran = await cli(f.a, 'step', '--session', first.file, '--note', f.at('n1.md'))
    assert.match(ran.out, /Đã lưu bước 1/, ran.err)

    writeFileSync(join(f.a, 'a.txt'), 'một\nHAI\nba\n')
    writeFileSync(join(f.a, 'mới có dấu.txt'), 'tiếng Việt\n')
    writeFileSync(join(f.a, 'p.bin'), Buffer.from([9, 0, 255, 13, 10, 7]))
    rmSync(join(f.a, 'gone.txt'))
    mkdirSync(join(f.a, 'node_modules'))
    writeFileSync(join(f.a, 'node_modules', 'big.js'), 'bỏ qua')
    git(f.a, 'add', 'a.txt') // what is staged stays staged
    const staged = git(f.a, 'diff', '--cached', '--name-only')
    writeFileSync(f.at('n2.md'), note('Đã đổi số', { 'Bước tiếp theo': 'Chụp ảnh sau' }))
    ran = await cli(f.a, 'step', '--session', first.file, '--note', f.at('n2.md'))
    assert.match(ran.out, /Đã lưu bước 2/, ran.err)
    assert.equal(git(f.a, 'diff', '--cached', '--name-only'), staged)

    const second = await f.start('two.json', { machine: 'máy B', agent: 'codex', base: undefined })
    assert.deepEqual([second.luot, second.buoc_moi_nhat, second.base], [2, 2, f.base])
    const b = f.copy('b')
    ran = await cli(b, 'resume', '--session', second.file)
    assert.equal(ran.code, 0, ran.err)
    assert.match(ran.out, /Chụp ảnh sau[\s\S]*đến hết bước 2/)
    assert.deepEqual(readFileSync(join(b, 'p.bin')), readFileSync(join(f.a, 'p.bin')))
    assert.ok(!existsSync(join(b, 'gone.txt')) && !existsSync(join(b, 'node_modules')))
    assert.equal(git(b, 'diff', '--cached', '--name-only'), '')
    assert.equal(code(b), code(f.a))

    writeFileSync(f.at('n3.md'), note('Nhận tiếp'))
    ran = await cli(b, 'step', '--session', second.file, '--note', f.at('n3.md'), '--result', 'nhan-tiep')
    assert.match(ran.out, /Đã lưu bước 3/, ran.err)
    const step = readFields(f.written('2026/ticket-92/buoc-03.md'))
    assert.deepEqual([step.luot, step.agent, step.may, step.patch, step.trang_thai], [2, 'codex', 'máy B', 'buoc-02.patch', 'nhan-tiep'])
    assert.deepEqual(readFields(f.written('2026/ticket-92/buoc-02.md')).tep_da_sua.sort(), ['a.txt', 'gone.txt', 'mới có dấu.txt', 'p.bin'])
  }))

  test('work goes from a Windows copy to a Linux copy and back', given({ crlf: 'true' }, async f => {
    assert.match(readFileSync(join(f.a, 'a.txt'), 'latin1'), /\r\n/)
    writeFileSync(join(f.a, 'a.txt'), 'một\r\nHAI\r\nba\r\n')
    writeFileSync(join(f.a, 'new.txt'), 'x\r\ny\r\n')
    writeFileSync(f.at('n.md'), note('Trên Windows').replaceAll('\n', '\r\n'))
    const first = await f.start('one.json')
    assert.equal((await cli(f.a, 'step', '--session', first.file, '--note', f.at('n.md'))).code, 0)
    const b = f.copy('b'), second = await f.start('two.json')
    assert.equal((await cli(b, 'resume', '--session', second.file)).code, 0)
    assert.equal(readFileSync(join(b, 'a.txt'), 'utf8'), 'một\nHAI\nba\n')
    appendFileSync(join(b, 'a.txt'), 'bốn\n')
    assert.equal((await cli(b, 'step', '--session', second.file, '--note', f.at('n.md'))).code, 0)
    const c = f.copy('c', 'true'), third = await f.start('three.json')
    assert.equal((await cli(c, 'resume', '--session', third.file)).code, 0)
    assert.equal(readFileSync(join(c, 'a.txt'), 'utf8'), 'một\r\nHAI\r\nba\r\nbốn\r\n')
    assert.equal(git(c, 'status', '--porcelain').split('\n').length, 2)
  }))

  test('an edit of the same length right after a Git command is not missed', given({}, async f => {
    const file = join(f.a, 'a.txt'), index = join(f.a, '.git', 'index'), then = 1.6e9 // file, index and edit all in one tick of the clock
    git(f.a, 'config', 'core.trustctime', 'false')
    utimesSync(file, then, then)
    git(f.a, 'update-index', '--refresh')
    writeFileSync(file, 'một\nHAI\nba\n')
    utimesSync(file, then, then)
    utimesSync(index, then, then)
    const lease = await f.start('one.json')
    writeFileSync(f.at('n.md'), note('Sửa cùng độ dài'))
    const ran = await cli(f.a, 'step', '--session', lease.file, '--note', f.at('n.md'))
    assert.equal(ran.code, 0, ran.err)
    assert.deepEqual(readFields(f.written('2026/ticket-92/buoc-01.md')).tep_da_sua, ['a.txt'])
  }))

  test('commits of the Agent count, and going back to the base is a state of its own', given({}, async f => {
    const lease = await f.start('one.json')
    writeFileSync(f.at('n.md'), note('Có commit'))
    writeFileSync(join(f.a, 'a.txt'), 'khác\n')
    git(f.a, 'commit', '-q', '-am', 'agent')
    await cli(f.a, 'step', '--session', lease.file, '--note', f.at('n.md'))
    assert.deepEqual(readFields(f.written('2026/ticket-92/buoc-01.md')).tep_da_sua, ['a.txt'])
    writeFileSync(join(f.a, 'a.txt'), 'một\nhai\nba\n')
    writeFileSync(f.at('n.md'), note('Bỏ cách này'))
    await cli(f.a, 'step', '--session', lease.file, '--note', f.at('n.md'), '--result', 'that-bai')
    assert.equal(readFields(f.written('2026/ticket-92/buoc-02.md')).patch, 'không')
    assert.match(f.written('2026/ticket-92/TOM-TAT.md'), /## Bước không thành\n\n- Bước 2: Bỏ cách này/)
    const b = f.copy('b'), next = await f.start('two.json')
    assert.equal((await cli(b, 'resume', '--session', next.file)).code, 0)
    assert.equal(git(b, 'status', '--porcelain'), '')
  }))

  test('an older attempt can neither save, read nor conclude', given({}, async f => {
    const old = await f.start('one.json')
    assert.equal((await f.send(old, {})).buoc, 1)
    const newer = await f.start('two.json')
    for (const op of ['put', 'get', 'close']) assert.equal((await f.send(old, { op })).code, 'stale')
    writeFileSync(f.at('n.md'), note('Muộn'))
    const late = await cli(f.a, 'step', '--session', old.file, '--note', f.at('n.md'))
    assert.deepEqual([late.code, /không còn hiệu lực/.test(late.err)], [3, true])
    assert.equal((await f.send(newer, { note: note('Mới') })).buoc, 2)
    assert.equal((await f.send({ ...newer, ticket: 93 }, {})).code, 'stale') // nor is it a key to another ticket
  }))

  test('an answer lost on its way does not make a second step', given({}, async f => {
    const lease = await f.start('one.json')
    assert.deepEqual(await f.send(lease, {}), { ok: true, buoc: 1, lap_lai: false })
    assert.deepEqual(await f.send(lease, {}), { ok: true, buoc: 1, lap_lai: true })
    assert.equal((await f.send(lease, { note: note('Khác') })).buoc, 2)
  }))

  test('a store out of reach is said clearly and loses nothing', given({}, async f => {
    const lease = await f.start('one.json')
    const session = JSON.parse(readFileSync(lease.file, 'utf8'))
    writeFileSync(f.at('n.md'), note('Mất mạng'))
    for (const store of [['khong-co-lenh-nay'], [process.execPath, '-e', 'process.exit(255)']]) {
      writeFileSync(f.at('off.json'), JSON.stringify({ ...session, store }))
      const ran = await cli(f.a, 'step', '--session', f.at('off.json'), '--note', f.at('n.md'))
      assert.deepEqual([ran.code, /CHƯA được lưu/.test(ran.err)], [1, true])
    }
    assert.match((await cli(f.a, 'step', '--session', lease.file, '--note', f.at('n.md'))).out, /Đã lưu bước 1/)
  }))

  test('notes that say too little or too much are refused before anything is written', given({}, async f => {
    const lease = await f.start('one.json')
    const secret = 'ghp_' + 'a1'.repeat(15)
    const patch = text => Buffer.from(`diff --git a/n b/n\nnew file mode 100644\n--- /dev/null\n+++ b/n\n@@ -0,0 +1 @@\n+${text}\n`).toString('base64')
    for (const [request, expected] of [
      [{ note: note('x').replace(/## Chưa chắc[\s\S]*?(?=\n## )/, '') }, 'note'],
      [{ note: note('x', { 'Đã thử': ' ' }) }, 'note'],
      [{ note: note('x').replace('# x', '') }, 'note'],
      [{ note: note('x', { 'Đã thử': 'dùng ' + secret }) }, 'secret'],
      [{ note: note('dùng ' + secret) }, 'secret'],
      [{ note: note('x', { 'Đã thử': 'mật khẩu: hoa-mai-2026' }) }, 'secret'],
      [{ note: note('x', { 'Đã hiểu': 'gọi khách 0912 345 678' }) }, 'personal'],
      [{ note: note('x', { 'Đã hiểu': 'khách là lan@example.vn' }) }, 'personal'],
      [{ patch: patch('key = ' + secret) }, 'secret'],
      [{ patch: patch('-----BEGIN PRIVATE KEY-----') }, 'secret'],
      [{ patch: Buffer.from('không phải patch').toString('base64') }, 'patch'],
      [{ trang_thai: 'done' }, 'state'], [{ cay: 'x' }, 'patch'], [{ op: 'open' }, 'request'], [{ op: 'constructor' }, 'request'],
    ]) assert.equal((await f.send(lease, request)).code, expected, JSON.stringify(request).slice(0, 120))
    assert.equal(git(f.at('home', 'journal.git'), 'ls-tree', '-r', '--name-only', 'main'), '')
    // Ordinary words of the trade pass.
    assert.equal((await f.send(lease, { note: note('Ổn', { 'Đã đổi': 'next@15.2.1, git@github.com:x/y, cỡ 1440x1080, mã 1498903305' }), patch: patch('gọi 0912345678') })).buoc, 1)
  }))

  test('two tickets saved at the same moment are both kept', given({}, async f => {
    const leases = await Promise.all([1, 2, 3, 4].map(ticket => f.start(`t${ticket}.json`, { ticket })))
    const saved = await Promise.all(leases.flatMap(lease => [f.send(lease, {}), f.send(lease, { note: note('Hai') })]))
    assert.deepEqual(saved.map(s => s.ok), Array(8).fill(true), JSON.stringify(saved))
    for (const n of [1, 2, 3, 4]) assert.ok(f.written(`2026/ticket-${n}/buoc-02.md`))
    assert.equal(git(f.at('home', 'journal.git'), 'rev-list', '--count', 'main'), '9')
  }))

  test('GitHub follows, also after a time without it and after a change made there', given({}, async f => {
    const lease = await f.start('one.json'), home = f.at('home')
    await f.send(lease, {})
    git(join(home, 'journal.git'), 'remote', 'set-url', 'origin', f.at('nowhere'))
    assert.deepEqual([(await push(home)).chua_day > 0, (await status(home)).lan_day.error.length > 0], [true, true])
    assert.equal((await f.send(lease, { note: note('Hai') })).ok, true)
    git(join(home, 'journal.git'), 'remote', 'set-url', 'origin', f.at('github'))
    assert.deepEqual(await push(home), { chua_day: 0, error: null })

    git(f.at(), 'clone', '-q', f.at('github'), f.at('person'))
    writeFileSync(f.at('person', 'README.md'), 'Sửa trên GitHub\n')
    git(f.at('person'), 'add', '-A')
    git(f.at('person'), 'commit', '-q', '-m', 'readme')
    git(f.at('person'), 'push', '-q')
    await f.send(lease, { note: note('Ba') })
    assert.deepEqual(await push(home), { chua_day: 0, error: null })
    assert.equal(git(f.at('github'), 'show', 'main:README.md'), 'Sửa trên GitHub')
    assert.match(git(f.at('github'), 'show', 'main:2026/ticket-92/buoc-03.md'), /Bước 3: Ba/)
    assert.equal(git(f.at('github'), 'for-each-ref', '--format=%(refname)'), 'refs/heads/main') // no lease leaves this machine
  }))

  test('a saved step reaches GitHub without anybody asking', given({}, async f => {
    const lease = await f.start('one.json')
    writeFileSync(f.at('n.md'), note('Tự đẩy'))
    await cli(f.a, 'step', '--session', lease.file, '--note', f.at('n.md'))
    const there = () => { try { return git(f.at('github'), 'show', 'main:2026/ticket-92/buoc-01.md') } catch { return '' } }
    for (let i = 0; i < 100 && !there(); i++) await new Promise(r => setTimeout(r, 100))
    assert.match(there(), /Tự đẩy/)
  }))

  test('a copy with changes, or at another version, is left alone', given({}, async f => {
    const lease = await f.start('one.json')
    writeFileSync(join(f.a, 'a.txt'), 'mới\n')
    writeFileSync(f.at('n.md'), note('Một'))
    await cli(f.a, 'step', '--session', lease.file, '--note', f.at('n.md'))
    const dirty = await cli(f.a, 'resume', '--session', lease.file)
    assert.deepEqual([dirty.code, readFileSync(join(f.a, 'a.txt'), 'utf8')], [1, 'mới\n'])
    const b = f.copy('b')
    git(b, 'commit', '-q', '--allow-empty', '-m', 'sau')
    assert.match((await cli(b, 'resume', '--session', lease.file)).err, /git switch --detach/)
    assert.equal(readdirSync(join(b, '.git')).filter(n => n.includes('journal')).length, 0)
    await assert.rejects(f.start('x.json', { base: 'b'.repeat(40) }), /đúng phiên bản đó/)
  }))

  test('the conclusion ends the ticket until it is opened again', given({}, async f => {
    const lease = await f.start('one.json')
    assert.equal((await f.send(lease, { op: 'close', note: FINAL })).code, 'step')
    await f.send(lease, { loai_loi: 'hiển thị ảnh' })
    writeFileSync(f.at('f.md'), FINAL)
    const ran = await cli(f.a, 'close', '--session', lease.file, '--note', f.at('f.md'), '--pr', '120', '--keywords', 'ảnh, khung hình')
    assert.equal(ran.code, 0, ran.err)
    const end = readFields(f.written('2026/ticket-92/KET-LUAN.md'))
    assert.deepEqual([end.pr, end.so_buoc, end.so_luot, end.loai_loi, end.tu_khoa], [120, 1, 1, 'hiển thị ảnh', ['ảnh', 'khung hình']])
    assert.equal(readFields(f.written('2026/ticket-92/TOM-TAT.md')).trang_thai, 'xong')
    assert.equal((await f.send(lease, {})).code, 'closed')
    assert.equal((await f.send(await f.start('two.json', { year: 2031 }), { note: note('Mở lại') })).buoc, 2)
    assert.ok(f.written('2026/ticket-92/buoc-02.md')) // a ticket keeps its folder
  }))

  test('session and store files are for their owner only', { skip: process.platform === 'win32' }, given({}, async f => {
    const ran = await cli(f.a, 'open', '--home', f.at('home'), '--ticket', '5', '--title', 'x', '--base', f.base, '--machine', 'a', '--agent', 'b', '--model', 'c', '--out', f.at('s.json'))
    assert.equal(ran.code, 0, ran.err)
    assert.equal(statSync(f.at('s.json')).mode & 0o077, 0)
    assert.equal(statSync(f.at('home', 'config.json')).mode & 0o077, 0)
  }))
})

test('a heading inside a section stays part of it', () => {
  const { title, parts } = parseNote('---\nx: 1\n---\n' + note('Bước 3: Tên thật', { 'Đã thử': 'a\n## Cách 1\nb' }), STEP)
  assert.deepEqual([title, parts['Đã thử']], ['Tên thật', 'a\n## Cách 1\nb'])
})

test('a real key of this machine is found even when it has no known shape', t => {
  const folder = mkdtempSync(join(tmpdir(), 'keys-'))
  t.after(() => { delete process.env.AGENT_TEAM_VENDORS; rmSync(folder, { recursive: true, force: true }) })
  mkdirSync(join(folder, 'vendor', 'login'), { recursive: true })
  writeFileSync(join(folder, 'vendor', 'login', 'env'), 'VENDOR_KEY=plain-words-as-a-key\n')
  assert.equal(holdsSecret('dùng plain-words-as-a-key để gọi'), false)
  process.env.AGENT_TEAM_VENDORS = folder
  assert.equal(holdsSecret('dùng plain-words-as-a-key để gọi'), true)
  assert.equal(holdsSecret('một câu bình thường'), false)
})

test('the queue and the journal stand alone, the bots and the machines only import from the Agent runner of tg-triage', () => {
  const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..'), runner = join(root, '..', 'listener', 'gd2-native')
  const files = readdirSync(root, { recursive: true }).filter(name => name.endsWith('.mjs'))
  assert.ok(files.length > 8)
  for (const name of files) {
    const from = [...readFileSync(join(root, name), 'utf8').matchAll(/^import .* from '(\.[^']*)'/gm)].map(match => join(root, dirname(name), match[1]))
    for (const path of from) assert.ok(path.startsWith(root) || (/^(?:bots|machines)\b/.test(name) && path.startsWith(runner)), `${name} dùng ${path}`)
  }
})
