#!/usr/bin/env node
// What the Admin page may ask and do, one request for each start:  node owner.mjs <data file>  with JSON on stdin.
// Admin has already checked who it is and the password. Only what an Owner decides is possible here, nothing of a bot.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { refreshHandoff } from '../bots/context.mjs'
import { numbers, repeatedText } from '../bots/summary.mjs'
import { guide, installCommand, serverGuide } from '../machines/guide.mjs'
import { openMachines, SYSTEMS } from '../machines/registry.mjs'
import { Refused } from '../step-journal/note.mjs'
import { cancelLogin, githubView, removeAccount } from './github-auth.mjs'
import { notesOf, noteText } from './contracts.mjs'
import { FULL, ROLES, STATES } from './flow.mjs'
import { listProjectsDetailed, readProject, readProjectDetailed, removeProject, saveProject } from './projects.mjs'
import { readRecentResults, readSupervisorStatus, sendRequest } from './requests.mjs'
import { clearReportChallenge, CONN_NAME_RE, createReportChallenge, readOwnerSettings, readReportChallengeState, updateOwnerSettings } from './settings.mjs'
import { EVERYTHING, openTeam } from './team.mjs'
import { forgetConnection, KEY_PAGE, readLogin, readStates, REAL } from './telegram-user.mjs'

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

function settingsView(home, team) {
  try {
    const { data } = readOwnerSettings(home), states = readStates(home)
    const ket_noi = Object.entries(data.ket_noi || {}).map(([ten, cfg]) => ({
      ten,
      loai: cfg.loai,
      bot_id: cfg.bot_id ?? null,
      ten_bot: cfg.ten_bot ?? null,
      quyen_doc_nhom: cfg.quyen_doc_nhom ?? null,
      kiem_luc: cfg.kiem_luc ?? null,
      loi: team.connectionError(ten),
      ...(cfg.loai === REAL ? { ten_hien: cfg.ten_hien ?? null, so_cuoi: cfg.so_cuoi ?? null, loi: states[ten]?.loi || team.connectionError(ten),
        cho_den: states[ten]?.cho_den > Date.now() ? states[ten].cho_den : null } : {}),
    }))
    return {
      ket_noi,
      bao_cao: data.bao_cao ?? null,
      bao_cao_dang_cho: readReportChallengeState(home),
      nhat_ky: data.nhat_ky || {},
      bot_orca: data.bot_orca ?? null,
      dang_nhap_telegram: readLogin(home),
      trang_api_telegram: KEY_PAGE,
      loi: null,
    }
  } catch (error) {
    return {
      ket_noi: [],
      bao_cao: null,
      bao_cao_dang_cho: null,
      nhat_ky: {},
      bot_orca: null,
      loi: error instanceof Refused ? error.message : 'Tệp cai-dat.json bị hỏng. Không thể đọc cài đặt.',
    }
  }
}

const GITHUB_ACTIONS = {
  'gh-bat-dau': async () => sendRequest(dirname(file), { action: 'gh-bat-dau', data: {} }),
  'gh-khoa': async (_team, { khoa }) => {
    const token = typeof khoa === 'string' ? khoa.trim() : ''
    if (!token || token.length < 10 || token.length > 400 || /[\s\r\n]/.test(token)) {
      throw new Refused('data', 'Khóa GitHub không hợp lệ.')
    }
    return sendRequest(dirname(file), { action: 'gh-khoa', data: {}, secret: token })
  },
  'gh-kiem': async (_team, { id }) => sendRequest(dirname(file), { action: 'gh-kiem', data: { id } }),
  'gh-go': (team, { id }) => {
    const removed = removeAccount(dirname(file), id)
    // It is not broken but gone. The next one that breaks is told again.
    for (const what of [removed.id, ...removed.du_an]) team.connectionWorks('github:' + what)
    return removed
  },
  'gh-huy': () => cancelLogin(dirname(file)),
}

const SUPERVISOR_ACTIONS = {
  'he-chay-lai': async (_team, { bot }) => sendRequest(dirname(file), { action: 'he-chay-lai', data: { bot } }),
}

const NAME = 'Tên kết nối chỉ gồm chữ thường, số và dấu gạch ngang, bắt đầu bằng chữ cái (tối đa 31 ký tự).'
const text = value => typeof value === 'string' ? value.trim() : ''
/** Everything the Owner types for a login is secret and goes through the secret file, never through the request itself. */
const loginStep = (action, phien, secret) => {
  if (!/^[0-9a-f]{32}$/.test(phien ?? '')) throw new Refused('data', 'Thiếu mã của lượt đăng nhập. Hãy bắt đầu lại.')
  return sendRequest(dirname(file), { action, data: { phien }, secret: secret && JSON.stringify(secret) })
}

