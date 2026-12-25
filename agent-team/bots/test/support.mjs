// The small repository and the fakes of GĐ3's own tests, with a queue and a journal of this system around them.
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { DONE, fakes, fixture, place, png } from '../../../listener/gd2-native/test/support.mjs'
import { openTeam } from '../../core/team.mjs'
import { STEP } from '../../step-journal/note.mjs'
import { init } from '../../step-journal/store.mjs'
import { context } from '../context.mjs'

export { DONE, place, png }
export const note = (title, more = '') => `# ${title}\n${more}\n` + STEP.map(h => `\n## ${h}\n\nNội dung ${h}\n`).join('')
export const PLAN = { status: 'ready', summary: 'Sai số', findings: [{ path: 'src/a.tsx', observation: 'Số sai' }], proposed: ['Đổi số'], checks: ['Ảnh đúng'], questions: [], options: [] }
export const CLEAR = { tieu_chi: ['Ảnh giữ đúng tỷ lệ'], uu_tien: 2, do_kho: 'vua' }
const json = value => JSON.stringify(value)
export const wait = ms => new Promise(done => setTimeout(done, ms))

/** `agents`: { reproduce, propose, fix, repair, accept, live }, each gets the options of runAgent and may spoil things. */
export async function setup(t, agents = {}, more = {}) {
  const f = fixture(), home = mkdtempSync(join(f.root, 'home-')), file = join(home, 'team.sqlite')
  const calls = []
  const good = {
    reproduce: ({ ticketDir: d }) => place(d, { 'RESULT.md': '### 1. Tóm tắt\n', 'TAI-HIEN.json': json({ status: 'reproduced', summary: 'Ảnh méo', page: '/a', steps: ['Mở trang'] }), 'evidence/01.png': png() }),
    propose: ({ ticketDir: d }) => place(d, { 'PLAN.json': json(PLAN) }),
    fix: ({ ticketDir: d }) => place(d, { 'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n', 'evidence/after.png': png(2), 'journal/buoc-01.md': note('Đã sửa'), 'RESULT.json': json(DONE) }),
    repair: ({ ticketDir: d }) => place(d, { 'repo/src/a.tsx': 'const a = 11;\nconst b = 2;\n', 'journal/buoc-02.md': note('Sửa lại'), 'RESULT.json': json(DONE) }),
    accept: ({ ticketDir: d }) => place(d, { 'evidence/check.png': png(3), 'NGHIEM-THU.json': json({ status: 'pass', note: 'Đúng', criteria: [{ ok: true, seen: 'Ảnh đúng tỷ lệ' }] }) }),
    live: ({ ticketDir: d }) => place(d, { 'evidence/live.png': png(4), 'RESULT.json': json({ status: 'fixed', note: 'Đã hết lỗi' }) }),
    ...agents,
  }
  const kind = prompt => prompt.includes('QA, bước tái hiện') ? 'reproduce' : prompt.includes('DEV, bước đề xuất') ? 'propose' : prompt.includes('Hướng dẫn nghiệm thu bản sửa') ? 'accept'
    : prompt.includes('Hãy kiểm tra website thật') ? 'live' : prompt.includes('Hãy sửa theo CI') ? 'repair' : prompt.includes('vai BA') ? 'ba' : 'fix'
  const deps = fakes(f, { agent: async options => {
    const name = kind(options.prompt)
    calls.push({ name, ...options })
    await good[name](options)
    return { usage: { tokens_in: 5, tokens_out: 1 } }
  }, refresh: async ({ mirror }) => deps.sync({ mirror }), ...more })
  const team = openTeam(file)
  const ctx = context({ home, team, project: 'demo', models: join(home, 'models.json'), routes: f.cfg.routes, deps })
  await init({ home: ctx.journal, project: 'demo' })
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
      team.event('dev', id, 'de-xuat', { nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['src/a.tsx'], ke_hoach: PLAN }, dev.key)
      team.event('owner', id, 'duyet')
      return s.assign(id)
    },
    assign(id) {
      const dp = team.claim('dieu-phoi', 'dp')
      team.event('dieu-phoi', id, 'giao-may', { may: 'A', model: 'm@high' }, dp.key)
      return id
    },
    dev: () => team.claim('dev', 'dev-A', { may: 'A' }),
  }
  return s
}
