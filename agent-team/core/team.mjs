// The tickets of the five bots, in one SQLite file. Every bot has its own queue: it is the tickets in the states it works on,
// so a bot that stands still holds up nobody else. No time limits: a bot that starts again under its name gets its ticket
// back with a new key, and whatever the old process still says is refused.
import { createHash, randomBytes } from 'node:crypto'
import { DatabaseSync } from 'node:sqlite'
import { Refused } from '../step-journal/note.mjs'
import { CONTRACTS, isPeerReturn, notesOf, noteText, validate, validateNotes } from './contracts.mjs'
import { BEFORE_APPROVAL, BOT_SILENT, botCan, FULL, HOLDS_FILES, lastMachine, MERGE, MOVES, next, permission, ROLES, sharedFile, STATES } from './flow.mjs'
import { isCode } from './projects.mjs'
import { decision } from './owner-mail.mjs'
import { dayState, trackDay } from './day-state.mjs'

const SCHEMA = `
CREATE TABLE ticket (
  id INTEGER PRIMARY KEY, du_an TEXT NOT NULL, so INTEGER NOT NULL, tieu_de TEXT NOT NULL, noi_dung TEXT NOT NULL,
  nguon TEXT NOT NULL, trang_thai TEXT NOT NULL, vao INTEGER NOT NULL DEFAULT 0,
  uu_tien INTEGER NOT NULL DEFAULT 2, uu_tien_owner INTEGER NOT NULL DEFAULT 0, do_kho TEXT, tieu_chi TEXT,
  de_xuat TEXT, duyet INTEGER NOT NULL DEFAULT 0, uy_quyen INTEGER NOT NULL DEFAULT 0,
  may TEXT, model TEXT, ban_sua TEXT, pr INTEGER, commit_merge TEXT,
  vong_sua INTEGER NOT NULL DEFAULT 0, chuyen INTEGER NOT NULL DEFAULT 0,
  luot INTEGER NOT NULL DEFAULT 0, nguoi_giu TEXT, khoa TEXT, da_doc INTEGER NOT NULL DEFAULT 0, bo_sung INTEGER NOT NULL DEFAULT 0,
  UNIQUE (du_an, so)
) STRICT;
CREATE INDEX hang_cho ON ticket (trang_thai, uu_tien, vao);
CREATE TABLE nguon (ma TEXT PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES ticket) STRICT;
CREATE TABLE su_kien (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket INTEGER NOT NULL REFERENCES ticket, luc TEXT NOT NULL,
  vai TEXT NOT NULL, su_kien TEXT NOT NULL, tu TEXT, den TEXT NOT NULL, luot INTEGER NOT NULL, du_lieu TEXT NOT NULL
) STRICT;
CREATE INDEX su_kien_ticket ON su_kien (ticket, id);
CREATE TRIGGER su_kien_giu BEFORE UPDATE ON su_kien BEGIN SELECT RAISE(ABORT, 'su_kien chi ghi them'); END;
CREATE TRIGGER su_kien_con BEFORE DELETE ON su_kien BEGIN SELECT RAISE(ABORT, 'su_kien chi ghi them'); END;
CREATE TABLE tin (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket INTEGER REFERENCES ticket, den TEXT NOT NULL, loai TEXT NOT NULL,
  noi_dung TEXT NOT NULL, trang_thai TEXT NOT NULL DEFAULT 'cho', nguoi_giu TEXT, bien_nhan TEXT
) STRICT;
CREATE TABLE tam_dung (bot TEXT PRIMARY KEY, luc TEXT NOT NULL) STRICT;
CREATE TABLE ket_noi (ten TEXT PRIMARY KEY, con_tro TEXT, loi TEXT) STRICT;
CREATE TABLE kenh (ma TEXT PRIMARY KEY, du_an TEXT NOT NULL, chi_doc INTEGER NOT NULL, bat INTEGER NOT NULL, nguoi_gui TEXT) STRICT;
CREATE TABLE tin_den (
  thu_tu INTEGER PRIMARY KEY AUTOINCREMENT, kenh TEXT NOT NULL REFERENCES kenh, ma TEXT NOT NULL, nguoi TEXT NOT NULL, noi_dung TEXT NOT NULL,
  tra_loi TEXT, anh TEXT NOT NULL, trang_thai TEXT NOT NULL DEFAULT 'moi', nhom TEXT, tieu_de TEXT, ticket INTEGER REFERENCES ticket, UNIQUE (kenh, ma)
) STRICT;
CREATE TABLE may (ten TEXT PRIMARY KEY, luc INTEGER NOT NULL, tu INTEGER NOT NULL, nghi INTEGER NOT NULL DEFAULT 0) STRICT;
PRAGMA user_version = 1;`

const JSON_FIELDS = ['tieu_chi', 'de_xuat']
const SENDER = { khach: 'listener', owner: 'dieu-phoi' }
const RESULT = 'Phản ánh của bạn đã được xử lý xong và đã cập nhật trên trang. Cảm ơn bạn đã báo. Nếu vẫn thấy chưa đúng, bạn trả lời ngay tin này giúp mình nhé.'
// Earlier queues left the reply empty until Listener sent it, including results forwarded to the Owner.
const BOT_SAID = { duyet: 'Đã duyệt đề xuất', 'tra-lai': 'Đã trả lại đề xuất', 'tra-loi': 'Đã trả lời và cho làm tiếp', 'giao-may': 'Đã giao máy', 'mat-may': 'Đã lấy lại việc từ máy', 'uu-tien': 'Đã đổi ưu tiên', 'uy-quyen': 'Đã ghi nhận ủy quyền', 'thu-hoi': 'Đã thu hồi ủy quyền', dung: 'Đã dừng ticket' }
const messageText = ({ loai, noi_dung }) => !noi_dung && ['ket-qua', 'chuyen-khach'].includes(loai) ? RESULT : noi_dung
export const EVERYTHING = 'tat-ca'
const LOST = 60000, STEADY = 600000 // MM-19: silent for this long is disconnected; EC-21: back for this long before it gets work again
const SOON = 60000 // the desk tells the bot of Orca within this time, or it is not running
const sha256 = data => createHash('sha256').update(data).digest('hex')
const said = value => typeof value === 'string' && value.trim() !== ''

