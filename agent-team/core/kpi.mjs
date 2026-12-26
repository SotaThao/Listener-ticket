// Numbers for the Owner, counted from what the queue wrote down while the bots worked. No AI and no marks the bots give
// themselves (MM-60): only the Owner, CI, the machines and the live page say whether something was good.
import { STATES } from './flow.mjs'

export const ENOUGH = 10 // MM-61: with fewer tickets the numbers are shown and nothing is compared
const OWNER = { 'cho-duyet': 'duyet', 'cho-owner': 'quyet', 'cho-merge': 'merge' }
const REPEATED = 3
/** What the queue does not record. It is said on the page, so an empty place is not taken for a zero. */
export const NOT_MEASURED = ['Tin bị Listener bỏ sót', 'Lỗi bị mở lại trong 14 ngày', 'Thời gian máy kết nối', 'Tiêu chí nghiệm thu bị Owner sửa']

const median = list => {
  if (!list.length) return null
  const sorted = [...list].sort((a, b) => a - b), middle = sorted.length >> 1
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2
}
const minutes = list => ({ n: list.length, phut: list.length ? Math.round(median(list) / 6000) / 10 : null })
const rate = (good, all) => ({ dat: good, tong: all, ty_le: all ? Math.round(good / all * 100) : null })
const group = () => {
  const map = new Map()
  return { of: (key, make) => map.get(key) ?? map.set(key, make()).get(key), list: () => [...map.values()] }
}

/**
 * `tickets`: as the queue shows them. `events`: the whole history of every ticket something happened to since `from`.
 * `usage`: the lines of the usage file. `from` and `to` in ms. Something counts in the period in which it ended.
 */
