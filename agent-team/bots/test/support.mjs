// The small repository and the fakes of GĐ3's own tests, with a queue and a journal of this system around them.
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { crc32, deflateSync } from 'node:zlib'
import { DONE as FIXED, fakes, fixture, place } from '../../../listener/gd2-native/test/support.mjs'
import { openTeam } from '../../core/team.mjs'
import { STEP } from '../../step-journal/note.mjs'
import { context, guide } from '../context.mjs'
import { sandboxEnv } from '../tg-triage.mjs'

export { place }

/** A decodable grayscale screenshot. Each scanline starts with filter 0. */
export function png(shade = 1, width = 1440, height = 1080) {
  const chunk = (type, bytes) => {
    const data = Buffer.alloc(bytes.length + 12)
    data.writeUInt32BE(bytes.length)
    data.write(type, 4)
    bytes.copy(data, 8)
    data.writeUInt32BE(crc32(data.subarray(4, -4)), data.length - 4)
    return data
  }
  const header = Buffer.alloc(13), pixels = Buffer.alloc((width + 1) * height, shade)
  header.writeUInt32BE(width)
  header.writeUInt32BE(height, 4)
  header[8] = 8
  for (let i = 0; i < pixels.length; i += width + 1) pixels[i] = 0
  return Buffer.concat([Buffer.from('\x89PNG\r\n\x1a\n', 'latin1'), chunk('IHDR', header),
    chunk('IDAT', deflateSync(pixels, { level: 1 })), chunk('IEND', Buffer.alloc(0))])
}
export const DONE = { ...FIXED, checks: ['TC-1: Ảnh sau giữ đúng tỷ lệ'] }
export const note = (title, more = '') => `# ${title}\n${more}\n` + STEP.map(h => `\n## ${h}\n\nNội dung ${h}\n`).join('')
export const PLAN = { status: 'ready', summary: 'Sai số', findings: [{ path: 'src/a.tsx', observation: 'Số sai' }], proposed: ['Đổi số'], checks: ['TC-1: Ảnh đúng'], questions: [], options: [] }
export const CLEAR = { tom_tat: 'Giữ tỷ lệ ảnh', hien_tuong: 'Ảnh méo', mong_doi: 'Ảnh đúng tỷ lệ', pham_vi: 'Ảnh bìa', tieu_chi: ['Ảnh giữ đúng tỷ lệ'], uu_tien: 2, do_kho: 'vua' }
const json = value => JSON.stringify(value)
export const wait = ms => new Promise(done => setTimeout(done, ms))

/** A project for the tests: the rules of a real one, and nothing else of it. `change` may alter them. */
export function addProject(home, ma, change = {}, about = 'Dự án để thử.') {
  const real = JSON.parse(readFileSync(new URL('../../projects/microbig.json', import.meta.url), 'utf8')), site = `https://${ma}.example/`
  place(join(home, 'projects'), { [ma + '.md']: about, [ma + '.json']: json({ ...real, ten: 'Dự án ' + ma, repo: 'To-Chuc/' + ma, ma_repo: 1, trang_that: site, phat_hanh: { ...real.phat_hanh, phien_ban: site + 'version.txt' }, ...change }) })
}

/** The folders the sandbox script lets an Agent work in, see `allowed` there. */
export const opens = ({ MICROBIG_DATA, GD2_TICKETS_ROOT }, dir) => {
  const under = root => relative(root, dir).replaceAll('\\', '/')
  return /^work\/[^/.]/.test(under(MICROBIG_DATA)) || /^[^/.][^/]*\/ticket-./.test(under(GD2_TICKETS_ROOT))
}

