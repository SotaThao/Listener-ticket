// The projects the bots may work on. The bots are roles and know no project; every ticket names one, and this is where it
// is looked up. A project is two files with its code as the name: <ma>.json says where it is and what may be done there,
// <ma>.md tells the Agents about it. A project that must not be public has its files in <home>/projects; those come first.
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { Refused } from '../step-journal/note.mjs'

export const isCode = value => typeof value === 'string' && /^[a-z][a-z0-9-]{0,40}$/.test(value)
const SHIPPED = join(dirname(fileURLToPath(import.meta.url)), '..', 'projects')
const said = value => typeof value === 'string' && value.trim() !== ''
const command = value => Array.isArray(value) && value.length > 0 && value.every(said)
const inside = value => said(value) && !/^[/\\]|\\|:/.test(value) && !value.split('/').includes('..')
const site = value => said(value) && /^https:\/\/[^\s"'`]+$/.test(value)

/** Read again for every ticket, so a project can be added or changed while the bots run. */
export function readProject(home, ma) {
  const folder = isCode(ma) && [join(home, 'projects'), SHIPPED].find(place => existsSync(join(place, ma + '.json')))
  if (!folder) throw new Refused('project', `Không có hồ sơ của dự án "${ma}".`)
  const need = (right, what) => { if (!right) throw new Refused('project', `Hồ sơ dự án "${ma}" thiếu hoặc sai: ${what}.`) }
  let given
  try { given = JSON.parse(readFileSync(join(folder, ma + '.json'), 'utf8')) } catch { /* said below */ }
  need(given && typeof given === 'object' && !Array.isArray(given), 'tệp .json không đọc được')
  const { ten, repo, ma_repo, trang_that, tep, cai_dat = null, chuan_bi = [], kiem_tra, phat_hanh } = given
  need(said(ten), 'ten')
  need(/^[\w-]+\/[\w.-]+$/.test(repo || ''), 'repo')
  need(Number.isInteger(ma_repo), 'ma_repo')
  need(site(trang_that), 'trang_that')
  const patterns = {}
  for (const name of ['duoc_sua', 'khong_tu_sua', 'kiem_thu_moi', 'bo_qua', 'tu_sinh']) {
    const source = tep?.[name] ?? '(?!)' // left out: matches nothing
    try { patterns[name] = new RegExp(`^(?:${source})$`) } catch { /* said below */ }
    need(said(source) && patterns[name], 'tep.' + name)
  }
  need(said(tep?.duoc_sua), 'tep.duoc_sua')
  need(cai_dat === null || inside(cai_dat.khoa) && command(cai_dat.can) && cai_dat.can.every(inside) && command(cai_dat.lenh) && inside(cai_dat.ra), 'cai_dat')
  need(Array.isArray(chuan_bi) && chuan_bi.every(command), 'chuan_bi')
  need(Array.isArray(kiem_tra) && kiem_tra.length > 0 && kiem_tra.every(check => said(check?.ten) && command(check.lenh)), 'kiem_tra')
  need(Number.isInteger(phat_hanh?.workflow_id) && ['workflow', 'job', 'buoc_dua_len', 'buoc_kiem'].every(name => said(phat_hanh[name])) && site(phat_hanh.phien_ban), 'phat_hanh')
  need(phat_hanh.repo === undefined || phat_hanh.repo === repo, 'phat_hanh.repo khác repo của dự án')
  const about = join(folder, ma + '.md')
  need(existsSync(about), `tệp ${ma}.md`)
  return { ma, ten, repo, ma_repo, trang_that, tep: patterns, cai_dat, chuan_bi, kiem_tra, mo_ta: readFileSync(about, 'utf8').trim(), remote: `https://github.com/${repo}.git`,
    github: { ...phat_hanh, repo, kiem_thu_moi: tep.kiem_thu_moi ?? '(?!)' } }
}

/** All of them for the Admin page. One with a mistake is shown with it and hides no other. */
export function listProjects(home) {
  const names = [join(home, 'projects'), SHIPPED].flatMap(place => existsSync(place) ? readdirSync(place) : []).filter(name => name.endsWith('.json')).map(name => name.slice(0, -5))
  return [...new Set(names)].sort().map(ma => {
    try { const { ten, repo } = readProject(home, ma); return { ma, ten, repo } } catch (error) {
      if (!(error instanceof Refused)) throw error
      return { ma, ten: ma, loi: error.message }
    }
  })
}
