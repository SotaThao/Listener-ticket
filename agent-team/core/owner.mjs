#!/usr/bin/env node
// What the Admin page may ask and do, one request for each start:  node owner.mjs <data file>  with JSON on stdin.
// Admin has already checked who it is and the password. Only what an Owner decides is possible here, nothing of a bot.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { refreshHandoff } from '../bots/context.mjs'
import { numbers, repeatedText } from '../bots/summary.mjs'
import { guide, installCommand } from '../machines/guide.mjs'
import { openMachines, SYSTEMS } from '../machines/registry.mjs'
import { Refused } from '../step-journal/note.mjs'
import { cancelLogin, checkAccount, githubView, removeAccount, saveToken, startLogin } from './github-auth.mjs'
import { notesOf, noteText } from './contracts.mjs'
import { FULL, ROLES, STATES } from './flow.mjs'
import { listProjects, readProject } from './projects.mjs'
import { EVERYTHING, openTeam } from './team.mjs'

const EVENTS = ['duyet', 'tra-lai', 'tra-loi', 'uu-tien', 'uy-quyen', 'thu-hoi', 'dung']
/** Work is only taken for a project we know: the bots could do nothing with the rest. */
const known = ma => readProject(dirname(file), String(ma ?? ''))
const brief = ({ da_xem, bot, id, du_an, so, tieu_de, trang_thai, ten_trang_thai, uu_tien, may, pr, nguoi_giu, uy_quyen, nguon }) => ({ id, du_an, so, tieu_de, trang_thai, ten_trang_thai, uu_tien, may, pr, nguoi_giu, uy_quyen: uy_quyen > 0, toan_bo: uy_quyen === FULL, khach: nguon !== 'owner',
  da_xem, bot }) // `bot`: the bot of Orca is deciding this now

/** The history on the page is for looking back. Long texts in it must not keep the whole ticket from being shown. Only the words the
 *  bot of Orca says it was told stay whole: the Owner compares them. */
const clipped = value => typeof value === 'string' ? value.length > 2000 ? value.slice(0, 2000) + '…' : value
  : Array.isArray(value) ? value.map(clipped) : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).map(([name, item]) => [name, name === 'lenh' ? item : clipped(item)])) : value

/** The machines are in a file of their own. A fault there takes only their card from the page. */
function withMachines(body) {
  const machines = openMachines(join(dirname(file), 'machines.sqlite'))
  try { return body(machines) } finally { machines.close() }
}
function machinesOf() {
  if (!existsSync(join(dirname(file), 'machines.sqlite'))) return { cong: { dia_chi: null, chay: false }, ds: [] }
  try { return withMachines(machines => ({ cong: machines.gate(), ds: machines.list() })) } catch (error) {
    console.error(error.stack)
    return { cong: { dia_chi: null, chay: false }, ds: [], loi: 'Chưa đọc được dữ liệu máy trạm. Việc nhận tin và ticket không bị ảnh hưởng.' }
  }
}
const MACHINE = {
  'may-them': (machines, data) => {
    const { dia_chi, chay } = machines.gate()
    if (!chay) throw new Refused('gate', 'Cổng máy trên máy chủ chưa chạy, nên máy mới chưa kết nối được.')
    return { lenh: installCommand(data.he, dia_chi, machines.add(data)), phut: 15 }
  },
  'may-huy': (machines, { may }) => machines.cancel(may),
  'may-duyet': (machines, { may }) => machines.approve(may),
  'may-kiem': (machines, { may }) => machines.recheck(may),
  'may-tai-khoan': (machines, { may, tai_khoan, tat }) => machines.account(may, String(tai_khoan ?? ''), tat === true),
  'may-go': (machines, { may, ngay }) => machines.remove(may, ngay === true),
}

function githubOf() {
  try { return githubView(dirname(file)) } catch (error) {
    console.error(error.stack)
    return { dang_nhap: null, ds: [], du_an: [], loi: 'Chưa đọc được kết nối GitHub. Việc nhận tin và ticket không bị ảnh hưởng.' }
  }
}