export function kpi({ tickets, events, usage = [] }, from, to) {
  const within = ms => ms >= from && ms < to, byId = new Map(tickets.map(ticket => [ticket.id, ticket])), histories = Map.groupBy(events, event => event.ticket)
  const count = {}, wait = { duyet: [], quyet: [], merge: [] }, speed = { xep_hang: [], sua: [], giao: [] }
  const models = group(), machines = group(), channels = group(), repeated = group(), done = new Set()
  const model = name => models.of(name, () => ({ model: name, giao: 0, dat: 0, tong: 0, sua: [], token: 0, theo_do_kho: group() }))
  const machine = name => machines.of(name, () => ({ may: name, giao: 0, ban_sua: 0, mat: 0, chuyen_di: 0 }))

  for (const [id, history] of histories) {
    const ticket = byId.get(id)
    let round = null, entered = null, held = 0, authorized = false
    /** Since `start`, without the time in which the Owner had to say something (MM-62). */
    const span = (start, now) => start && now - start.at - (held - start.held)
    for (const event of history) {
      const at = Date.parse(event.luc), now = within(at), name = event.su_kien, data = event.du_lieu ?? {}
      if (now) count[name] = (count[name] || 0) + 1
      if (event.den !== event.tu) {
        const asked = OWNER[event.tu]
        if (asked && entered !== null) {
          held += at - entered
          // With the permission to merge nobody waits for the Owner there.
          if (now && !(asked === 'merge' && authorized)) wait[asked].push(at - entered)
        }
        entered = at
      }
      const here = { at, held }
      if (name === 'uy-quyen') authorized = true
      else if (['thu-hoi', 'bo-sung', 'khach-tra-loi', 'de-xuat', 'da-merge', 'merge-loi'].includes(name)) authorized = false // as in flow.mjs
      // A question before the work was given to a machine belongs to the same wait.
      if (event.den === 'san-sang' && event.vai === 'owner') { if (!round?.approved) round = { approved: here } }
      else if (name === 'giao-may') {
        round ??= {}
        if (round.may && round.may !== data.may && now) machine(round.may).chuyen_di++
        if (round.approved && now) speed.xep_hang.push(span(round.approved, at))
        Object.assign(round, { may: data.may, model: data.model.split('@')[0], approved: null, given: here })
        if (now) { machine(round.may).giao++; model(round.model).giao++ }
      } else if (name === 'bat-dau' && round) round.begun = here
      else if (name === 'tra-ban-sua' && round) {
        const start = round.begun ?? round.given
        if (start && now) { speed.sua.push(span(start, at)); model(round.model).sua.push(span(start, at)) }
        if (round.may && now) machine(round.may).ban_sua++
        Object.assign(round, { begun: null, given: null, fixed: round.fixed ?? here })
      } else if (name === 'da-tao-pr' && round?.fixed) {
        if (now && !round.delivered) speed.giao.push(span(round.fixed, at))
        round.delivered = true
      } else if (name === 'mat-may' && round?.may && now) machine(round.may).mat++
      // The first fix of an approval is judged once: by the acceptance or CI, or by the merge that let it through.
      if (round?.fixed && !round.judged && ['khong-dat', 'ci-loi', 'da-merge'].includes(name)) {
        round.judged = true
        if (now) {
          const good = Number(name === 'da-merge'), level = ticket?.do_kho || 'chua-ro', all = model(round.model)
          for (const one of [all, all.theo_do_kho.of(level, () => ({ do_kho: level, dat: 0, tong: 0 }))]) { one.dat += good; one.tong++ }
        }
      }
      if (!now) continue
      if (name === 'tao') {
        const source = data.nguon ?? ticket?.nguon ?? '', kenh = source === 'owner' ? 'owner' : source.slice(0, source.lastIndexOf('/')) || source
        channels.of(kenh, () => ({ kenh, ticket: 0 })).ticket++
      }
      if (name === 'kiem-dat') done.add(id)
      const undecided = name === 'kiem-khong-dat' && data.chua_ket_luan
      if (['khong-dat', 'ci-loi', 'tra-lai', 'tra-ba', 'mat-may', 'merge-loi', 'kiem-khong-dat'].includes(name) && !undecided || name === 'hoi-owner') {
        const key = name === 'hoi-owner' ? name + ':' + event.vai : name
        repeated.of(key, () => ({ su_kien: name, vai: event.vai, lan: 0, ticket: new Set() })).lan++
        repeated.of(key).ticket.add(id)
      }
      if (undecided) count.chua_ket_luan = (count.chua_ket_luan || 0) + 1
    }
  }

  const tokens = new Map(), n = name => count[name] || 0
  for (const line of usage) {
    const amount = (line.tokens_in || 0) + (line.tokens_out || 0), id = Number(line.ticket_key)
    if (done.has(id)) tokens.set(id, (tokens.get(id) || 0) + amount)
    if (within(line.ts * 1000)) model((line.provider && line.provider !== 'codex' ? line.provider + ':' : '') + line.model).token += amount
  }
  const label = id => { const t = byId.get(id); return t ? { id, du_an: t.du_an, so: t.so } : { id } }
  const failedLive = n('kiem-khong-dat') - n('chua_ket_luan'), live = n('kiem-dat') + failedLive
  return {
    tu: new Date(from).toISOString(), den: new Date(to).toISOString(),
    ticket: { moi: n('tao'), xong: done.size, dung: n('dung'), dang_mo: tickets.filter(ticket => !STATES[ticket.trang_thai].het).length },
    toc_do: { xep_hang: minutes(speed.xep_hang), sua: minutes(speed.sua), giao: minutes(speed.giao) },
    owner: { duyet: minutes(wait.duyet), quyet: minutes(wait.quyet), merge: minutes(wait.merge) },
    token_moi_ticket: tokens.size ? Math.round([...tokens.values()].reduce((sum, value) => sum + value, 0) / tokens.size) : null,
    model: models.list().map(({ sua, theo_do_kho, dat, tong, ...item }) => ({ ...item, dat_lan_dau: rate(dat, tong), sua: minutes(sua), du: tong >= ENOUGH,
      theo_do_kho: theo_do_kho.list().map(({ do_kho, dat, tong }) => ({ do_kho, ...rate(dat, tong) })) })).sort((a, b) => a.model.localeCompare(b.model)),
    may: machines.list().map(item => ({ ...item, du: item.giao >= ENOUGH })).sort((a, b) => a.may.localeCompare(b.may)),
    bot: [
      { bot: 'listener', theo_kenh: channels.list() },
      { bot: 'ba', lam_ro: n('ro-loi') + n('ro-viec'), bi_tra: n('tra-ba') + n('khong-tai-hien'), hoi_khach: n('hoi-khach') },
      { bot: 'dev', de_xuat: n('de-xuat'), bi_tra: n('tra-lai') },
      { bot: 'qa', nghiem_thu: n('nghiem-thu-dat'), ci_loi: n('ci-loi'), kiem_trang: rate(live - failedLive, live) },
    ],
    // MM-63: only what comes back often is pointed out. The Owner decides whether it becomes a ticket.
    lap_lai: repeated.list().filter(item => item.ticket.size >= REPEATED).map(item => ({ ...item, ticket: [...item.ticket].map(label) })).sort((a, b) => b.ticket.length - a.ticket.length),
    chua_do: NOT_MEASURED,
  }
}
