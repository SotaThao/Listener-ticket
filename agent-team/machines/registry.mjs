// The machines the Owner added on Admin, in a file of their own: a fault here reaches neither the messages nor the tickets.
// A machine has one key. It is made on the machine, shown here once, and only its hash is kept.
import { createHash, randomBytes } from 'node:crypto'
import { DatabaseSync } from 'node:sqlite'
import { Refused } from '../step-journal/note.mjs'

const SCHEMA = `
CREATE TABLE may (
  ten TEXT PRIMARY KEY, he TEXT NOT NULL, trang_thai TEXT NOT NULL, ma TEXT, ma_het INTEGER, khoa TEXT UNIQUE,
  that TEXT, kiem TEXT, thu TEXT, viec TEXT, luc INTEGER, kiem_lai INTEGER NOT NULL DEFAULT 0, go_ngay INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE nhat_ky (id INTEGER PRIMARY KEY AUTOINCREMENT, may TEXT NOT NULL, luc INTEGER NOT NULL, viec TEXT NOT NULL, noi_dung TEXT NOT NULL) STRICT;
CREATE INDEX nhat_ky_may ON nhat_ky (may, id);
CREATE TABLE cong (mot INTEGER PRIMARY KEY CHECK (mot = 1), dia_chi TEXT NOT NULL, luc INTEGER NOT NULL) STRICT;
PRAGMA user_version = 1;`
export const STATES = {
  'cho-cai': 'Chờ cài', 'cho-duyet': 'Chờ duyệt', 'dang-thu': 'Đang thử', 'thu-loi': 'Chưa đạt', 'san-sang': 'Sẵn sàng', 'dang-go': 'Đang gỡ', 'da-go': 'Đã gỡ',
}
export const SYSTEMS = { windows: 'Windows', linux: 'Linux', macos: 'macOS' }
export const CODE_LIFE = 15 * 60000 // MM-87: it protects the command, it is no limit for work
export const SILENT = 60000 // MM-19
const JSON_FIELDS = ['that', 'kiem', 'thu', 'viec', 'tai_khoan', 'tat']
const NOTHING = { ma: null, ma_het: null, khoa: null, viec: null, thu: null, tai_khoan: null, tat: null, kiem_lai: 0, go_ngay: 0 }
const NAME = /^[\p{L}\p{N}](?:[\p{L}\p{N} ._-]{0,38}[\p{L}\p{N}])?$/u
const hash = text => createHash('sha256').update(text).digest('hex')
export const newSecret = () => randomBytes(32).toString('base64url')
const isSecret = value => typeof value === 'string' && /^[\w-]{43}$/.test(value)
// The existing journal gives each enrolment a distinct identity, even if a key is reused.
const ENROLMENT = "CASE WHEN khoa IS NOT NULL THEN (SELECT max(n.id) FROM nhat_ky n WHERE n.may = may.ten AND n.viec = 'ghi-ten') END AS lan"

