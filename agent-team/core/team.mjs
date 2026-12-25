// The tickets of the five bots, in one SQLite file. Every bot has its own queue: it is the tickets in the states it works on,
// so a bot that stands still holds up nobody else. No time limits: a bot that starts again under its name gets its ticket
// back with a new key, and whatever the old process still says is refused.
import { createHash, randomBytes } from 'node:crypto'
import { DatabaseSync } from 'node:sqlite'
import { Refused } from '../step-journal/note.mjs'
import { BEFORE_APPROVAL, HOLDS_FILES, next, ROLES, sharedFile, STATES } from './flow.mjs'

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
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket INTEGER NOT NULL REFERENCES ticket, den TEXT NOT NULL, loai TEXT NOT NULL,
  noi_dung TEXT NOT NULL, trang_thai TEXT NOT NULL DEFAULT 'cho', nguoi_giu TEXT, bien_nhan TEXT
) STRICT;
CREATE TABLE tam_dung (bot TEXT PRIMARY KEY) STRICT;
PRAGMA user_version = 1;`

const JSON_FIELDS = ['tieu_chi', 'de_xuat']
const SENDER = { khach: 'listener', owner: 'dieu-phoi' }
export const EVERYTHING = 'tat-ca'
const sha256 = data => createHash('sha256').update(data).digest('hex')
const said = value => typeof value === 'string' && value.trim() !== ''

export function openTeam(path) {
  const db = new DatabaseSync(path)
  db.exec('PRAGMA busy_timeout = 10000; PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA foreign_keys = ON')

  const all = (sql, ...given) => db.prepare(sql).all(...given)
  const one = (sql, ...given) => db.prepare(sql).get(...given)
  const run = (sql, ...given) => db.prepare(sql).run(...given)
  /** All or nothing, and one writer at a time over every process. */
  function together(body) {
    db.exec('BEGIN IMMEDIATE')
    try {
      const result = body()
      db.exec('COMMIT')
      return result
    } catch (error) {
      try { db.exec('ROLLBACK') } catch { /* SQLite has already undone it */ }
      throw error
    }
  }
  together(() => {
    const { user_version: version } = one('PRAGMA user_version')
    if (version === 0) db.exec(SCHEMA)
    else if (version !== 1) throw new Error(`Dữ liệu thuộc phiên bản ${version}, chương trình này chỉ đọc được phiên bản 1.`)
  })

  const row = id => {
    const found = one('SELECT * FROM ticket WHERE id = ?', id)
    if (!found) throw new Refused('ticket', 'Không có ticket này.')
    for (const name of JSON_FIELDS) found[name] = JSON.parse(found[name] ?? 'null')
    return found
  }
  const shown = ({ khoa, da_doc, bo_sung, ...ticket }) => ({ ...ticket, ten_trang_thai: STATES[ticket.trang_thai].ten })
  const set = (id, change) => {
    const names = Object.keys(change)
    if (!names.length) return
    run(`UPDATE ticket SET ${names.map(name => name + ' = ?').join(', ')} WHERE id = ?`,
      ...names.map(name => JSON_FIELDS.includes(name) ? JSON.stringify(change[name]) : change[name]), id)
  }
  const log = (ticket, vai, event, from, to, data) => Number(run('INSERT INTO su_kien (ticket, luc, vai, su_kien, tu, den, luot, du_lieu) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
    ticket.id, new Date().toISOString(), vai, event, from, to, ticket.luot, JSON.stringify(data ?? {})).lastInsertRowid)
  const tell = (id, den, loai, noi_dung = '') => run('INSERT INTO tin (ticket, den, loai, noi_dung) VALUES (?, ?, ?, ?)', id, den, loai, noi_dung)
  const stopped = bot => Boolean(one('SELECT 1 FROM tam_dung WHERE bot IN (?, ?)', bot, EVERYTHING))
  const worker = name => { if (!said(name)) throw new Refused('worker', 'Thiếu tên của tiến trình nhận việc.') }

  /** The files of a ticket that is being worked on, when they are also files of this one. */
  function blockedBy(ticket) {
    for (const other of all(`SELECT id, so, de_xuat FROM ticket WHERE du_an = ? AND id <> ? AND de_xuat IS NOT NULL AND trang_thai IN (${HOLDS_FILES.map(() => '?').join()})`,
      ticket.du_an, ticket.id, ...HOLDS_FILES)) {
      const path = sharedFile(ticket.de_xuat.tep, JSON.parse(other.de_xuat).tep)
      if (path) return { so: other.so, tep: path }
    }
    return null
  }

  /** The messages a new state calls for. Listener sends to the customer, Điều phối to the Owner. */
  function announce(ticket, data) {
    const customer = ticket.nguon !== 'owner'
    const why = data.cau_hoi || data.ly_do || ''
    if (ticket.trang_thai === 'cho-khach') tell(ticket.id, 'khach', 'hoi', data.cau_hoi)
    if (ticket.trang_thai === 'cho-duyet') tell(ticket.id, 'owner', 'can-duyet')
    if (ticket.trang_thai === 'cho-owner') tell(ticket.id, 'owner', 'can-quyet', why)
    if (ticket.trang_thai === 'dang-chuyen') tell(ticket.id, 'owner', 'mat-may', why)
    if (ticket.trang_thai === 'cho-merge' && !ticket.uy_quyen) tell(ticket.id, 'owner', 'cho-merge', 'PR #' + ticket.pr)
    if (ticket.trang_thai === 'hoan-thanh') {
      tell(ticket.id, 'owner', 'xong')
      if (customer) tell(ticket.id, 'khach', 'ket-qua')
    }
  }

  function holding({ id, key }) {
    const ticket = row(id)
    if (typeof key !== 'string' || !ticket.khoa || ticket.khoa !== sha256(key)) throw new Refused('stale', 'Lượt này không còn hiệu lực. Dừng lại, không làm tiếp.')
    return ticket
  }

  const team = {
    close: () => db.close(),

    /** A ticket that exists on GitHub enters the queue of BA. `nguon`: 'owner', or the channel and message it came from. */
    create(by, { du_an, so, tieu_de, noi_dung, nguon }) {
      if (!['listener', 'owner'].includes(by)) throw new Refused('role', `${ROLES[by] || by} không được tạo ticket.`)
      if (by === 'owner') nguon = 'owner'
      if (![du_an, tieu_de, noi_dung, nguon].every(said) || !Number.isInteger(so) || so < 1) throw new Refused('data', 'Ticket cần dự án, số, tiêu đề, nội dung và nguồn.')
      if (by === 'listener' && nguon === 'owner') throw new Refused('role', 'Tin trên kênh không được tính là việc Owner giao.') // MM-103
      return together(() => {
        const known = by === 'listener' && one('SELECT ticket FROM nguon WHERE ma = ?', nguon)
        if (known) return { ...shown(row(known.ticket)), da_co: true }
        if (one('SELECT 1 FROM ticket WHERE du_an = ? AND so = ?', du_an, so)) throw new Refused('exists', `Ticket #${so} đã có trong hàng chờ.`)
        const id = Number(run("INSERT INTO ticket (du_an, so, tieu_de, noi_dung, nguon, trang_thai) VALUES (?, ?, ?, ?, ?, 'dang-lam-ro')", du_an, so, tieu_de, noi_dung, nguon).lastInsertRowid)
        if (by === 'listener') run('INSERT INTO nguon (ma, ticket) VALUES (?, ?)', nguon, id)
        set(id, { vao: log(row(id), by, 'tao', null, 'dang-lam-ro', { nguon }) })
        return shown(row(id))
      })
    },

    /** The next ticket for this bot, or null. A worker does one at a time: the one it has not finished comes first.
     *  DEV fixes on a machine: with `may` it gets the tickets sent there, without it the ones that need a proposal. */
    claim(by, name, { may, du_an } = {}) {
      worker(name)
      const states = Object.keys(STATES).filter(state => STATES[state].lam === by && (by !== 'dev' || (state === 'dang-lam') === Boolean(may)))
      if (!states.length) throw new Refused('role', `${ROLES[by] || by} không có hàng chờ.`)
      return together(() => {
        if (stopped(by)) return null
        const inStates = `trang_thai IN (${states.map(() => '?').join()})` + (may ? ' AND may = ?' : '') + (du_an ? ' AND du_an = ?' : '')
        const given = [...states, ...(may ? [may] : []), ...(du_an ? [du_an] : [])]
        const found = one(`SELECT id FROM ticket WHERE nguoi_giu = ? AND ${inStates}`, name, ...given)
          || all(`SELECT id FROM ticket WHERE nguoi_giu IS NULL AND ${inStates} ORDER BY uu_tien, vao`, ...given)
            .find(({ id }) => { const t = row(id); return t.trang_thai !== 'san-sang' || !blockedBy(t) })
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

    /** Something the Owner should hear that changes nothing on the ticket. Said once until it has been sent. */
    notice(id, loai, noi_dung) {
      together(() => {
        if (!one("SELECT 1 FROM tin WHERE ticket = ? AND den = 'owner' AND loai = ? AND noi_dung = ? AND trang_thai <> 'da-gui'", row(id).id, loai, noi_dung)) tell(id, 'owner', loai, noi_dung)
      })
    },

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
      return ticket.trang_thai === 'cho-merge' && ticket.uy_quyen === 1 && !stopped('giao')
    },

    /** Something happened. The bot that took the ticket shows its key; the others only have to be the right one.
     *  `seen`: the newest entry of the history the Owner was looking at. A page that is behind must not decide on what it does not show. */
    event(by, id, event, data = {}, key, seen) {
      return together(() => {
        const ticket = row(id)
        if (seen !== undefined && seen !== one('SELECT max(id) id FROM su_kien WHERE ticket = ?', id).id) throw new Refused('behind', 'Ticket vừa thay đổi. Tải lại và xem bản mới rồi mới quyết định.')
        if (key !== undefined) holding({ id, key }) // an old key is "stale", also when the state has moved on
        const { change, claimed } = next(ticket, by, event, data)
        if (claimed) {
          holding({ id, key })
          if (BEFORE_APPROVAL.includes(ticket.trang_thai) && ticket.bo_sung > ticket.da_doc) throw new Refused('changed', 'Khách vừa bổ sung thông tin. Đọc lại ticket rồi mới chuyển tiếp.') // EC-69
        }
        if (event === 'giao-may') {
          const other = blockedBy(ticket)
          if (other) throw new Refused('files', `Tệp ${other.tep} đang được sửa ở ticket #${other.so}.`)
          const busy = one("SELECT so FROM ticket WHERE may = ? AND trang_thai = 'dang-lam' AND id <> ?", data.may, id)
          if (busy) throw new Refused('machine', `${data.may} đang làm ticket #${busy.so}.`) // MM-10
        }
        const den = change.trang_thai || ticket.trang_thai
        const at = log(ticket, by, event, ticket.trang_thai, den, data)
        if (event === 'bo-sung') change.bo_sung = at
        if (change.trang_thai) Object.assign(change, { vao: at, nguoi_giu: null, khoa: null })
        set(id, change)
        const after = row(id)
        if (change.trang_thai) announce(after, data)
        else if (event === 'bo-sung' && ticket.duyet) tell(id, 'owner', 'khach-bo-sung', data.noi_dung)
        return shown(after)
      })
    },

    /** The next message to send. A restart finds what was being sent: the Owner gets it again (MM-64), a customer does not,
     *  because it may have arrived. Then the Owner is asked (MM-25). */
    takeMessage(by, name) {
      worker(name)
      const den = Object.keys(SENDER).find(to => SENDER[to] === by)
      if (!den) throw new Refused('role', `${ROLES[by] || by} không gửi tin.`)
      return together(() => {
        if (den === 'khach') for (const lost of all("SELECT id, ticket, noi_dung FROM tin WHERE den = 'khach' AND trang_thai = 'dang-gui' AND nguoi_giu = ?", name)) {
          run("UPDATE tin SET trang_thai = 'khong-ro' WHERE id = ?", lost.id)
          tell(lost.ticket, 'owner', 'khong-ro-da-gui', `Tin ${lost.id}: ${lost.noi_dung}`)
        }
        if (den === 'khach' && stopped(by)) return null // the Owner still hears everything
        const found = one("SELECT * FROM tin WHERE den = ? AND (trang_thai = 'cho' OR trang_thai = 'dang-gui' AND nguoi_giu = ?) ORDER BY id LIMIT 1", den, name)
        if (!found) return null
        run("UPDATE tin SET trang_thai = 'dang-gui', nguoi_giu = ? WHERE id = ?", name, found.id)
        const ticket = row(found.ticket)
        return { id: found.id, loai: found.loai, noi_dung: found.noi_dung, ticket: { id: ticket.id, du_an: ticket.du_an, so: ticket.so, tieu_de: ticket.tieu_de, nguon: ticket.nguon } }
      })
    },
    messageSent(name, id, bien_nhan) {
      if (!said(bien_nhan)) throw new Refused('data', 'Thiếu biên nhận của tin đã gửi.')
      if (!run("UPDATE tin SET trang_thai = 'da-gui', bien_nhan = ? WHERE id = ? AND nguoi_giu = ? AND trang_thai = 'dang-gui'", bien_nhan, id, name).changes) throw new Refused('stale', 'Tin này không còn do tiến trình này gửi.')
    },
    /** The Owner looked at the channel: the message is not there, or it is. */
    settleMessage(by, id, arrived) {
      if (by !== 'owner') throw new Refused('role', 'Chỉ Owner xác nhận tin chưa rõ đã gửi hay chưa.')
      if (!run("UPDATE tin SET trang_thai = ?, nguoi_giu = NULL WHERE id = ? AND trang_thai = 'khong-ro'", arrived ? 'da-gui' : 'cho', id).changes) throw new Refused('state', 'Tin này không ở trạng thái chưa rõ.')
    },

    /** Stop one bot, or everything. What is being worked on may still report, nothing new starts. */
    setStopped(by, bot, on) {
      if (by !== 'owner') throw new Refused('role', 'Chỉ Owner được tạm dừng hoặc cho chạy lại.')
      if (bot !== EVERYTHING && (!Object.hasOwn(ROLES, bot) || bot === 'owner')) throw new Refused('data', 'Không có bot này.')
      run(on ? 'INSERT OR IGNORE INTO tam_dung (bot) VALUES (?)' : 'DELETE FROM tam_dung WHERE bot = ?', bot)
    },

    get: id => shown(row(id)),
    history: id => all('SELECT * FROM su_kien WHERE ticket = ? ORDER BY id', id).map(({ du_lieu, ...event }) => ({ ...event, du_lieu: JSON.parse(du_lieu) })),
    list: state => all('SELECT id FROM ticket' + (state ? ' WHERE trang_thai = ?' : '') + ' ORDER BY uu_tien, vao', ...(state ? [state] : [])).map(({ id }) => shown(row(id))),
    /** How many wait and how many are being worked on, for each bot. */
    queues: () => Object.fromEntries(Object.keys(ROLES).filter(bot => bot !== 'owner').map(bot => {
      const states = Object.keys(STATES).filter(state => STATES[state].lam === bot)
      const count = where => states.length ? one(`SELECT count(*) n FROM ticket WHERE trang_thai IN (${states.map(() => '?').join()}) AND nguoi_giu ${where}`, ...states).n : 0
      const den = Object.keys(SENDER).find(to => SENDER[to] === bot)
      return [bot, { cho: count('IS NULL'), dang_lam: count('IS NOT NULL'), tin_cho_gui: den ? one("SELECT count(*) n FROM tin WHERE den = ? AND trang_thai = 'cho'", den).n : 0, tam_dung: stopped(bot) }]
    })),
  }
  return team
}