/** `agents`: { reproduce, propose, fix, repair, accept, live }, each gets the options of runAgent and may spoil things. */
export async function setup(t, agents = {}, more = {}) {
  const f = fixture(), home = mkdtempSync(join(f.root, 'home-')), file = join(home, 'team.sqlite')
  const calls = []
  const good = {
    reproduce: ({ ticketDir: d }) => place(d, { 'RESULT.md': '### 1. Tóm tắt\n', 'TAI-HIEN.json': json({ status: 'reproduced', summary: 'Ảnh méo', page: '/a', steps: ['Mở trang'] }), 'evidence/01.png': png() }),
    propose: ({ ticketDir: d }) => place(d, { 'PLAN.json': json(PLAN) }),
    fix: ({ ticketDir: d }) => place(d, { 'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n', 'evidence/after.png': png(2), 'journal/buoc-01.md': note('Đã sửa'), 'RESULT.json': json(DONE) }),
    repair: ({ ticketDir: d }) => place(d, { 'repo/src/a.tsx': 'const a = 11;\nconst b = 2;\n', 'journal/buoc-02.md': note('Sửa lại'), 'RESULT.json': json(DONE) }),
    accept: ({ ticketDir: d }) => place(d, { 'evidence/check.png': png(3), 'NGHIEM-THU.json': json({ status: 'pass', note: 'Đúng', criteria: [{ id: 'TC-1', ok: true, seen: 'Ảnh đúng tỷ lệ' }] }) }),
    live: ({ ticketDir: d }) => place(d, { 'evidence/live.png': png(4), 'RESULT.json': json({ status: 'fixed', note: 'Đã hết lỗi', criteria: [{ id: 'TC-1', ok: true, seen: 'Ảnh đúng tỷ lệ' }] }) }),
    ba: ({ ticketDir: d }) => place(d, { 'LAM-RO.json': json({ status: 'bug', summary: 'Ảnh méo', observed: CLEAR.hien_tuong, expected: CLEAR.mong_doi, criteria: CLEAR.tieu_chi, priority: 2, difficulty: 'vua', questions: [] }) }),
    ...agents,
  }
  const kind = prompt => prompt.includes('QA, bước tái hiện') ? 'reproduce' : prompt.includes('DEV, bước đề xuất') ? 'propose' : prompt.includes('Hướng dẫn nghiệm thu bản sửa') ? 'accept'
    : prompt.includes('Hãy kiểm tra website thật') ? 'live' : prompt.includes('Hãy sửa lại theo') ? 'repair' : prompt.includes('Hướng dẫn làm rõ ticket') ? 'ba' : prompt.includes('Hướng dẫn phân loại tin') ? 'sort' : 'fix'
  const deps = fakes(f, { agent: async options => {
    const name = kind(options.prompt)
    calls.push({ name, ...options })
    const roles = { sort: 'LISTENER', ba: 'BA', reproduce: 'QA-TAI-HIEN', propose: 'DEV-DE-XUAT', fix: 'DEV-SUA', repair: 'DEV-SUA', accept: 'QA-NGHIEM-THU', live: 'QA-TRANG-THAT' }
    assert.ok(options.prompt.startsWith(guide('TEAM.md') + '\n' + guide(roles[name] + '.md')), name + ' must receive the team rules first')
    assert.ok(opens(sandboxEnv(ctx), options.ticketDir), 'the sandbox refuses ' + options.ticketDir)
    await good[name](options)
    return { usage: { tokens_in: 5, tokens_out: 1 } }
  }, ...more })
  const team = openTeam(file)
  addProject(home, 'demo')
  const ctx = context({ home, team, models: join(home, 'models.json'), routes: f.cfg.routes, deps }).of('demo')
  t.after(async () => { team.close(); await wait(100); rmSync(f.root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }) })
  let so = 100
  const s = {
    ...f, ctx, team, calls, commands: deps.calls,
    add: () => team.create('listener', { du_an: 'demo', so: ++so, tieu_de: 'Ảnh méo', noi_dung: 'Ảnh bị méo', nguon: 'telegram:' + so }),
    /** Up to the point where DEV may fix. */
    toFix() {
      const { id } = s.add(), ba = team.claim('ba', 'ba')
      team.event('ba', id, 'ro-viec', CLEAR, ba.key)
      const dev = team.claim('dev', 'dev')
      team.event('dev', id, 'de-xuat', { main: f.main, nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['src/a.tsx'], ke_hoach: PLAN }, dev.key)
      team.event('owner', id, 'duyet')
      return s.assign(id)
    },
    assign(id) {
      if (!team.machines().some(machine => machine.ten === 'A')) team.beat('A')
      const dp = team.claim('dieu-phoi', 'dp')
      team.event('dieu-phoi', id, 'giao-may', { main: f.main, may: 'A', model: 'm@high' }, dp.key)
      return id
    },
    dev: () => team.claim('dev', 'dev-A', { may: 'A' }),
    /** Up to the point where the program delivers. */
    async toDeliver() {
      const { fix } = await import('../dev.mjs'), { accept } = await import('../qa.mjs'), id = s.toFix()
      await fix(ctx, s.dev())
      await accept(ctx, team.claim('qa', 'qa'))
      return id
    },
    /** What the Owner has been told, in order. */
    told() {
      const list = []
      for (let m; (m = team.takeMessage('dieu-phoi', 'dp')); team.messageSent('dp', m.id, 'x')) list.push([m.loai, m.noi_dung])
      return list
    },
  }
  return s
}