export function openMachines(path) {
  const db = new DatabaseSync(path)
  db.exec('PRAGMA busy_timeout = 20000; PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL')
  const one = (sql, ...given) => db.prepare(sql).get(...given), all = (sql, ...given) => db.prepare(sql).all(...given), run = (sql, ...given) => db.prepare(sql).run(...given)
  const together = body => {
    db.exec('BEGIN IMMEDIATE')
    try { const result = body(); db.exec('COMMIT'); return result } catch (error) { try { db.exec('ROLLBACK') } catch { /* already undone */ } throw error }
  }
  try {
    together(() => {
      const { user_version: version } = one('PRAGMA user_version')
      if (version === 0) db.exec(SCHEMA)
      else if (version !== 1) throw new Error(`Dữ liệu máy trạm thuộc phiên bản ${version}, chương trình này đọc phiên bản 1.`)
      // The sign-ins of the AI vendors on it, and the ones the Owner does not want used: ["codex/<id>"].
      for (const name of ['tai_khoan', 'tat']) if (!one('SELECT 1 FROM pragma_table_info(?) WHERE name = ?', 'may', name)) db.exec(`ALTER TABLE may ADD COLUMN ${name} TEXT`)
    })
  } catch (error) { db.close(); throw error }

  const read = found => { if (found) for (const name of JSON_FIELDS) found[name] = JSON.parse(found[name] ?? 'null'); return found }
  const row = ten => { const found = read(one('SELECT * FROM may WHERE ten = ?', String(ten ?? ''))); if (!found) throw new Refused('data', 'Không có máy này.'); return found }
  const set = (ten, change) => run(`UPDATE may SET ${Object.keys(change).map(name => name + ' = ?').join(', ')} WHERE ten = ?`,
    ...Object.entries(change).map(([name, value]) => JSON_FIELDS.includes(name) && value !== null ? JSON.stringify(value) : value), ten)
  const log = (ten, viec, noi_dung = '', now = Date.now()) => run('INSERT INTO nhat_ky (may, luc, viec, noi_dung) VALUES (?, ?, ?, ?)', ten, now, viec, noi_dung)
  const state = (found, allowed, what) => { if (!allowed.includes(found.trang_thai)) throw new Refused('state', `${found.ten} đang ở "${STATES[found.trang_thai]}", không ${what} được.`) }
  const passed = kiem => Array.isArray(kiem) && kiem.length > 0 && kiem.every(item => item.dat !== false || !item.bat_buoc) && kiem.filter(item => item.bat_buoc).every(item => item.dat === true)
  const move = (ten, trang_thai, viec, noi_dung, change = {}) => { set(ten, { ...change, trang_thai }); log(ten, viec, noi_dung) }

  const machines = {
    close: () => db.close(),
    passed,

    /** A place for a new machine. Returns the code of the install command, which is never kept. `thay`: this name is taken over by another machine (EC-55). */
    add({ ten, he, thay = false }, now = Date.now()) {
      if (typeof ten !== 'string' || !NAME.test(ten = ten.normalize('NFC').trim())) throw new Refused('data', 'Tên máy dài 1 đến 40 ký tự, gồm chữ, số, dấu cách, chấm và gạch.')
      if (!Object.hasOwn(SYSTEMS, he)) throw new Refused('data', 'Chọn Windows, Linux hoặc macOS.')
      const code = newSecret()
      together(() => {
        // Two names that only differ in capitals would be one folder on Windows and macOS, and one machine to the Owner.
        const same = all('SELECT ten, trang_thai FROM may').find(other => other.ten.toLowerCase() === ten.toLowerCase())
        if (same && same.ten !== ten) throw new Refused('exists', `Đã có máy tên "${same.ten}".`)
        if (same && !['cho-cai', 'da-go'].includes(same.trang_thai)) {
          if (!thay) throw new Refused('exists', `Đã có máy tên "${ten}". Chọn thay máy cũ nếu đây là máy cài lại.`)
          if (!['cho-duyet', 'thu-loi'].includes(same.trang_thai)) throw new Refused('state', `Máy "${ten}" cũ có thể đang giữ việc. Gỡ máy đó trước, rồi thêm lại.`)
        }
        const fresh = { he, trang_thai: 'cho-cai', ma: hash(code), ma_het: now + CODE_LIFE, khoa: null, that: null, kiem: null, thu: null, viec: null, luc: null, kiem_lai: 0, go_ngay: 0, tai_khoan: null, tat: null }
        if (!same) run('INSERT INTO may (ten, he, trang_thai) VALUES (?, ?, ?)', ten, he, 'cho-cai')
        set(ten, fresh)
        log(ten, 'them', SYSTEMS[he], now)
      })
      return code
    },
    /** The command must not work any more. */
    cancel: ten => together(() => { const found = row(ten); state(found, ['cho-cai'], 'hủy lệnh cài'); move(found.ten, 'da-go', 'huy-lenh', '', NOTHING) }),

    /** The new machine: its code, a key it made itself, what it really is, and its checks. Once, for one machine, within the time (EC-54). */
    enrol({ ma, khoa, that, kiem }, now = Date.now()) {
      if (!isSecret(ma) || !isSecret(khoa)) throw new Refused('code', 'Lệnh cài không đúng.')
      return together(() => {
        const found = one("SELECT * FROM may WHERE ma = ? AND trang_thai = 'cho-cai'", hash(ma))
        if (!found || !(now < found.ma_het)) throw new Refused('code', 'Lệnh cài đã dùng, đã hủy hoặc quá 15 phút. Tạo lệnh mới trong Admin.')
        move(found.ten, 'cho-duyet', 'ghi-ten', `${that.ten_may} · ${that.he_dieu_hanh}`, { ma: null, ma_het: null, khoa: hash(khoa), that, kiem, luc: now })
        return found.ten
      })
    },
    /** The machine that shows this key, or null: a removed one has none. */
    byKey: khoa => isSecret(khoa) ? read(one(`SELECT *, ${ENROLMENT} FROM may WHERE khoa = ?`, hash(khoa))) ?? null : null,
    registration: ten => one(`SELECT trang_thai, ${ENROLMENT} FROM may WHERE ten = ?`, ten),

    /** It is there. A longer silence is written down, so the time a machine was away can be counted. */
    seen(ten, { kiem, that, tai_khoan } = {}, now = Date.now(), registration) {
      return together(() => {
        const found = row(ten), change = { luc: now, ...(that ? { that } : {}), ...(kiem ? { kiem } : {}), ...(tai_khoan ? { tai_khoan } : {}) }
        if (registration !== undefined && registration !== machines.registration(ten).lan) throw new Refused('gone', 'Máy đã được thay.')
        if (now - found.luc > SILENT) log(ten, 'noi-lai', String(now - found.luc), now)
        if (kiem && found.kiem_lai) {
          Object.assign(change, { kiem_lai: 0, trang_thai: found.trang_thai === 'cho-duyet' ? 'cho-duyet' : passed(kiem) ? 'dang-thu' : 'thu-loi', thu: null })
          log(ten, 'kiem-lai', passed(kiem) ? 'dat' : 'chua-dat', now)
        } else if (kiem && found.trang_thai === 'san-sang' && !passed(kiem)) {
          Object.assign(change, { trang_thai: 'thu-loi', thu: null })
          log(ten, 'kiem', 'chua-dat', now)
        }
        set(ten, change)
        return { ...found, ...change }
      })
    },
    working: (ten, viec) => set(ten, { viec }),
    /** The Owner does not want this sign-in used by the agents on this machine, or wants it again. Counts from the next start of an agent. */
    account: (ten, account, off) => together(() => {
      const found = row(ten), known = (found.tai_khoan || []).find(item => `${item.hang}/${item.id}` === account)
      if (!known && !(found.tat || []).includes(account)) throw new Refused('data', 'Máy này không có tài khoản đó.')
      set(ten, { tat: [...(found.tat || []).filter(item => item !== account), ...(off ? [account] : [])] })
      log(ten, off ? 'tat-tai-khoan' : 'bat-tai-khoan', known ? `${known.hang} ${known.ten}` : account)
    }),

    /** The Owner has seen what it really is. Only a machine that passed its own checks goes on to the sample (MM-86). */
    approve: ten => together(() => {
      const found = row(ten)
      state(found, ['cho-duyet', 'thu-loi'], 'duyệt')
      if (!passed(found.kiem)) throw new Refused('checks', `${ten} chưa đạt: ${(found.kiem || []).filter(item => item.bat_buoc && item.dat !== true).map(item => item.ten).join(', ') || 'chưa tự kiểm'}.`)
      move(ten, 'dang-thu', 'duyet', '', { thu: null })
    }),
    tested: (ten, { dat, ly_do = '' }) => together(() => {
      if (row(ten).trang_thai !== 'dang-thu') return // removed or checked again meanwhile
      move(ten, dat ? 'san-sang' : 'thu-loi', dat ? 'thu-dat' : 'thu-khong-dat', ly_do, { thu: { dat, ly_do } })
    }),
    /** Check it again, and give it the sample again when it passes. */
    recheck: ten => together(() => { state(row(ten), ['cho-duyet', 'thu-loi', 'san-sang'], 'kiểm lại'); set(ten, { kiem_lai: 1 }); log(ten, 'yeu-cau-kiem') }),
    /** It gets nothing new from now on. The gate moves its work away, and then takes the key back (MM-89). */
    remove: (ten, ngay = false) => together(() => {
      const found = row(ten)
      state(found, ['cho-cai', 'cho-duyet', 'dang-thu', 'thu-loi', 'san-sang', 'dang-go'], 'gỡ')
      // One that was never approved cannot have work.
      if (['cho-cai', 'cho-duyet'].includes(found.trang_thai)) return move(ten, 'da-go', 'da-go', '', NOTHING)
      move(ten, 'dang-go', 'go', ngay ? 'ngay' : '', { kiem_lai: 0, go_ngay: Number(Boolean(ngay)) })
    }),
    removed: ten => together(() => move(ten, 'da-go', 'da-go', '', NOTHING)),

    /** Nothing secret: neither codes nor keys, not even their hashes. */
    list: (now = Date.now()) => all('SELECT * FROM may ORDER BY ten').map(read).map(({ ma, khoa, go_ngay, ...item }) => ({ ...item, kiem_lai: item.kiem_lai === 1, ten_trang_thai: STATES[item.trang_thai],
      lenh_con: item.trang_thai === 'cho-cai' ? Math.max(0, item.ma_het - now) : null, noi: item.luc !== null && now - item.luc <= SILENT, du_dieu_kien: passed(item.kiem) })),
    leaving: () => all("SELECT ten, go_ngay, luc FROM may WHERE trang_thai = 'dang-go'").map(item => ({ ...item, go_ngay: item.go_ngay === 1 })),
    history: ten => all('SELECT luc, viec, noi_dung FROM nhat_ky WHERE may = ? ORDER BY id', ten),

    /** Where machines find the gate. Admin builds the install command from it. */
    gateAt: (dia_chi, now = Date.now()) => run('INSERT INTO cong (mot, dia_chi, luc) VALUES (1, ?, ?) ON CONFLICT (mot) DO UPDATE SET dia_chi = excluded.dia_chi, luc = excluded.luc', dia_chi, now),
    gate(now = Date.now()) { const found = one('SELECT dia_chi, luc FROM cong'); return found ? { dia_chi: found.dia_chi, chay: now - found.luc <= SILENT } : { dia_chi: null, chay: false } },
  }
  return machines
}