export function openTeam(path, { readOnly = false } = {}) {
  const db = new DatabaseSync(path, { readOnly })
  db.exec('PRAGMA busy_timeout = 60000') // a busy computer: several bots and the Owner write to the same file
  if (!readOnly) db.exec('PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA foreign_keys = ON')

  const all = (sql, ...given) => db.prepare(sql).all(...given)
  const one = (sql, ...given) => db.prepare(sql).get(...given)
  const run = (sql, ...given) => db.prepare(sql).run(...given)
  const history = id => all('SELECT * FROM su_kien WHERE ticket = ? ORDER BY id', id).map(({ du_lieu, ...event }) => ({ ...event, du_lieu: JSON.parse(du_lieu) }))
  const set = (id, change) => {
    const names = Object.keys(change)
    if (!names.length) return
    run(`UPDATE ticket SET ${names.map(name => name + ' = ?').join(', ')} WHERE id = ?`,
      ...names.map(name => JSON_FIELDS.includes(name) ? JSON.stringify(change[name]) : change[name]), id)
  }
  const log = (ticket, vai, event, from, to, data) => Number(run('INSERT INTO su_kien (ticket, luc, vai, su_kien, tu, den, luot, du_lieu) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
    ticket.id, new Date().toISOString(), vai, event, from, to, ticket.luot, JSON.stringify(data ?? {})).lastInsertRowid)
  /** All or nothing, and one writer at a time over every process. */
  function together(body, start = 'BEGIN IMMEDIATE') {
    db.exec(start)
    try {
      const result = body()
      db.exec('COMMIT')
      return result
    } catch (error) {
      try { db.exec('ROLLBACK') } catch { /* SQLite has already undone it */ }
      throw error
    }
  }
  if (readOnly) {
    const { user_version: version } = one('PRAGMA user_version')
    if (version < 1 || version > 3) {
      db.close()
      throw new Error(`Không đọc được hàng chờ phiên bản ${version}. Chọn tệp đã khởi tạo và dùng chương trình cùng phiên bản.`)
    }
  } else together(() => {
    const { user_version: version } = one('PRAGMA user_version')
    if (version === 0) db.exec(SCHEMA)
    // Sorting and creating the ticket can be different runs. Keep the notes with the pending group.
    if (version <= 1) db.exec('ALTER TABLE tin_den ADD COLUMN luu_y TEXT; PRAGMA user_version = 2;')
    if (version > 3) throw new Error(`Dữ liệu thuộc phiên bản ${version}, chương trình này chỉ đọc được đến phiên bản 3.`)
    if (version < 3) {
      // In v2 there was one addressee and one message per question. Only the last question can still be current.
      if (!one("SELECT 1 FROM pragma_table_info('tin') WHERE name = 'nguon'")) db.exec(`
        ALTER TABLE tin ADD COLUMN nguon TEXT;
        ALTER TABLE tin ADD COLUMN hoi INTEGER REFERENCES su_kien;
        UPDATE tin SET nguon = (SELECT nguon FROM ticket WHERE id = tin.ticket) WHERE den = 'khach' OR loai = 'chuyen-khach';
        UPDATE tin SET hoi = (SELECT vao FROM ticket WHERE id = tin.ticket AND trang_thai = 'cho-khach')
          WHERE loai IN ('hoi', 'chuyen-khach') AND id IN (SELECT max(id) FROM tin WHERE loai IN ('hoi', 'chuyen-khach') GROUP BY ticket);
        UPDATE tin SET trang_thai = 'huy' WHERE hoi IS NULL
          AND ((trang_thai = 'cho' AND loai = 'hoi') OR (trang_thai IN ('cho', 'dang-gui') AND loai = 'chuyen-khach' AND noi_dung <> ''));`)
      db.exec('PRAGMA user_version = 3;')
    }
    // Only set when the channel moved to another project while the message was being received.
    if (!one("SELECT 1 FROM pragma_table_info('tin_den') WHERE name = 'du_an'")) db.exec('ALTER TABLE tin_den ADD COLUMN du_an TEXT')
    // A machine that is being tried, checked again or removed gets no new ticket (MM-86, MM-89).
    if (!one("SELECT 1 FROM pragma_table_info('may') WHERE name = 'san_sang'")) db.exec('ALTER TABLE may ADD COLUMN san_sang INTEGER NOT NULL DEFAULT 1')
    // Up to when each summary for the Owner has looked, also when there was nothing to say.
    db.exec('CREATE TABLE IF NOT EXISTS da_tong_hop (loai TEXT PRIMARY KEY, luc INTEGER NOT NULL) STRICT')
    const columns = table => all('SELECT name FROM pragma_table_info(?)', table).map(column => column.name)
    const mail = columns('bot_viec')
    // Only the two legacy layouts predate expiry. Never revoke a new grant on a subsequent open.
    if (!mail.length || mail.includes('vao')) {
      run(`INSERT INTO su_kien (ticket, luc, vai, su_kien, tu, den, luot, du_lieu)
        SELECT id, ?, 'dieu-phoi', 'thu-hoi', trang_thai, trang_thai, luot, ? FROM ticket WHERE uy_quyen <> 0`, new Date().toISOString(), JSON.stringify({ ly_do: 'Nâng cấp hàng chờ. Owner cấp lại quyền nếu cần.' }))
      db.exec('UPDATE ticket SET uy_quyen = 0')
      if (mail.includes('vao')) {
        db.exec('ALTER TABLE bot_viec RENAME COLUMN vao TO yeu_cau')
        if (!mail.includes('toi')) db.exec('ALTER TABLE bot_viec ADD COLUMN toi INTEGER NOT NULL DEFAULT 0')
        else db.exec('UPDATE bot_viec SET toi = 0')
      }
    }
    if (!columns('ticket').includes('da_duyet')) {
      db.exec('ALTER TABLE ticket ADD COLUMN da_duyet INTEGER NOT NULL DEFAULT 0; UPDATE ticket SET da_duyet = duyet;')
      // Only numbered queues can still have a grant, and their program did not end it at every change of scope. A revised
      // proposal may also have cleared the approval flag. The history says what still holds.
      for (const ticket of all("SELECT * FROM ticket WHERE uy_quyen <> 0 OR id IN (SELECT ticket FROM su_kien WHERE su_kien = 'duyet')")) {
        const { given = 0, agreed } = history(ticket.id).map(permission()).at(-1) ?? {}
        if (agreed) set(ticket.id, { da_duyet: 1 })
        if (given >= ticket.uy_quyen) continue
        log(ticket, 'dieu-phoi', 'thu-hoi', ticket.trang_thai, ticket.trang_thai, { ly_do: 'Nâng cấp hàng chờ. Quyền cũ đã hết hiệu lực, Owner cấp lại nếu cần.' })
        set(ticket.id, { uy_quyen: 0 })
      }
    }
    // `lan` distinguishes an invitation sent again after the machine became unavailable from a duplicate delivery.
    db.exec('CREATE TABLE IF NOT EXISTS bot_viec (ticket INTEGER NOT NULL, yeu_cau INTEGER NOT NULL, luc INTEGER NOT NULL, toi INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (ticket, yeu_cau)) STRICT')
    if (!mail.includes('lan')) db.exec(`
      ALTER TABLE bot_viec ADD COLUMN lan INTEGER NOT NULL DEFAULT 0;
      UPDATE tin SET hoi = (SELECT vao FROM ticket WHERE id = tin.ticket AND trang_thai = 'cho-owner')
        WHERE loai = 'can-quyet' AND hoi IS NULL AND trang_thai IN ('cho', 'dang-gui')
        AND id IN (SELECT max(id) FROM tin WHERE loai = 'can-quyet' GROUP BY ticket);`)
    // From when to when (ms) the bot of Orca had a request, for the page, the reports and the numbers alike. Outside of it the Owner decides.
    db.exec('CREATE TABLE IF NOT EXISTS bot_giu (id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL, yeu_cau INTEGER NOT NULL, tu INTEGER NOT NULL, den INTEGER NOT NULL) STRICT')
    db.exec('CREATE INDEX IF NOT EXISTS bot_giu_viec ON bot_giu (ticket, yeu_cau, id)')
    if (!mail.includes('lan')) run(`INSERT INTO bot_giu (ticket, yeu_cau, tu, den)
      SELECT ticket, yeu_cau, luc, luc + ? FROM bot_viec WHERE toi = 1`, BOT_SILENT)
    trackDay(db, LOST)
    // The project a channel left, each time. Going away and coming back leaves no other trace.
    db.exec('CREATE TABLE IF NOT EXISTS doi_kenh (id INTEGER PRIMARY KEY AUTOINCREMENT, kenh TEXT NOT NULL, du_an TEXT NOT NULL) STRICT')
    // Which bot a connection stands for. Kept when the connection is removed: a name never changes to another bot.
    db.exec('CREATE TABLE IF NOT EXISTS ket_noi_bot (ten TEXT PRIMARY KEY, bot INTEGER NOT NULL) STRICT')
    // Places a bot saw messages from that are not assigned to any project yet (never stores message text, max 50 rows).
    db.exec(`CREATE TABLE IF NOT EXISTS kenh_thay (
      ma TEXT PRIMARY KEY,
      ten TEXT NOT NULL,
      loai TEXT NOT NULL,
      nguoi_thay TEXT NOT NULL DEFAULT '[]',
      lan_cuoi INTEGER NOT NULL
    ) STRICT`)
  })

  const row = id => {
    const found = one('SELECT * FROM ticket WHERE id = ?', id)
    if (!found) throw new Refused('ticket', 'Không có ticket này.')
    for (const name of JSON_FIELDS) found[name] = JSON.parse(found[name] ?? 'null')
    return found
  }
  const shown = ({ khoa, da_doc, bo_sung, da_duyet, ...ticket }) => ({ ...ticket, ten_trang_thai: STATES[ticket.trang_thai].ten })
  const tell = (id, den, loai, noi_dung = '', nguon = null, hoi = null) => run('INSERT INTO tin (ticket, den, loai, noi_dung, nguon, hoi) VALUES (?, ?, ?, ?, ?, ?)', id, den, loai, noi_dung, nguon, hoi)
  const notice = (id, kind, text, at) => {
    if (!one("SELECT 1 FROM tin WHERE ticket = ? AND den = 'owner' AND loai = ? AND noi_dung = ? AND hoi = ?", id, kind, text, at)) tell(id, 'owner', kind, text, null, at)
  }
  /** The Owner hears once for each request that the bot of Orca does not answer, whatever the reason was each time. */
  const silent = (id, text, number) => { if (!one("SELECT 1 FROM tin WHERE ticket = ? AND den = 'owner' AND loai = 'bot-im' AND hoi = ?", id, number)) tell(id, 'owner', 'bot-im', text, null, number) }
  const hold = (id, number, from, to) => run('INSERT INTO bot_giu (ticket, yeu_cau, tu, den) VALUES (?, ?, ?, ?)', id, number, from, to)
  const invite = (id, number, now) => run(`INSERT INTO bot_viec (ticket, yeu_cau, luc) VALUES (?, ?, ?)
    ON CONFLICT (ticket, yeu_cau) DO UPDATE SET luc = excluded.luc WHERE luc < 0`, id, number, now)
  const label = (id, number) => {
    const again = one('SELECT lan FROM bot_viec WHERE ticket = ? AND yeu_cau = ?', id, number)?.lan
    return String(number) + (again ? '-' + (again + 1) : '')
  }
  const current = (id, number, name) => number === team.botAsk(id) && (name === undefined || name === label(id, number))
  /** The bot of Orca does not have these requests any more, including ones still on the way. */
  const takeBack = (which, ...given) => {
    const now = Date.now()
    run(`UPDATE bot_giu SET den = max(tu, ?) WHERE den > ? AND ${which}`, now, now, ...given)
    run(`UPDATE bot_viec SET toi = 0, luc = -1, lan = lan + 1 WHERE ticket <> 0 AND luc >= 0 AND ${which}`, ...given)
  }
  // Recheck under the same write lock as the assignment or receipt. A machine may be busy and free again between desk polls.
  const withdrawIfUnavailable = (id, free) => {
    if (team.botAsked(id) && !team.botTurn(id, free)) takeBack('ticket = ? AND yeu_cau = ?', id, team.botAsk(id))
  }
  function recheckChoices() {
    for (const pending of all(`SELECT id FROM ticket t WHERE trang_thai IN ('san-sang', 'dang-chuyen') AND uy_quyen = ?
      AND EXISTS (SELECT 1 FROM bot_viec WHERE ticket = t.id AND yeu_cau >= t.vao AND luc >= 0)`, FULL)) withdrawIfUnavailable(pending.id)
  }
  // A machine may go away and return before the desk polls. Recheck only when the set of choices shrinks.
  function machineChange(change) {
    return together(() => {
      const result = change()
      if (result.changes) recheckChoices()
      return result
    })
  }
  const channelOf = ticket => ticket.nguon.slice(0, Math.max(0, ticket.nguon.lastIndexOf('/')))
  const projectOf = kenh => one('SELECT du_an FROM kenh WHERE ma = ?', kenh)?.du_an
  const wrongProject = () => new Refused('project', 'Kênh và ticket không cùng dự án.')
  const stopped = bot => Boolean(one('SELECT 1 FROM tam_dung WHERE bot IN (?, ?)', bot, EVERYTHING))
  const worker = name => { if (!said(name)) throw new Refused('worker', 'Thiếu tên của tiến trình nhận việc.') }
  const deferred = new Set() // Try the other channels first after a refusal, without reordering any channel's messages.
  const refused = new Set() // The same for single messages to the Owner: one that is refused must not hold back a decision behind it.
  const waiting = (den, name) => all("SELECT * FROM tin WHERE den = ? AND (trang_thai = 'cho' OR trang_thai = 'dang-gui' AND nguoi_giu = ?) ORDER BY id", den, name)
    .find(message => den === 'owner' ? !refused.has(message.id) && !withBot(message) : (!deferred.has(channelOf(message)) && one('SELECT bat FROM kenh WHERE ma = ?', channelOf(message))?.bat !== 0))
  /** A question the bot of Orca has, or gets in a moment, is not put to the Owner as well. It goes out when the bot does not answer. */
  const withBot = ({ loai, hoi, ticket }) => {
    if (loai !== 'can-quyet' || hoi === null) return false
    const asked = team.botAsked(ticket)
    if (asked?.toi) return team.botDecides(ticket)
    if (asked?.luc === 0 || !asked && team.botSeen() === null) return false
    return team.botTurn(ticket) !== null && Date.now() - Date.parse(one('SELECT luc FROM su_kien WHERE id = ?', hoi).luc) < SOON
  }
  // An answer can arrive while the question is being sent, or while the Owner checks a missing receipt.
  const retryState = `CASE WHEN loai = 'hoi' AND NOT EXISTS
    (SELECT 1 FROM ticket WHERE id = tin.ticket AND trang_thai = 'cho-khach' AND vao = tin.hoi) THEN 'huy' ELSE 'cho' END`

  /** The files of a ticket that is being worked on, when they are also files of this one. */
  function blockedBy(ticket) {
    // Only a repair queued directly by QA or CI still holds files. A bot resuming after a question must wait its turn.
    for (const other of all(`SELECT id, so, de_xuat FROM ticket WHERE du_an = ? AND id <> ? AND de_xuat IS NOT NULL
      AND (trang_thai IN (${HOLDS_FILES.map(() => '?').join()}) OR (trang_thai = 'san-sang' AND vong_sua > 0
        AND EXISTS (SELECT 1 FROM su_kien WHERE id = ticket.vao AND su_kien IN ('khong-dat', 'ci-loi'))))`,
      ticket.du_an, ticket.id, ...HOLDS_FILES)) {
      const path = sharedFile(ticket.de_xuat.tep, JSON.parse(other.de_xuat).tep)
      if (path) return { so: other.so, tep: path }
    }
    return null
  }

  /** The messages a new state calls for. Listener sends to the customer, Điều phối to the Owner. */
  function announce(ticket, data) {
    const why = data.cau_hoi || data.ly_do || ''
    if (ticket.nguon !== 'owner' && ['cho-khach', 'hoan-thanh'].includes(ticket.trang_thai)) {
      // One reply to the first message on each channel, including the original source of older tickets (EC-60).
      const sources = new Map([[channelOf(ticket), ticket.nguon]])
      for (const { kenh, ma } of all('SELECT kenh, ma FROM tin_den WHERE ticket = ? ORDER BY thu_tu', ticket.id)) {
        if (!sources.has(kenh)) sources.set(kenh, `${kenh}/${ma}`)
      }
      for (const source of sources.values()) {
        if (ticket.trang_thai === 'cho-khach') tell(ticket.id, 'khach', 'hoi', data.cau_hoi, source, ticket.vao)
        else tell(ticket.id, 'khach', 'ket-qua', RESULT, source)
      }
    }
    if (ticket.trang_thai === 'cho-duyet') tell(ticket.id, 'owner', 'can-duyet', noteText(notesOf(team.history(ticket.id))))
    if (ticket.trang_thai === 'cho-owner') tell(ticket.id, 'owner', 'can-quyet', why, null, ticket.vao)
    if (ticket.trang_thai === 'dang-chuyen') tell(ticket.id, 'owner', 'mat-may', why)
    if (ticket.trang_thai === 'cho-merge' && !ticket.uy_quyen) tell(ticket.id, 'owner', 'cho-merge', 'PR #' + ticket.pr)
    if (ticket.trang_thai === 'hoan-thanh') tell(ticket.id, 'owner', 'xong')
  }

  function holding({ id, key }) {
    const ticket = row(id)
    if (typeof key !== 'string' || !ticket.khoa || ticket.khoa !== sha256(key)) throw new Refused('stale', 'Lượt này không còn hiệu lực. Dừng lại, không làm tiếp.')
    return ticket
  }

  /** Something happened. The bot that took the ticket shows its key; the others only have to be the right one.
   *  `seen`: the newest entry of the history the Owner was looking at. A page that is behind must not decide on what it does not show.
   *  `taken`: the messages this is made of. They are done in the same moment, or a restart would say them once more.
   *  `vao`: the state a program was looking at. What it saw of an older fix says nothing about the present one. */
  function event(by, id, event, data = {}, key, seen, taken = [], vao) {
    const ticket = row(id)
    if (vao !== undefined && vao !== ticket.vao) throw new Refused('stale', 'Ticket vừa chuyển bước. Xem lại rồi mới ghi.')
    if (seen !== undefined && seen !== team.version(id)) throw new Refused('behind', 'Ticket vừa thay đổi. Tải lại và xem bản mới rồi mới quyết định.')
    if (key !== undefined) holding({ id, key }) // an old key is "stale", also when the state has moved on
    const { change, claimed } = next(ticket, by, event, data, isPeerReturn(event) || event === 'tra-loi' || by === 'bot-orca' ? team.history(id) : [])
    if (by === 'bot-orca' && stopped(by)) throw new Refused('stopped', 'Owner đã tạm dừng. Bot Orca không quyết định.')
    if (claimed) {
      holding({ id, key })
      if (BEFORE_APPROVAL.includes(ticket.trang_thai) && ticket.bo_sung > ticket.da_doc) throw new Refused('changed', 'Khách vừa bổ sung thông tin. Đọc lại ticket rồi mới chuyển tiếp.') // EC-69
    }
    if (event === 'bat-dau-merge' && stopped(by)) throw new Refused('stopped', 'Owner đã tạm dừng. Không merge.')
    if (event === 'giao-may') {
      const other = blockedBy(ticket)
      if (other) throw new Refused('files', `Tệp ${other.tep} đang được sửa ở ticket #${other.so}.`)
    }
    if (change.trang_thai === 'dang-lam') {
      const may = change.may ?? ticket.may
      const busy = one("SELECT so FROM ticket WHERE may = ? AND trang_thai = 'dang-lam' AND id <> ?", may, id)
      if (busy && event === 'giao-may') throw new Refused('machine', `${may} đang làm ticket #${busy.so}.`)
      // Since somebody chose it the Owner may have let it rest or removed it, or its connection may have gone (EC-21).
      const open = team.machines().some(machine => machine.ten === may && machine.on_dinh && machine.san_sang && !machine.nghi)
      if (event === 'giao-may' && !open) throw new Refused('machine', `${may} chưa sẵn sàng nhận việc hoặc chưa kết nối ổn định.`)
      // During QA or CI the machine may have taken another ticket. Keep the repair and its files in the queue, and where it was.
      if (busy || !open || event !== 'giao-may' && lastMachine(ticket) && !team.places(id).length) change.trang_thai = 'san-sang'
    }
    const den = change.trang_thai || ticket.trang_thai
    if (isPeerReturn(event) && den === 'cho-owner') {
      data = { ...data, tra: event, den: ticket.trang_thai, cau_hoi: data.ly_do + '\n' + data.cau_hoi }
      event = 'hoi-owner'
    }
    // A machine the bot leaves although it is there has not failed.
    if (event === 'mat-may' && by === 'bot-orca' && team.machines().some(machine => machine.ten === ticket.may && machine.noi)) data = { ...data, con_noi: true }
    if (event === 'mat-may' && den === 'cho-owner') data = { ...data, het_luot: true, cau_hoi: `${data.ly_do} Ticket đã chuyển máy ${MOVES} lần. Cho làm tiếp thì ticket được chọn máy khác.` }
    const at = log(ticket, by, event, ticket.trang_thai, den, data)
    // Close the old request even if the desk never polls again. A new grant gets its own number. Not before the event is written:
    // a millisecond between them would count as a wait for the Owner.
    if (ticket.uy_quyen === FULL && (change.trang_thai || event === 'uy-quyen' || change.uy_quyen === 0)) takeBack('ticket = ?', id)
    if (event === 'bo-sung') change.bo_sung = at
    if (change.trang_thai) Object.assign(change, { vao: at, nguoi_giu: null, khoa: null })
    set(id, change)
    if (change.trang_thai === 'dang-lam') recheckChoices()
    if (ticket.trang_thai === 'cho-khach' && change.trang_thai) {
      run(`UPDATE tin SET trang_thai = 'huy' WHERE ticket = ? AND trang_thai = 'cho'
        AND (loai = 'hoi' OR (loai = 'chuyen-khach' AND hoi = ?))`, id, ticket.vao)
    }
    for (const { kenh, ma, trang_thai = 'moi', nhom = null } of taken) {
      if (ticket.du_an !== projectOf(kenh) && !one("SELECT 1 FROM tin_den WHERE kenh = ? AND ma = ? AND instr(',' || du_an || ',', ',' || ? || ',')", kenh, ma, ticket.du_an)) throw wrongProject()
      if (!run("UPDATE tin_den SET trang_thai = 'xong', ticket = ? WHERE kenh = ? AND ma = ? AND trang_thai = ? AND nhom IS ? AND ticket IS NULL",
        id, kenh, ma, trang_thai, nhom).changes) throw new Refused('state', 'Tin đã được xử lý.')
    }
    const after = row(id)
    // Taking a machine away is half of a move. The other half follows in the same moment and tells of both.
    const half = by === 'bot-orca' && change.trang_thai === 'dang-chuyen'
    if (change.trang_thai && !half) announce(after, data)
    // Everything the bot decided reaches the Owner at once, with the words it says it was told.
    if (by === 'bot-orca' && !half) {
      const moved = ticket.trang_thai === 'dang-chuyen' && event === 'giao-may'
      const action = moved ? `Đã chuyển máy từ ${ticket.may} sang ${data.may}` : BOT_SAID[event] + (event === 'uy-quyen' && data.toan_bo ? ' toàn bộ' : '')
      for (const text of decision(ticket, [action, !moved && data.may, data.uu_tien && `Mức ${data.uu_tien}`, data.ly_do || data.noi_dung], data.lenh)) tell(id, 'owner', 'bot-quyet', text)
    }
    if ((ticket.duyet || ticket.da_duyet) && ['bo-sung', 'khach-tra-loi'].includes(event)) tell(id, 'owner', 'khach-bo-sung', data.noi_dung)
    return shown(after)
  }

  const team = {
    close: () => db.close(),

    /** A ticket that exists on GitHub enters the queue of BA. `nguon`: 'owner', or the channel and message it came from. */
    create(by, { du_an, so, tieu_de, noi_dung, nguon, luu_y, toan_bo }, taken = []) {
      if (!['listener', 'owner'].includes(by)) throw new Refused('role', `${ROLES[by] || by} không được tạo ticket.`)
      if (by === 'owner') nguon = 'owner'
      validate(CONTRACTS.intake.need, CONTRACTS.intake.event, { du_an, so, tieu_de, noi_dung, nguon, luu_y })
      if (by === 'listener' && nguon === 'owner') throw new Refused('role', 'Tin trên kênh không được tính là việc Owner giao.') // MM-103
      return together(() => {
        const kenh = channelOf({ nguon }), project = by === 'listener' && projectOf(kenh)
        if (project && project !== du_an) throw wrongProject()
        const known = by === 'listener' && one('SELECT ticket FROM nguon WHERE ma = ?', nguon)
        if (known && row(known.ticket).du_an !== du_an) throw wrongProject()
        let id = known?.ticket
        const same = !known && one('SELECT id, nguon, trang_thai FROM ticket WHERE du_an = ? AND so = ?', du_an, so)
        // Our issue, whose number got lost on the way back, was put into the queue by the Owner. It is the same work.
        const adopted = same && by === 'listener' && same.nguon === 'owner' && taken.length > 0
        if (adopted) {
          id = same.id
          set(id, { nguon })
          run('INSERT INTO nguon (ma, ticket) VALUES (?, ?)', nguon, id)
        } else if (!known) {
          if (same) throw new Refused('exists', `Ticket #${so} đã có trong hàng chờ.`)
          id = Number(run("INSERT INTO ticket (du_an, so, tieu_de, noi_dung, nguon, trang_thai) VALUES (?, ?, ?, ?, ?, 'dang-lam-ro')", du_an, so, tieu_de, noi_dung, nguon).lastInsertRowid)
          if (by === 'listener') run('INSERT INTO nguon (ma, ticket) VALUES (?, ?)', nguon, id)
          const full = by === 'owner' && toan_bo === true
          set(id, { vao: log(row(id), by, 'tao', null, 'dang-lam-ro', { nguon, luu_y, ...(full ? { toan_bo } : {}) }), uy_quyen: full ? FULL : 0 })
        }
        // BA must see the entire group on its first read. A retry also completes a partial creation by an older Listener.
        if (taken.length) {
          if (project !== du_an) throw wrongProject()
          const attached = all(`UPDATE tin_den SET trang_thai = 'xong', ticket = ?, nhom = NULL, tieu_de = NULL, luu_y = NULL
            WHERE kenh = ? AND nhom = ? AND trang_thai = 'tao' AND ticket IS NULL RETURNING ma`, id, kenh, nguon.slice(kenh.length + 1))
          if (attached.length !== taken.length || attached.some(({ ma }) => !taken.includes(ma))) throw new Refused('state', 'Nhóm tin vừa thay đổi.')
        }
        if (adopted) {
          if (STATES[same.trang_thai].het) tell(id, 'owner', 'tin-khong-ro', `${nguon} thuộc ticket này nhưng ticket đã kết thúc.`)
          else event('listener', id, 'bo-sung', { noi_dung, luu_y })
        }
        return { ...shown(row(id)), ...((known || adopted) && { da_co: true }) }
      })
    },

    /** The next ticket for this bot, or null. A worker does one at a time: the one it has not finished comes first.
     *  DEV fixes on a machine: with `may` it gets the tickets sent there, without it the ones that need a proposal. */
    claim(by, name, { may, skipProjects, leave = () => false } = {}) {
      worker(name)
      const states = Object.keys(STATES).filter(state => STATES[state].lam === by && (by !== 'dev' || (state === 'dang-lam') === Boolean(may)))
      if (!states.length) throw new Refused('role', `${ROLES[by] || by} không có hàng chờ.`)
      return together(() => {
        if (stopped(by)) return null
        const inStates = `trang_thai IN (${states.map(() => '?').join()})` + (may ? ' AND may = ?' : '')
        const given = [...states, ...(may ? [may] : [])]
        let waiting
        const eligible = candidate => {
          const t = row(candidate.id)
          if (skipProjects?.has(t.du_an) || leave(t) || t.trang_thai === 'san-sang' && blockedBy(t)) return false
          // A ticket that can only wait, for its own busy machine or for any at all, must not hold up the others: one of them
          // may have a machine, or a question for the Owner.
          if (by === 'dieu-phoi' && (lastMachine(t) ? team.machines().some(m => m.ten === t.may && m.noi && m.on_dinh && m.san_sang && !m.nghi && m.dang_lam !== null)
            : !team.places(t.id).length)) {
            waiting ??= candidate
            return false
          }
          return true
        }
        // A grant or another ticket may have changed what this worker can do since its last run.
        const held = one(`SELECT id FROM ticket WHERE nguoi_giu = ? AND ${inStates}`, name, ...given)
        const resume = held && (by !== 'dieu-phoi' || eligible(held))
        const found = resume ? held : all(`SELECT id FROM ticket WHERE nguoi_giu IS NULL AND ${inStates} ORDER BY uu_tien, vao`, ...given).find(eligible) ?? waiting
        if (held && held !== found) set(held.id, { nguoi_giu: null, khoa: null })
        if (!found) return null
        const key = randomBytes(24).toString('base64url'), ticket = row(found.id)
        set(ticket.id, { nguoi_giu: name, khoa: sha256(key), luot: ticket.luot + 1, da_doc: ticket.bo_sung })
        return { id: ticket.id, key, ticket: shown(row(ticket.id)) }
      })
    },

    /** The ticket as it is now, for the one that works on it. Also says that what the customer added has been read. */
    read(claim) {
      return together(() => {
        const ticket = holding(claim)
        set(ticket.id, { da_doc: ticket.bo_sung })
        return { ...shown(ticket), lich_su: team.history(ticket.id) }
      })
    },

    /** Still the one that works on it? Asked again and again while an Agent runs, so the Owner can stop it. */
    holds: ({ id, key }) => { try { return Boolean(holding({ id, key })) } catch { return false } },

    /** Something the Owner should hear that changes nothing on the ticket. Said once for each time the ticket enters a state:
     *  the bots look again every minute, and `hoi` keeps which time it was. */
    notice: (id, loai, noi_dung) => together(() => notice(id, loai, noi_dung, row(id).vao)),

    /** A summary for the Owner that belongs to no ticket, and up to when (ms) it has looked. Both together, so no time is
     *  said twice or left out. Without `text` there was nothing to say. */
    summary: (loai, to, text) => together(() => {
      if (team.summedUp(loai) >= to) return false
      run('INSERT INTO da_tong_hop (loai, luc) VALUES (?, ?) ON CONFLICT (loai) DO UPDATE SET luc = excluded.luc', loai, to)
      if (text) tell(null, 'owner', loai, text)
      return Boolean(text)
    }),
    summedUp: loai => one('SELECT luc FROM da_tong_hop WHERE loai = ?', loai)?.luc ?? null,
    firstEvent: () => { const { luc } = one('SELECT min(luc) luc FROM su_kien'); return luc && Date.parse(luc) },
    dayAt: to => dayState(db, to, LOST),
    /** The state every ticket was in at that time (ms): Map id → state. */
    statesAt: ms => new Map(all('SELECT ticket, den FROM su_kien WHERE id IN (SELECT max(id) FROM su_kien WHERE luc < ? GROUP BY ticket)', new Date(ms).toISOString()).map(({ ticket, den }) => [ticket, den])),

    /** Back into the queue, as it was: this one cannot go on now, and others can. */
    release(claim) {
      together(() => set(holding(claim).id, { nguoi_giu: null, khoa: null }))
    },

    /** Ask right before anything that cannot be undone: a PR, a merge, a message. */
    check(by, claim) {
      const ticket = holding(claim)
      if (STATES[ticket.trang_thai].lam !== by) throw new Refused('role', `Ticket không ở hàng chờ của ${ROLES[by] || by}.`)
      if (stopped(by)) throw new Refused('stopped', 'Owner đã tạm dừng. Không tạo PR, không merge, không gửi tin.')
      return shown(ticket)
    },

    /** The program may merge this ticket by itself now: the Owner allowed it for this ticket, and nothing is stopped. */
    mayMerge(id) {
      const ticket = row(id)
      return ticket.trang_thai === 'cho-merge' && ticket.uy_quyen >= MERGE && !stopped('giao')
    },

    /** Something happened, see `event` above. */
    event: (...given) => team.events([given]),
    /** Several at once, or none of them: nobody sees the ticket in between. */
    events: list => together(() => list.map((given, i) => {
      const after = event(...given)
      if (given[0] === 'bot-orca' && given[2] === 'mat-may') {
        const [by, id, action] = list[i + 1] ?? []
        if (by !== 'bot-orca' || id !== given[1] || action !== 'giao-may') throw new Refused('machine', 'Cần giao ngay cho máy khác khi chuyển việc.')
      }
      return after
    }).at(-1)),

    /** The machines that can take work now. */
    freeMachines: () => team.machines().filter(machine => machine.on_dinh && machine.san_sang && !machine.nghi && machine.dang_lam === null),
    /** Where this ticket can go now. The machine it was on comes first, and after the last move it is the only one. */
    places(id) {
      const ticket = row(id), free = team.freeMachines(), own = free.filter(machine => machine.ten === ticket.may)
      return lastMachine(ticket) ? own : [...own, ...free.filter(machine => machine.ten !== ticket.may)]
    },

    /** What the bot of Orca should decide on this ticket now: 'duyet', 'tra-loi', 'giao-may', or null when it is not its turn.
     *  Work is only for it when it can be given to somebody: `free` says whether a machine is there. */
    botTurn(id, free) {
      const ticket = row(id), event = { 'cho-duyet': 'duyet', 'cho-owner': 'tra-loi', 'san-sang': 'giao-may', 'dang-chuyen': 'giao-may' }[ticket.trang_thai]
      if (!event || ticket.uy_quyen !== FULL || stopped('bot-orca') || !botCan(ticket, event, team.history(id))) return null
      if (event !== 'giao-may') return event
      // A general free-machine hint says nothing about the one machine still allowed.
      const available = lastMachine(ticket) ? free !== false && team.places(id).length : free ?? team.places(id).length
      return available && !blockedBy(ticket) ? event : null
    },

    /** The number of what the bot of Orca is asked now: it changes with each state of the ticket and each time the Owner gives the authority. */
    botAsk: id => Math.max(row(id).vao, one("SELECT max(id) id FROM su_kien WHERE ticket = ? AND su_kien = 'uy-quyen'", id).id ?? 0),
    /** What it was asked now: { luc, toi }, or null. `toi`: the message arrived. */
    botAsked: id => one('SELECT luc, toi FROM bot_viec WHERE ticket = ? AND yeu_cau = ? AND luc >= 0', id, team.botAsk(id)) ?? null,
    // Record a send before it starts. Even before its receipt, the bot can see that its choice no longer exists.
    botRequest: (id, free, sending = false) => together(() => {
      const wants = team.botTurn(id, free)
      if (!wants) return null
      const number = team.botAsk(id), asked = team.botAsked(id)
      if (sending && !asked) invite(id, number, Date.now())
      return { wants, number, name: label(id, number), delivered: Boolean(asked?.toi) }
    }, sending ? 'BEGIN IMMEDIATE' : 'BEGIN'),
    /** What it was asked cannot be done now: no machine is left, or it was stopped. It may have looked and gone away, so it is asked
     *  anew, under another name, when it can. */
    botUnable: (id, free) => { if (team.botAsked(id)) together(() => withdrawIfUnavailable(id, free)) },
    /** Called inside claim. Bound the wait even when sending has not begun. A failed send (luc = 0) releases it immediately. */
    botWait(id, now = Date.now()) {
      const number = team.botAsk(id), asked = team.botAsked(id)
      if (!asked) {
        invite(id, number, now)
        return true
      }
      if (!asked.luc) return false
      if (now - asked.luc < BOT_SILENT) return true
      silent(id, 'Chương trình tự chọn máy cho ticket này.', number)
      return false
    },
    /** Record a receipt only after sending. A restart retries an unconfirmed request with the same number. */
    botTold: (id, number, now = Date.now(), name) => together(() => {
      if (!current(id, number, name)) return
      if (run('INSERT INTO bot_viec (ticket, yeu_cau, luc, toi) VALUES (?, ?, ?, 1) ON CONFLICT (ticket, yeu_cau) DO UPDATE SET toi = 1, luc = excluded.luc WHERE toi = 0', id, number, now).changes) {
        hold(id, number, now, now + BOT_SILENT)
        withdrawIfUnavailable(id)
      }
    }),
    botMissed: (id, number, reason, now = Date.now(), name) => together(() => {
      const wants = team.botTurn(id, true)
      if (!wants || !current(id, number, name)) return
      if (reason) {
        if (team.botAsked(id)?.toi) return
        run('INSERT INTO bot_viec (ticket, yeu_cau, luc) VALUES (?, ?, 0) ON CONFLICT (ticket, yeu_cau) DO UPDATE SET luc = 0', id, number)
        if (!one('SELECT 1 FROM bot_giu WHERE ticket = ? AND yeu_cau = ?', id, number)) hold(id, number, now, now) // from here the Owner is waited for
      }
      const fallback = wants === 'giao-may' ? 'Chương trình tự chọn máy cho ticket này.' : 'Bạn quyết trong Admin, hoặc mở lại Orca.'
      silent(id, [reason, fallback].filter(Boolean).join(' '), number)
    }),
    /** It was there: it answers with the commands of orca-bot.mjs. Looking at one ticket is no sign that it works on another. */
    botHere: (id, now = Date.now()) => together(() => {
      run('INSERT INTO bot_viec (ticket, yeu_cau, luc) VALUES (0, 0, ?) ON CONFLICT (ticket, yeu_cau) DO UPDATE SET luc = excluded.luc', now)
      const number = id && team.botAsk(id)
      if (!id || !run('UPDATE bot_viec SET luc = ? WHERE ticket = ? AND yeu_cau = ? AND toi = 1', now, id, number).changes) return
      // It goes on, or takes the request back from the Owner.
      const last = one('SELECT id, den FROM bot_giu WHERE ticket = ? AND yeu_cau = ? ORDER BY id DESC LIMIT 1', id, number)
      if (last?.den >= now) run('UPDATE bot_giu SET den = ? WHERE id = ?', now + BOT_SILENT, last.id)
      else hold(id, number, now, now + BOT_SILENT)
    }),
    /** Every time it had a request: Map "ticket yeu_cau" → [{ tu, den }], in order. */
    botHeld: () => Map.groupBy(all('SELECT * FROM bot_giu ORDER BY id'), held => held.ticket + ' ' + held.yeu_cau),
    /** It was asked and is still expected to answer. After a long silence nobody counts on it. */
    botBusy(id, now = Date.now()) {
      return Boolean(one('SELECT 1 FROM bot_giu WHERE ticket = ? AND yeu_cau = ? AND tu <= ? AND den > ?', id, team.botAsk(id), now, now))
    },
    botSeen: () => one('SELECT luc FROM bot_viec WHERE ticket = 0')?.luc ?? null,
    /** The bot decides this now, so nobody waits for the Owner. */
    botDecides: id => row(id).uy_quyen === FULL && team.botBusy(id) && team.botTurn(id) !== null,

    /** The next message to send. A restart finds what was being sent: the Owner gets it again (MM-64), a customer does not,
     *  because it may have arrived. Then the Owner is asked (MM-25). */
    takeMessage(by, name) {
      worker(name)
      const den = Object.keys(SENDER).find(to => SENDER[to] === by)
      if (!den) throw new Refused('role', `${ROLES[by] || by} không gửi tin.`)
      return together(() => {
        if (den === 'khach') for (const lost of all("SELECT id, ticket, loai, noi_dung FROM tin WHERE den = 'khach' AND trang_thai = 'dang-gui' AND nguoi_giu = ?", name)) {
          run("UPDATE tin SET trang_thai = 'khong-ro' WHERE id = ?", lost.id)
          tell(lost.ticket, 'owner', 'khong-ro-da-gui', `Tin ${lost.id}: ${messageText(lost)}`)
        }
        // A question nobody waits for any more is not passed on either, also when a report was interrupted while sending it.
        if (den === 'owner') run(`UPDATE tin SET trang_thai = 'huy' WHERE den = 'owner' AND loai = 'chuyen-khach' AND hoi IS NOT NULL
          AND (trang_thai = 'cho' OR (trang_thai = 'dang-gui' AND nguoi_giu = ?))
          AND NOT EXISTS (SELECT 1 FROM ticket WHERE id = tin.ticket AND trang_thai = 'cho-khach' AND vao = tin.hoi)`, name)
        // The same for a question to the Owner that was answered meanwhile. What the bot decided is told in a message of its own.
        if (den === 'owner') run(`UPDATE tin SET trang_thai = 'huy' WHERE den = 'owner' AND loai = 'can-quyet'
          AND (trang_thai = 'cho' OR (trang_thai = 'dang-gui' AND nguoi_giu = ?))
          AND NOT EXISTS (SELECT 1 FROM ticket WHERE id = tin.ticket AND trang_thai = 'cho-owner' AND vao = tin.hoi)`, name)
        if (den === 'khach' && stopped(by)) return null // the Owner still hears everything
        // A channel that is switched off keeps its messages, and the other channels do not wait for it (MM-101).
        let found = waiting(den, name)
        const later = den === 'khach' ? deferred : refused
        if (!found && later.size) {
          later.clear()
          found = waiting(den, name)
        }
        if (!found) return null
        run("UPDATE tin SET trang_thai = 'dang-gui', nguoi_giu = ? WHERE id = ?", name, found.id)
        const ticket = found.ticket && row(found.ticket)
        return { id: found.id, loai: found.loai, noi_dung: messageText(found), ticket: ticket && { id: ticket.id, du_an: ticket.du_an, so: ticket.so, tieu_de: ticket.tieu_de, nguon: found.nguon ?? ticket.nguon } }
      })
    },
    /** It was not sent, for sure. It waits for the next try, or goes to the Owner who can pass it on (MM-100). */
    messageNotSent(name, id, toOwner = false) {
      const message = one(`UPDATE tin SET trang_thai = ${retryState}, nguoi_giu = NULL${toOwner ? ", den = 'owner', loai = 'chuyen-khach'" : ''}
        WHERE id = ? AND nguoi_giu = ? AND trang_thai = 'dang-gui' RETURNING den, nguon, trang_thai`, id, name)
      if (!message) throw new Refused('stale', 'Tin này không còn do tiến trình này gửi.')
      if (message.den === 'khach' && message.trang_thai === 'cho') deferred.add(channelOf(message))
      return Boolean(waiting('khach', name))
    },
    /** The Owner did not get it, for sure. It stays in the queue, and what waits behind it goes first. */
    ownerNotReached(name, id) {
      if (!run("UPDATE tin SET trang_thai = 'cho', nguoi_giu = NULL WHERE id = ? AND den = 'owner' AND nguoi_giu = ? AND trang_thai = 'dang-gui'", id, name).changes) throw new Refused('stale', 'Tin này không còn do tiến trình này gửi.')
      refused.add(id)
      return Boolean(waiting('owner', name))
    },
    messageSent(name, id, bien_nhan) {
      if (!said(bien_nhan)) throw new Refused('data', 'Thiếu biên nhận của tin đã gửi.')
      if (!run("UPDATE tin SET trang_thai = 'da-gui', bien_nhan = ? WHERE id = ? AND nguoi_giu = ? AND trang_thai = 'dang-gui'", bien_nhan, id, name).changes) throw new Refused('stale', 'Tin này không còn do tiến trình này gửi.')
    },
    /** The Owner looked at the channel: the message is not there, or it is. */
    settleMessage(by, id, arrived, ma) {
      if (by !== 'owner') throw new Refused('role', 'Chỉ Owner xác nhận tin chưa rõ đã gửi hay chưa.')
      if (typeof arrived !== 'boolean') throw new Refused('data', 'Cần xác nhận tin đã tới hay chưa.')
      together(() => {
        const lost = one("SELECT nguon FROM tin WHERE id = ? AND trang_thai = 'khong-ro'", id)
        if (!lost) throw new Refused('state', 'Tin này không ở trạng thái chưa rõ.')
        let receipt = null
        if (ma !== undefined && ma !== null) {
          const kenh = channelOf(lost)
          if (!arrived || !kenh || !said(ma) || /[\s/]/.test(ma)) throw new Refused('data', 'Chỉ nhập mã tin đã tới, không kèm kênh.')
          receipt = `${kenh}/${ma}`
          if (one("SELECT 1 FROM tin WHERE den = 'khach' AND bien_nhan = ?", receipt) ||
              one('SELECT 1 FROM tin_den WHERE kenh = ? AND ma = ?', kenh, ma) || one('SELECT 1 FROM nguon WHERE ma = ?', receipt)) {
            throw new Refused('data', 'Mã tin này đã được dùng trên kênh.')
          }
        }
        // Another try is a message of its own: a page that still shows this one cannot decide about the next.
        if (!arrived) run(`INSERT INTO tin (ticket, den, loai, noi_dung, nguon, hoi) SELECT ticket, den, loai, noi_dung, nguon, hoi FROM tin WHERE id = ? AND ${retryState} = 'cho'`, id)
        run('UPDATE tin SET trang_thai = ?, bien_nhan = ?, nguoi_giu = NULL WHERE id = ?', arrived ? 'da-gui' : 'huy', receipt, id)
      })
    },

    /** Stop one bot, or everything. What is being worked on may still report, nothing new starts. */
    setStopped(by, bot, on) {
      if (by !== 'owner') throw new Refused('role', 'Chỉ Owner được tạm dừng hoặc cho chạy lại.')
      if (bot !== EVERYTHING && (!Object.hasOwn(ROLES, bot) || bot === 'owner')) throw new Refused('data', 'Không có bot này.')
      if (on) together(() => {
        run('INSERT OR IGNORE INTO tam_dung (bot, luc) VALUES (?, ?)', bot, new Date().toISOString())
        if (['bot-orca', EVERYTHING].includes(bot)) takeBack('TRUE')
      })
      else run('DELETE FROM tam_dung WHERE bot = ?', bot)
    },
    stopped,
    stops: () => all('SELECT bot, luc FROM tam_dung ORDER BY luc'),

    /** A channel the Owner assigned to a project. `ma` is the connection and the place in it, "ten:id". `nguoi_gui`: who may ask, null for all. */
    setChannel(by, { ma, du_an, chi_doc = false, bat = true, nguoi_gui = null }) {
      if (by !== 'owner') throw new Refused('role', 'Chỉ Owner được gán kênh.') // MM-99
      if (!/^[a-z0-9-]+:[^/\s]+$/.test(ma || '') || !isCode(du_an) || !(nguoi_gui === null || Array.isArray(nguoi_gui) && nguoi_gui.every(said))) throw new Refused('data', 'Kênh cần mã dạng "ket-noi:id", dự án, và danh sách người gửi hợp lệ.')
      together(() => {
        const known = projectOf(ma)
        if (known && known !== du_an && (
          one("SELECT 1 FROM tin_den WHERE kenh = ? AND trang_thai IN ('moi', 'tao', 'hoi-owner')", ma) ||
          one("SELECT 1 FROM tin WHERE instr(nguon, ?) = 1 AND trang_thai IN ('cho', 'dang-gui', 'khong-ro')", ma + '/') ||
          one(`SELECT 1 FROM ticket WHERE trang_thai NOT IN ('hoan-thanh', 'da-dung')
            AND (instr(nguon, ?) = 1 OR id IN (SELECT ticket FROM tin_den WHERE kenh = ?))`, ma + '/', ma)
        )) throw new Refused('busy', 'Kênh còn ticket mở hoặc tin chờ nên chưa đổi dự án được.')
        if (known && known !== du_an) run('INSERT INTO doi_kenh (kenh, du_an) VALUES (?, ?)', ma, known)
        run('INSERT INTO kenh (ma, du_an, chi_doc, bat, nguoi_gui) VALUES (?, ?, ?, ?, ?) ON CONFLICT (ma) DO UPDATE SET du_an = excluded.du_an, chi_doc = excluded.chi_doc, bat = excluded.bat, nguoi_gui = excluded.nguoi_gui',
          ma, du_an, Number(Boolean(chi_doc)), Number(Boolean(bat)), nguoi_gui && JSON.stringify(nguoi_gui))
        run('DELETE FROM kenh_thay WHERE ma = ?', ma)
      })
    },
    botOf: connection => one('SELECT bot FROM ket_noi_bot WHERE ten = ?', connection)?.bot ?? null,
    rememberBot: (connection, bot) => run('INSERT OR IGNORE INTO ket_noi_bot (ten, bot) VALUES (?, ?)', connection, bot),
    /** Disable every channel belonging to a removed connection and clear its error/unassigned entries. */
    disableConnectionChannels(connection) {
      if (!said(connection)) return
      const prefix = connection + ':'
      together(() => {
        run('UPDATE kenh SET bat = 0 WHERE instr(ma, ?) = 1', prefix)
        run('UPDATE ket_noi SET loi = NULL WHERE ten = ? AND loi IS NOT NULL', connection)
        run('DELETE FROM kenh_thay WHERE instr(ma, ?) = 1', prefix)
      })
    },
    /** Record a chat seen by Listener that is not assigned yet. Never stores message text. Keeps at most 50 newest places. */
    recordUnassigned({ kenh, ten = '', loai = 'nhom', nguoi = '', ten_nguoi = '', luc = Date.now() }) {
      if (!/^[a-z0-9-]+:[^/\s]+$/.test(kenh || '')) return
      const kind = loai === 'rieng' ? 'rieng' : 'nhom'
      const label = String(ten || kenh).replace(/[\r\n]+/g, ' ').trim().slice(0, 120)
      const senderId = String(nguoi || '').trim()
      const senderLabel = String(ten_nguoi || '').replace(/[\r\n]+/g, ' ').trim().slice(0, 120)
      together(() => {
        if (one('SELECT 1 FROM kenh WHERE ma = ?', kenh)) return
        const prev = one('SELECT nguoi_thay FROM kenh_thay WHERE ma = ?', kenh)
        let people = []
        if (prev?.nguoi_thay) {
          try { people = JSON.parse(prev.nguoi_thay) } catch { people = [] }
        }
        if (senderId) {
          people = [{ ma: senderId, ten: senderLabel || senderId }, ...people.filter(p => p && p.ma !== senderId)].slice(0, 20)
        }
        run(`INSERT INTO kenh_thay (ma, ten, loai, nguoi_thay, lan_cuoi) VALUES (?, ?, ?, ?, ?)
          ON CONFLICT (ma) DO UPDATE SET ten = excluded.ten, loai = excluded.loai, nguoi_thay = excluded.nguoi_thay, lan_cuoi = excluded.lan_cuoi`,
          kenh, label, kind, JSON.stringify(people), Number.isFinite(luc) ? luc : Date.now())
        run('DELETE FROM kenh_thay WHERE ma NOT IN (SELECT ma FROM kenh_thay ORDER BY lan_cuoi DESC, ma DESC LIMIT 50)')
      })
    },
    unassignedChannels: () => all('SELECT ma, ten, loai, nguoi_thay, lan_cuoi FROM kenh_thay WHERE ma NOT IN (SELECT ma FROM kenh) ORDER BY lan_cuoi DESC, ma ASC LIMIT 50')
      .map(row => ({ ma: row.ma, ten: row.ten, loai: row.loai, nguoi_thay: JSON.parse(row.nguoi_thay || '[]'), lan_cuoi: row.lan_cuoi })),
    /** The projects a channel has left, in order. */
    movesOf: kenh => all('SELECT du_an FROM doi_kenh WHERE kenh = ? ORDER BY id', kenh).map(move => move.du_an),
    channels: () => all(`SELECT kenh.*, ket_noi.loi, (SELECT count(*) FROM tin_den WHERE kenh = kenh.ma AND tin_den.trang_thai IN ('moi', 'tao', 'hoi-owner')) tin_cho
      FROM kenh LEFT JOIN ket_noi ON ket_noi.ten = substr(kenh.ma, 1, instr(kenh.ma, ':') - 1) ORDER BY kenh.ma`).map(({ nguoi_gui, chi_doc, bat, ...channel }) => ({ ...channel, chi_doc: chi_doc === 1, bat: bat === 1, nguoi_gui: JSON.parse(nguoi_gui) })),

    cursor(connection, { withRetry = false } = {}) {
      const value = one('SELECT con_tro FROM ket_noi WHERE ten = ?', connection)?.con_tro ?? null
      const saved = value?.startsWith('{"cursor":') ? JSON.parse(value) : { cursor: value }
      return withRetry ? saved : saved.cursor
    },
    /** What a connection brought. Kept together with the place to go on from, so nothing is lost or taken twice.
     *  Only from channels that are assigned and on, and from people who may ask (EC-62). */
    received(connection, messages, con_tro, { savePicture, retry } = {}) {
      return together(() => {
        let kept = 0
        for (const { kenh, ma, nguoi, noi_dung, tra_loi = null, anh = [], pictures, du_an, da_nhan } of messages) {
          const channel = one('SELECT * FROM kenh WHERE ma = ?', kenh)
          // `da_nhan`: it came while the channel was on, and only its picture took longer.
          if (!kenh.startsWith(connection + ':') || !channel || !(channel.bat || da_nhan)) continue
          // The projects of the channel from when the message was written until now. More than one when it moved before the message came, see `receive`.
          const way = du_an ? [du_an].flat() : []
          if (way.length && way.at(-1) !== channel.du_an) way.push(channel.du_an)
          const moved = way.length > 1
          if (!da_nhan && channel.nguoi_gui && !JSON.parse(channel.nguoi_gui).includes(nguoi)) continue
          if (!run('INSERT OR IGNORE INTO tin_den (kenh, ma, nguoi, noi_dung, tra_loi, anh) VALUES (?, ?, ?, ?, ?, ?)', kenh, ma, nguoi, noi_dung, tra_loi, JSON.stringify(anh)).changes) continue
          kept++
          // Check both the sender and duplicates before writing any file.
          if (pictures?.length && savePicture) run('UPDATE tin_den SET anh = ? WHERE kenh = ? AND ma = ?', JSON.stringify(pictures.map(savePicture)), kenh, ma)
          if (moved) {
            const why = way.length === 2 ? `Kênh đã chuyển từ dự án ${way[0]} sang ${way[1]} trong lúc nhận tin.` : `Kênh đã đổi dự án trong lúc nhận tin: ${way.join(' → ')}.`
            run("UPDATE tin_den SET trang_thai = 'hoi-owner', nhom = ma, luu_y = ?, du_an = ? WHERE kenh = ? AND ma = ?", JSON.stringify([why]), [...new Set(way)].filter(one => one !== channel.du_an).join(), kenh, ma)
            tell(null, 'owner', 'tin-khong-ro', `${kenh}/${ma}: ${why} Vui lòng kiểm tra trước khi chọn ticket.`)
          }
        }
        // Only a partial batch needs more than the offset. Commit both together so a restart keeps the original assignments.
        const saved = retry ? JSON.stringify({ cursor: con_tro, retry }) : con_tro
        run('INSERT INTO ket_noi (ten, con_tro) VALUES (?, ?) ON CONFLICT (ten) DO UPDATE SET con_tro = excluded.con_tro, loi = NULL', connection, saved)
        return kept
      })
    },
    /** Nothing could be kept of a batch. When it comes again its messages still belong to the projects of the first time. */
    keepRouting: (connection, cursor, retry) => run('INSERT INTO ket_noi (ten, con_tro) VALUES (?, ?) ON CONFLICT (ten) DO UPDATE SET con_tro = excluded.con_tro', connection, JSON.stringify({ cursor, retry })),
    /** A connection does not work. The Owner hears it once, until it has worked again (MM-101). `sure`: this reason replaces the known one. */
    connectionFailed(connection, loi, sure = false) {
      together(() => {
        if (team.connectionError(connection)) {
          if (sure) run('UPDATE ket_noi SET loi = ? WHERE ten = ? AND loi <> ?', loi, connection, loi)
          return
        }
        run('INSERT INTO ket_noi (ten, loi) VALUES (?, ?) ON CONFLICT (ten) DO UPDATE SET loi = excluded.loi', connection, loi)
        tell(null, 'owner', 'kenh-loi', `${connection}: ${loi}`)
      })
    },
    connectionError: connection => one('SELECT loi FROM ket_noi WHERE ten = ?', connection)?.loi ?? null,
    connectionWorks: connection => run('UPDATE ket_noi SET loi = NULL WHERE ten = ? AND loi IS NOT NULL', connection),
    /** Messages of a channel: 'moi' is not sorted yet, 'tao' becomes a ticket together with the others of its group. */
    incoming(kenh, state, { waitForIssuesOf } = {}) {
      // Until GitHub replies, the classifier cannot see this project's pending tickets. One of a channel that is off counts too: Listener looks whether GitHub has it.
      if (waitForIssuesOf && one("SELECT 1 FROM tin_den t JOIN kenh k ON k.ma = t.kenh WHERE k.du_an = ? AND t.trang_thai = 'tao'", waitForIssuesOf)) return []
      return all('SELECT * FROM tin_den WHERE kenh = ? AND trang_thai = ? ORDER BY thu_tu', kenh, state)
        .map(({ anh, luu_y, ...message }) => ({ ...message, anh: JSON.parse(anh), ...(luu_y && { luu_y: JSON.parse(luu_y) }) }))
    },
    messagesOf: ticket => all('SELECT * FROM tin_den WHERE ticket = ? ORDER BY thu_tu', ticket).map(({ anh, ...message }) => ({ ...message, anh: JSON.parse(anh) })),
    /** `ma`: one message, or a whole group. A group is decided at once: half of one would become a ticket of its own. */
    sort(kenh, ma, trang_thai, { nhom = null, tieu_de = null, ticket = null, luu_y, bao, from, fromGroup = null } = {}) {
      if (!['tao', 'xong', 'bo-qua', 'hoi-owner'].includes(trang_thai)) throw new Refused('data', 'Trạng thái tin không hợp lệ.')
      validateNotes(luu_y)
      together(() => {
        if (ticket !== null && row(ticket).du_an !== projectOf(kenh)) throw wrongProject()
        if (trang_thai === 'tao' && !one('SELECT 1 FROM kenh WHERE ma = ? AND bat = 1', kenh)) throw new Refused('channel', 'Kênh đang tắt. Bật lại kênh rồi tạo ticket mới, hoặc chọn ticket đang mở.')
        for (const code of [ma].flat()) {
          if (!run(`UPDATE tin_den SET trang_thai = ?, nhom = ?, tieu_de = ?, ticket = ?, luu_y = ? WHERE kenh = ? AND ma = ?
            AND (? IS NULL OR coalesce(nhom, ma) = ?)${from ? ' AND trang_thai = ?' : ''}`,
            trang_thai, nhom, tieu_de, ticket, luu_y?.length ? JSON.stringify(luu_y) : null, kenh, code, fromGroup, fromGroup, ...(from ? [from] : [])).changes) throw new Refused('state', 'Tin đã được xử lý.')
        }
        // A refused issue can come back to the Owner. Keep its source distinct from the unselected messages.
        if (fromGroup && fromGroup === nhom) {
          const rest = one("SELECT ma FROM tin_den WHERE kenh = ? AND nhom = ? AND trang_thai = 'hoi-owner' ORDER BY thu_tu LIMIT 1", kenh, nhom)
          if (rest) run("UPDATE tin_den SET nhom = ? WHERE kenh = ? AND nhom = ? AND trang_thai = 'hoi-owner'", rest.ma, kenh, nhom)
        }
        if (bao) tell(null, 'owner', 'tin-khong-ro', bao)
      })
    },
    /** Before groups were stored, each unresolved message was on its own. Never combine those by accident. */
    pendingGroups: () => all(`SELECT k.du_an, t.kenh, coalesce(t.nhom, t.ma) nhom, json_group_array(t.ma ORDER BY t.thu_tu) tin,
      sum(json_array_length(t.anh)) anh, group_concat(t.noi_dung, char(10) ORDER BY t.thu_tu) noi_dung
      FROM tin_den t JOIN kenh k ON k.ma = t.kenh WHERE t.trang_thai = 'hoi-owner'
      GROUP BY t.kenh, coalesce(t.nhom, t.ma) ORDER BY min(t.thu_tu)`).map(group => ({ ...group, tin: JSON.parse(group.tin) })),
    /** Only the selected messages leave the group, in the order in which they arrived. */
    resolveGroup(by, { kenh, nhom, tin, ticket, tieu_de, bo_qua }) {
      if (by !== 'owner') throw new Refused('role', 'Chỉ Owner được chọn ticket cho nhóm tin.')
      if (!said(kenh) || !said(nhom) || (bo_qua !== undefined && bo_qua !== true) || [ticket, tieu_de, bo_qua].filter(v => v !== undefined).length !== 1) {
        throw new Refused('data', 'Chọn một cách xử lý: gắn vào ticket, tạo mới hoặc bỏ qua.')
      }
      if (tin !== undefined && (!Array.isArray(tin) || !tin.length || !tin.every(said) || new Set(tin).size !== tin.length)) throw new Refused('data', 'Chọn các mã tin khác nhau trong nhóm.')
      const messages = team.incoming(kenh, 'hoi-owner').filter(m => (m.nhom ?? m.ma) === nhom && (!tin || tin.includes(m.ma)))
      if (!messages.length || (tin && messages.length !== tin.length)) throw new Refused('state', 'Tin không thuộc nhóm này hoặc đã được xử lý.')
      const { luu_y } = messages[0]
      const codes = messages.map(m => m.ma), source = { from: 'hoi-owner', fromGroup: nhom }
      if (bo_qua) return team.sort(kenh, codes, 'bo-qua', source)
      if (ticket === undefined) {
        if (!said(tieu_de) || tieu_de.trim().length > 100) throw new Refused('data', 'Nhập tiêu đề từ 1 đến 100 ký tự.')
        return team.sort(kenh, codes, 'tao', { ...source, nhom: codes[0], tieu_de: tieu_de.trim(), luu_y })
      }
      if (!Number.isInteger(ticket)) throw new Refused('data', 'Chọn ticket đang mở.')
      const current = row(ticket)
      if (current.du_an !== projectOf(kenh) && messages.some(m => !m.du_an?.split(',').includes(current.du_an))) throw wrongProject()
      if (current.nguon === 'owner' || STATES[current.trang_thai].het) throw new Refused('state', 'Chọn ticket của khách đang mở.')
      const noi_dung = messages.map(m => m.noi_dung).filter(text => text.trim()).join('\n\n') || '(chỉ có ảnh)'
      return team.event('listener', ticket, team.answers(ticket) ? 'khach-tra-loi' : 'bo-sung', { noi_dung, luu_y }, undefined, undefined, messages)
    },
    /** Would a message for this ticket answer its question? Not while the question still waits to be sent, by us or by the Owner: then
     *  it is about something earlier. A question that only waits for a channel that is off may never be sent, and BA must hear it. */
    answers(id) {
      const { trang_thai, vao } = row(id)
      if (trang_thai !== 'cho-khach') return false
      const asked = all("SELECT den, trang_thai, nguon FROM tin WHERE ticket = ? AND hoi = ? AND loai IN ('hoi', 'chuyen-khach') AND trang_thai <> 'huy'", id, vao)
      return asked.some(m => m.trang_thai !== 'cho') || !asked.some(m => m.den === 'owner' || one('SELECT bat FROM kenh WHERE ma = ?', channelOf(m))?.bat !== 0)
    },
    /** The ticket a message belongs to: one the customer sent, or one we sent. */
    ticketAt(kenh, ma) {
      const found = one('SELECT ticket FROM tin_den WHERE kenh = ? AND ma = ? AND ticket IS NOT NULL', kenh, ma) || one("SELECT ticket FROM tin WHERE den = 'khach' AND bien_nhan = ?", `${kenh}/${ma}`)
      const ticket = found && row(found.ticket)
      return ticket && ticket.du_an === projectOf(kenh) ? shown(ticket) : null
    },

    /** A machine says that it is there. */
    beat(ten, now = Date.now(), ready = true) {
      worker(ten)
      const update = () => run('INSERT INTO may (ten, luc, tu, san_sang) VALUES (?, ?, 0, ?) ON CONFLICT (ten) DO UPDATE SET tu = CASE WHEN excluded.luc - luc > ? THEN excluded.luc ELSE tu END, luc = excluded.luc, san_sang = excluded.san_sang', ten, now, Number(ready), LOST)
      if (!ready && one('SELECT san_sang FROM may WHERE ten = ?', ten)?.san_sang) machineChange(update)
      else update()
    },
    machineReady: (ten, ready) => ready ? run('UPDATE may SET san_sang = 1 WHERE ten = ?', ten)
      : machineChange(() => run('UPDATE may SET san_sang = 0 WHERE ten = ? AND san_sang = 1', ten)),
    /** It was removed. What it did stays in the history of the tickets. */
    forgetMachine: ten => machineChange(() => run('DELETE FROM may WHERE ten = ?', ten)),
    machines: (now = Date.now()) => all('SELECT * FROM may ORDER BY tu, ten').map(({ ten, luc, tu, nghi, san_sang }) => ({ ten, luc, nghi: nghi === 1, san_sang: san_sang === 1, noi: now - luc <= LOST, on_dinh: now - luc <= LOST && now - tu >= STEADY,
      dang_lam: null, du_an: null, ...one("SELECT so dang_lam, du_an FROM ticket WHERE may = ? AND trang_thai = 'dang-lam'", ten) })),
    /** Maintenance: it finishes what it has and gets nothing new. */
    restMachine(by, ten, on) {
      if (by !== 'owner') throw new Refused('role', 'Chỉ Owner được cho máy nghỉ.')
      const update = () => run('UPDATE may SET nghi = ? WHERE ten = ?', Number(Boolean(on)), ten)
      if (!(on ? machineChange(update) : update()).changes) throw new Refused('data', 'Không có máy này.')
    },
    /** Messages the Owner has to look up on the channel, see settleMessage. */
    unclear: () => all(`SELECT m.id, m.ticket, t.du_an, t.so, m.loai, m.noi_dung, m.nguon
      FROM tin m JOIN ticket t ON t.id = m.ticket WHERE m.trang_thai = 'khong-ro' ORDER BY m.id`)
      .map(message => ({ ...message, noi_dung: messageText(message) })),

    // Count every group, but fetch and clip the text only for the first page. The original messages stay intact.
    reviewGroups: (limit, chars) => all(`WITH page AS (
      SELECT kenh, coalesce(nhom, ma) nhom, min(thu_tu) pos, count(*) OVER () total, json_group_array(thu_tu) ids
      FROM tin_den WHERE trang_thai = 'hoi-owner' GROUP BY kenh, coalesce(nhom, ma) ORDER BY pos LIMIT ?
    ) SELECT k.du_an, max(m.du_an) du_an_cu, p.kenh, p.nhom, p.total, json_group_array(json_object('ma', m.ma, 'anh', json_array_length(m.anh),
      'noi_dung', CASE WHEN length(m.noi_dung) > ? THEN substr(m.noi_dung, 1, ?) || '…' ELSE m.noi_dung END) ORDER BY m.thu_tu) chi_tiet
      FROM page p JOIN kenh k ON k.ma = p.kenh JOIN json_each(p.ids) i JOIN tin_den m ON m.thu_tu = i.value
      GROUP BY p.pos ORDER BY p.pos`, limit, chars, chars).map(group => ({ ...group, chi_tiet: JSON.parse(group.chi_tiet) })),

    // Keep the version of a decision with exactly the data shown, without blocking a writer in WAL mode.
    snapshot: id => together(() => {
      const ticket = team.get(id), history = team.history(id), messages = team.messagesOf(id)
      return { ticket, history, messages, tin: messages.length }
    }, 'BEGIN'),
    // The page and its version numbers must come from the same snapshot.
    overview: () => together(() => all(`SELECT id, du_an, so, tieu_de, trang_thai, uu_tien, may, pr, nguoi_giu, uy_quyen, nguon, vao,
      (SELECT max(id) FROM su_kien WHERE ticket = t.id) AS da_xem FROM ticket t ORDER BY uu_tien, vao`)
      .map(t => ({ ...shown(t), bot: t.uy_quyen === FULL && team.botDecides(t.id) })), 'BEGIN'),
    get: id => shown(row(id)),
    /** The newest entry of its history: what somebody who decides has to have seen. */
    version: id => one('SELECT max(id) id FROM su_kien WHERE ticket = ?', id).id,
    history,
    /** The whole history of every ticket something happened to since then (ms). */
    since: from => all('SELECT * FROM su_kien WHERE ticket IN (SELECT ticket FROM su_kien WHERE luc >= ?) ORDER BY ticket, id', new Date(from).toISOString())
      .map(({ du_lieu, ...event }) => ({ ...event, du_lieu: JSON.parse(du_lieu) })),
    list: state => all('SELECT id FROM ticket' + (state ? ' WHERE trang_thai = ?' : '') + ' ORDER BY uu_tien, vao', ...(state ? [state] : [])).map(({ id }) => shown(row(id))),
    /** How many wait and how many are being worked on, for each bot. */
    queues: () => Object.fromEntries(Object.keys(ROLES).filter(bot => !['owner', 'bot-orca'].includes(bot)).map(bot => {
      const states = Object.keys(STATES).filter(state => STATES[state].lam === bot)
      const count = where => states.length ? one(`SELECT count(*) n FROM ticket WHERE trang_thai IN (${states.map(() => '?').join()}) AND nguoi_giu ${where}`, ...states).n : 0
      const den = Object.keys(SENDER).find(to => SENDER[to] === bot)
      return [bot, { cho: count('IS NULL'), dang_lam: count('IS NOT NULL'), tin_cho_gui: den ? one("SELECT count(*) n FROM tin WHERE den = ? AND trang_thai = 'cho'", den).n : 0, tam_dung: stopped(bot) }]
    })),
  }
  return team
}