const GITHUB_ACTIONS = {
  'gh-bat-dau': async () => startLogin(dirname(file), { team: resolve(file) }),
  'gh-khoa': async (team, { khoa }) => {
    const saved = await saveToken(dirname(file), khoa)
    for (const ma of saved.du_an_ghi) team.connectionWorks('github:' + ma)
    return saved
  },
  'gh-kiem': async (team, { id }) => {
    const checked = await checkAccount(dirname(file), id)
    if (checked.mang) throw new Refused('network', checked.loi)
    if (checked.doi) throw new Refused('behind', 'Tài khoản vừa được gỡ, kết nối lại hoặc kiểm bởi lượt khác. Tải lại trang để xem kết quả mới.')
    if (checked.trang_thai === 'ok') {
      team.connectionWorks('github:' + checked.id)
      for (const ma of checked.du_an_ghi || []) team.connectionWorks('github:' + ma)
    }
    return checked
  },
  'gh-go': (team, { id }) => {
    const removed = removeAccount(dirname(file), id)
    // It is not broken but gone. The next one that breaks is told again.
    for (const what of [removed.id, ...removed.du_an]) team.connectionWorks('github:' + what)
    return removed
  },
  'gh-huy': () => cancelLogin(dirname(file)),
}

const ASKS = {
  view(team) {
    const all = team.overview(), open = all.filter(ticket => !STATES[ticket.trang_thai].het)
    const groups = team.reviewGroups(10, 320)
    const nhom_cho = groups.map(({ du_an, du_an_cu, kenh, nhom, chi_tiet }) => ({ du_an, du_an_cu, kenh, nhom, chi_tiet,
      tin: chi_tiet.map(m => m.ma), anh: chi_tiet.reduce((sum, m) => sum + m.anh, 0), noi_dung: chi_tiet.find(m => m.noi_dung.trim())?.noi_dung || '' }))
    return { bot: Object.entries(team.queues()).map(([ma, queue]) => ({ ma, ten: ROLES[ma], ...queue })), tam_dung: team.stops(), dung_het: team.stops().some(stop => stop.bot === EVERYTHING),
      bot_orca: { tam_dung: team.stopped('bot-orca'), luc: team.botSeen() },
      ticket: [...open, ...all.filter(ticket => STATES[ticket.trang_thai].het).sort((a, b) => b.vao - a.vao).slice(0, 50)].map(brief),
      may: team.machines(), may_tram: machinesOf(), github: githubOf(), kenh: team.channels(), khong_ro: team.unclear(), nhom_cho, nhom_con_lai: (groups[0]?.total || 0) - groups.length, du_an: listProjects(dirname(file)) }
  },
  ticket(team, { id }) {
    const { ticket, history, tin } = team.snapshot(id)
    refreshHandoff({ home: dirname(file), team }, ticket)
    // Admin already displays the proposed change. Add the notes only to this view, never to the approved plan.
    ticket.luu_y = notesOf(history)
    if (ticket.de_xuat && ticket.luu_y.length) ticket.de_xuat.cach_sua += '\n\n' + noteText(ticket.luu_y)
    return { ticket, lich_su: history.slice(-200).map(event => ({ ...event, du_lieu: clipped(event.du_lieu), ten_vai: ROLES[event.vai], ten_den: STATES[event.den].ten })), da_xem: history.at(-1).id, tin }
  },
  /** The steps for one system, with the results of the machine that is being added when it is named. */
  'huong-dan': (_, { he }) => {
    if (!Object.hasOwn(SYSTEMS, he)) throw new Refused('data', 'Chọn Windows, Linux hoặc macOS.')
    return { he, muc: guide(he) }
  },
  /** Only on request: it reads the history of every ticket of the period. */
  kpi(team, { ngay }) {
    if (![7, 30, 90].includes(ngay)) throw new Refused('data', 'Chọn 7, 30 hoặc 90 ngày.')
    const now = Date.now()
    const found = numbers({ home: dirname(file), team }, now - ngay * 86400000, now)
    return { ngay, so_lieu: { ...found, lap_lai: found.lap_lai.map(item => ({ ...item, ten: repeatedText(item) })) } }
  },
  async do(team, { action, id, data = {}, seen, actor }) {
    if (typeof data !== 'object' || data === null) throw new Refused('data', 'Dữ liệu không hợp lệ.')
    if (EVENTS.includes(action)) {
      if (!Number.isInteger(seen)) throw new Refused('data', 'Thiếu phiên bản đang xem.')
      const ticket = team.event('owner', id, action, { ...data, nguoi: String(actor || '') }, undefined, seen)
      refreshHandoff({ home: dirname(file), team }, ticket)
    } else if (action === 'uy-quyen-nhanh') {
      // Several at once with one password. All of them or none, and none that is already over.
      // Each with the version that was on the page: the Owner gives it for what they have seen.
      const list = Array.isArray(data.ds) ? data.ds : []
      if (!list.length || list.length > 50 || !list.every(item => Number.isInteger(item?.id) && Number.isInteger(item.da_xem)) || new Set(list.map(item => item.id)).size < list.length) throw new Refused('data', 'Chọn 1 đến 50 ticket.')
      try {
        team.events(list.map(item => ['owner', item.id, 'uy-quyen', { toan_bo: true, nguoi: String(actor || '') }, undefined, item.da_xem]))
      } catch (error) {
        if (error.code === 'behind') throw new Refused('behind', 'Có ticket vừa thay đổi. Chưa cấp quyền cho ticket nào. Đóng hộp thoại, xem lại danh sách rồi chọn lại.')
        throw error
      }
      for (const { id: one } of list) refreshHandoff({ home: dirname(file), team }, team.get(one))
    } else if (action === 'tam-dung' || action === 'chay-lai') team.setStopped('owner', data.bot, action === 'tam-dung')
    else if (action === 'kenh') { if (data.bat !== false) known(data.du_an); team.setChannel('owner', data) }
    else if (action === 'may-nghi') team.restMachine('owner', data.may, data.nghi)
    else if (action === 'tin') team.settleMessage('owner', data.tin, data.da_toi, data.ma_tin)
    else if (action === 'nhom') {
      const ticket = team.resolveGroup('owner', data)
      if (ticket) refreshHandoff({ home: dirname(file), team }, ticket)
    }
    else if (action === 'tao') { // The full authority is asked for apart, with the password again.
      known(data.du_an)
      return { id: team.create('owner', { ...data, toan_bo: false }).id }
    }
    else if (Object.hasOwn(MACHINE, action)) return { ket_qua: withMachines(machines => MACHINE[action](machines, data)) ?? null }
    else if (Object.hasOwn(GITHUB_ACTIONS, action)) return { ket_qua: await GITHUB_ACTIONS[action](team, data) ?? null }
    else throw new Refused('data', 'Không có thao tác này.')
    return {}
  },
}

const [file] = process.argv.slice(2)
let answer, team
try {
  if (!file || !existsSync(file)) throw new Refused('missing', 'Chưa có dữ liệu của hệ năm bot.') // openTeam would make an empty one
  const ask = JSON.parse(readFileSync(0, 'utf8'))
  if (!Object.hasOwn(ASKS, ask.op)) throw new Refused('data', 'Không có yêu cầu này.')
  team = openTeam(file)
  answer = { ok: true, ...await ASKS[ask.op](team, ask) }
} catch (error) {
  if (!(error instanceof Refused)) console.error(error.stack)
  answer = error instanceof Refused ? { ok: false, code: error.code, message: error.message } : { ok: false, code: 'failed', message: 'Không đọc được dữ liệu của hệ năm bot.' }
} finally {
  team?.close()
}
process.stdout.write(JSON.stringify(answer))