const TELEGRAM_ACTIONS = {
  'tk-them': async (_team, given) => {
    const ten = text(given.ten), api_id = text(given.api_id), api_hash = text(given.api_hash).toLowerCase(), so = '+' + text(given.so).replace(/[\s().-]/g, '').replace(/^(\+|00)/, '')
    if (!CONN_NAME_RE.test(ten)) throw new Refused('data', NAME)
    if (!/^[1-9]\d{0,9}$/.test(api_id)) throw new Refused('data', 'api_id là một số, lấy ở trang của Telegram.')
    if (!/^[0-9a-f]{32}$/.test(api_hash)) throw new Refused('data', 'api_hash gồm 32 ký tự số và chữ a đến f.')
    if (!/^\+[1-9]\d{6,14}$/.test(so)) throw new Refused('data', 'Số điện thoại phải có mã quốc gia, ví dụ +84.')
    return sendRequest(dirname(file), { action: 'tk-them', data: { ten }, secret: JSON.stringify({ api_id: Number(api_id), api_hash, so }) })
  },
  'tk-ma': async (_team, { phien, ma }) => {
    const code = text(ma).replace(/[\s-]/g, '')
    if (!/^[A-Za-z0-9]{4,12}$/.test(code)) throw new Refused('data', 'Nhập mã Telegram vừa gửi.')
    return loginStep('tk-ma', phien, { ma: code })
  },
  'tk-mat-khau': async (_team, { phien, mat_khau }) => {
    if (typeof mat_khau !== 'string' || !mat_khau || mat_khau.length > 300) throw new Refused('data', 'Nhập mật khẩu hai lớp của Telegram.')
    return loginStep('tk-mat-khau', phien, { mat_khau })
  },
  'tk-huy': async (_team, { phien }) => loginStep('tk-huy', phien, null),
  'ket-noi-them': async (_team, { ten, token }) => {
    const name = typeof ten === 'string' ? ten.trim() : ''
    if (!CONN_NAME_RE.test(name)) {
      throw new Refused('data', NAME)
    }
    const cleanToken = typeof token === 'string' ? token.trim() : ''
    if (!cleanToken || cleanToken.length > 500 || /[\s\r\n]/.test(cleanToken)) {
      throw new Refused('data', 'Token Telegram không hợp lệ.')
    }
    return sendRequest(dirname(file), {
      action: 'ket-noi-them',
      data: { ten: name },
      secret: cleanToken,
    })
  },
  'ket-noi-kiem': async (_team, { ten }) => {
    const name = typeof ten === 'string' ? ten.trim() : ''
    if (!CONN_NAME_RE.test(name)) throw new Refused('data', 'Tên kết nối không hợp lệ.')
    return sendRequest(dirname(file), { action: 'ket-noi-kiem', data: { ten: name } })
  },
  'kenh-quet': async (_team, { ten } = {}) => {
    const name = text(ten)
    if (name && !CONN_NAME_RE.test(name)) throw new Refused('data', 'Tên kết nối không hợp lệ.')
    return sendRequest(dirname(file), { action: 'kenh-quet', data: name ? { ten: name } : {} })
  },
  'ket-noi-go': async (team, { ten }) => {
    const home = dirname(file)
    const name = typeof ten === 'string' ? ten.trim() : ''
    if (!CONN_NAME_RE.test(name)) throw new Refused('data', 'Tên kết nối không hợp lệ.')
    const { data } = readOwnerSettings(home)
    if (!data.ket_noi || !Object.hasOwn(data.ket_noi, name)) {
      throw new Refused('data', `Không tìm thấy kết nối "${name}".`)
    }
    // A real account is logged out of Telegram first, and only the gate has its session.
    if (data.ket_noi[name].loai === REAL) return sendRequest(home, { action: 'ket-noi-go', data: { ten: name } })
    return { ten: name, da_go: true, tat_bao_cao: forgetConnection(home, team, name) }
  },
  'bao-cao-chon': (_team, { ket_noi }) => {
    const home = dirname(file)
    const { data } = readOwnerSettings(home)
    const conns = data.ket_noi || {}
    const name = typeof ket_noi === 'string' && ket_noi.trim() ? ket_noi.trim() : Object.keys(conns)[0] || ''
    if (!name || !Object.hasOwn(conns, name)) {
      throw new Refused('data', 'Cần thêm ít nhất một kết nối Telegram trước khi chọn nơi nhận báo cáo.')
    }
    return createReportChallenge(home, { ket_noi: name, ten_bot: conns[name]?.ten_bot, loai: conns[name]?.loai })
  },
  'bao-cao-gio': (_team, { gio }) => {
    const home = dirname(file)
    if (!Number.isInteger(gio) || gio < 0 || gio > 23) {
      throw new Refused('data', 'Giờ gửi báo cáo phải là số nguyên từ 0 đến 23.')
    }
    const { data } = readOwnerSettings(home)
    if (!data.bao_cao?.den) {
      throw new Refused('data', 'Chưa chọn nơi nhận báo cáo.')
    }
    const next = updateOwnerSettings(home, cur => ({
      ...cur,
      bao_cao: { ...cur.bao_cao, gio },
    }))
    return { bao_cao: next.bao_cao }
  },
  'bao-cao-thu': async () => sendRequest(dirname(file), { action: 'bao-cao-thu', data: {} }),
  'bao-cao-tat': () => {
    const home = dirname(file)
    clearReportChallenge(home)
    updateOwnerSettings(home, cur => ({ ...cur, bao_cao: null }))
    return { bao_cao: null }
  },
}

const PROJECT_ACTIONS = {
  'du-an-doc': async (_team, { repo }) => {
    const clean = typeof repo === 'string' ? repo.trim() : ''
    if (!/^[\w-]+\/[\w.-]+$/.test(clean)) throw new Refused('data', 'Kho mã phải có dạng "to-chuc/ten-kho".')
    return sendRequest(dirname(file), { action: 'du-an-doc', data: { repo: clean } })
  },
  'du-an-luu': (team, data) => saveProject(dirname(file), data, { team, readOwnerSettings, updateOwnerSettings }),
  'du-an-bo': (team, { ma }) => removeProject(dirname(file), ma, { team, readOwnerSettings, updateOwnerSettings }),
}

const ASKS = {
  view(team) {
    const home = dirname(file)
    const cai_dat = settingsView(home, team)
    const all = team.overview(), open = all.filter(ticket => !STATES[ticket.trang_thai].het)
    const groups = team.reviewGroups(10, 320)
    const nhom_cho = groups.map(({ du_an, du_an_cu, kenh, nhom, chi_tiet }) => ({ du_an, du_an_cu, kenh, nhom, chi_tiet,
      tin: chi_tiet.map(m => m.ma), anh: chi_tiet.reduce((sum, m) => sum + m.anh, 0), noi_dung: chi_tiet.find(m => m.noi_dung.trim())?.noi_dung || '' }))
    return { bot: Object.entries(team.queues()).map(([ma, queue]) => ({ ma, ten: ROLES[ma], ...queue })), tam_dung: team.stops(), dung_het: team.stops().some(stop => stop.bot === EVERYTHING),
      bo_chay: readSupervisorStatus(home), cai_dat, ket_qua_yeu_cau: readRecentResults(home),
      bot_orca: { tam_dung: team.stopped('bot-orca'), luc: team.botSeen() },
      ticket: [...open, ...all.filter(ticket => STATES[ticket.trang_thai].het).sort((a, b) => b.vao - a.vao).slice(0, 50)].map(brief),
      may: team.machines(), may_tram: machinesOf(), github: githubOf(), kenh: team.channels(), kenh_thay: team.unassignedChannels(), khong_ro: team.unclear(), nhom_cho, nhom_con_lai: (groups[0]?.total || 0) - groups.length, du_an: listProjectsDetailed(home, cai_dat.nhat_ky) }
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
  /** Server installation steps for macOS or Linux (works even before team.sqlite exists). */
  'huong-dan-may-chu': (_, { he }) => {
    if (!['linux', 'macos'].includes(he)) throw new Refused('data', 'Chọn Linux hoặc macOS.')
    return { he, muc: serverGuide(he) }
  },
  /** Full profile of one project for the Admin add/edit form. */
  'du-an': (team, { ma }) => {
    const home = dirname(file)
    const cai_dat = settingsView(home, team)
    return { du_an: readProjectDetailed(home, String(ma ?? ''), cai_dat.nhat_ky) }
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
    else if (Object.hasOwn(SUPERVISOR_ACTIONS, action)) return { ket_qua: await SUPERVISOR_ACTIONS[action](team, data) ?? null }
    else if (Object.hasOwn(TELEGRAM_ACTIONS, action)) return { ket_qua: await TELEGRAM_ACTIONS[action](team, data) ?? null }
    else if (Object.hasOwn(PROJECT_ACTIONS, action)) return { ket_qua: await PROJECT_ACTIONS[action](team, data) ?? null }
    else throw new Refused('data', 'Không có thao tác này.')
    return {}
  },
}

const [file] = process.argv.slice(2)
let answer, team
try {
  const ask = JSON.parse(readFileSync(0, 'utf8'))
  if (!Object.hasOwn(ASKS, ask.op)) throw new Refused('data', 'Không có yêu cầu này.')
  if (ask.op === 'huong-dan-may-chu') {
    answer = { ok: true, ...await ASKS[ask.op](null, ask) }
  } else {
    if (!file || !existsSync(file)) throw new Refused('missing', 'Chưa có dữ liệu của Agent system.') // openTeam would make an empty one
    team = openTeam(file)
    answer = { ok: true, ...await ASKS[ask.op](team, ask) }
  }
} catch (error) {
  if (!(error instanceof Refused)) console.error(error.stack)
  answer = error instanceof Refused ? { ok: false, code: error.code, message: error.message } : { ok: false, code: 'failed', message: 'Không đọc được dữ liệu của Agent system.' }
} finally {
  team?.close()
}
process.stdout.write(JSON.stringify(answer))
