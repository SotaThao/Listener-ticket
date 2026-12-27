// Numbers for the Owner, counted from what the queue wrote down while the bots worked. No AI and no marks the bots give
// themselves (MM-60): only the Owner, CI, the machines and the live page say whether something was good.
import { autonomous, decider, permission, STATES } from './flow.mjs'

export const ENOUGH = 10 // MM-61: with fewer tickets the numbers are shown and nothing is compared
const OWNER = { 'cho-duyet': 'duyet', 'cho-owner': 'quyet', 'cho-merge': 'merge' }
const REPEATED = 3
const SOON = 60000 // as in team.mjs: the desk tells the bot of Orca within this time
/** What the queue does not record. It is said on the page, so an empty place is not taken for a zero. */
export const NOT_MEASURED = ['Tin bị Listener bỏ sót', 'Lỗi bị mở lại trong 14 ngày', 'Thời gian máy kết nối', 'Tiêu chí nghiệm thu bị Owner sửa', 'Token của lượt sửa chạy qua Orca trên máy trạm (Orca không báo)']

/** The machine failed. The bot of Orca can also leave one that is still there. */
export const lostMachine = event => event.su_kien === 'mat-may' && !event.du_lieu?.con_noi

const median = list => {
  if (!list.length) return null
  const sorted = [...list].sort((a, b) => a - b), middle = sorted.length >> 1
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2
}
// Subtract only recorded time with the bot, clipped to this part of the wait.
const ownersPart = (held, from, to) => held.reduce((left, { tu, den }) =>
  left - Math.max(0, Math.min(den, to) - Math.max(tu, from)), to - from)
const minutes = list => ({ n: list.length, phut: list.length ? Math.round(median(list) / 6000) / 10 : null })
const rate = (good, all) => ({ dat: good, tong: all, ty_le: all ? Math.round(good / all * 100) : null })
const group = () => {
  const map = new Map()
  return { of: (key, make) => map.get(key) ?? map.set(key, make()).get(key), list: () => [...map.values()] }
}

/**
 * `tickets`: as the queue shows them. `events`: the whole history of every ticket something happened to since `from`.
 * `usage`: the lines of the usage file. `from` and `to` in ms. Something counts in the period in which it ended.
 * `open`: how many tickets were not finished at `to`; without it the ones that are not finished now.
 * `held`: when the bot of Orca had which request, see botHeld in team.mjs; without it, always when it had the authority.
 */
export function kpi({ tickets, events, usage = [], held, open = tickets.filter(ticket => !STATES[ticket.trang_thai].het).length }, from, to) {
  const within = ms => ms >= from && ms < to, byId = new Map(tickets.map(ticket => [ticket.id, ticket])), histories = Map.groupBy(events, event => event.ticket)
  const count = {}, wait = { duyet: [], quyet: [], merge: [] }, speed = { xep_hang: [], sua: [], giao: [] }
  const models = group(), machines = group(), channels = group(), repeated = group(), done = new Set(), stopped = new Set()
  const model = name => models.of(name, () => ({ model: name, giao: 0, dat: 0, tong: 0, sua: [], token: 0, theo_do_kho: group() }))
  const machine = name => machines.of(name, () => ({ may: name, giao: 0, ban_sua: 0, mat: 0, chuyen_di: 0 }))

  for (const [id, history] of histories) {
    const ticket = byId.get(id)
    // `round`: everything that belongs to one approval. `who` decides since `since`, on the request `asked`. `waited`: how long the Owner
    // was waited for in this state, null when never. `paused`: the same over the whole ticket.
    let round = null, who = null, since = null, asked = null, waited = null, paused = 0, merged = false, level = null
    const permitted = permission()
    /** Since `start`, without the time in which the Owner had to say something (MM-62). */
    const span = (start, now) => start && now - start.at - (paused - start.paused)
    for (const [index, event] of history.entries()) {
      const at = Date.parse(event.luc), now = within(at), name = event.su_kien, data = event.du_lieu ?? {}
      if (now) count[name] = (count[name] || 0) + 1
      // With the permission to merge nobody waits for the Owner there, and with the full one the bot of Orca decides the rest while it
      // answers. The permission can come and go while the ticket stays where it is.
      const { given } = permitted(event), then = decider(event.den, given, history.slice(0, index + 1))
      // More text from the customer or another priority changes nothing about what the bot was asked: its time goes on.
      const goesOn = who === 'bot' && then === 'bot' && event.den === event.tu && name !== 'uy-quyen'
      if (who && !goesOn) {
        // The bot of Orca can also look and decide by itself, before anybody has told it.
        // Until the desk has told it a few seconds pass; when it then kept the request to the end, nobody waited for the Owner.
        const had = held?.get(id + ' ' + asked) ?? [], alone = !had.length || had[0].tu - since <= SOON && !ownersPart(had, had[0].tu, at)
        const itself = alone && autonomous(event) && event.tu !== event.den
        const part = who === 'owner' ? at - since : held && !itself ? ownersPart(had, since, at) : 0
        if (who === 'owner' || part) waited += part
      }
      if (event.den !== event.tu) {
        if (waited !== null) {
          paused += waited
          if (now) wait[OWNER[event.tu]].push(waited)
        }
        waited = null
      }
      const here = { at, paused }
      if (['ro-loi', 'ro-viec'].includes(name)) level = data.do_kho ?? level
      if (event.den !== event.tu || name === 'uy-quyen') asked = event.id
      who = then
      if (!goesOn) since = at
      if (['da-merge', 'merge-loi'].includes(name)) merged = true
      // Another try on the approved plan is the same approval, unless its fix was merged: DEV begins anew then as well.
      if (name === 'duyet' || event.den === 'san-sang' && ['owner', 'bot-orca'].includes(event.vai) && (merged || !round)) {
        round = { approved: here, level: level ?? ticket?.do_kho ?? 'chua-ro', may: !merged && autonomous(event) ? round?.may : null }
        merged = false
      } else if (name === 'giao-may') {
        round ??= {}
        const given = data.model.split('@')[0].replace(/^codex:/, '') // written both ways, the same model
        if (round.may && round.may !== data.may && now) machine(round.may).chuyen_di++
        if (round.approved && now) speed.xep_hang.push(span(round.approved, at))
        if (round.model !== given) round.begun = null // the time of the other model is not the time of this one
        Object.assign(round, { may: data.may, model: given, approved: null, given: here })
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
      } else if (lostMachine(event) && round?.may && now) machine(round.may).mat++
      // Sent back to the same machine: the repair is timed like one that is given to another machine.
      else if (['khong-dat', 'ci-loi'].includes(name) && event.den === 'dang-lam' && round) round.given = here
      // The first fix of an approval is judged once: by the acceptance or CI, or by the merge that let it through. What was
      // merged as accepted is good, also when the deployment fails afterwards.
      const passed = name === 'da-merge' || name === 'merge-loi' && data.dung_ban === true
      if (round?.fixed && !round.judged && (passed || ['khong-dat', 'ci-loi'].includes(name))) {
        round.judged = true
        if (now) {
          const good = Number(passed), level = round.level ?? ticket?.do_kho ?? 'chua-ro', all = model(round.model)
          for (const one of [all, all.theo_do_kho.of(level, () => ({ do_kho: level, dat: 0, tong: 0 }))]) { one.dat += good; one.tong++ }
        }
      }
      if (!now) continue
      if (name === 'tao') {
        const source = data.nguon ?? ticket?.nguon ?? '', kenh = source === 'owner' ? 'owner' : source.slice(0, source.lastIndexOf('/')) || source
        channels.of(kenh, () => ({ kenh, ticket: 0 })).ticket++
      }
      if (name === 'kiem-dat') done.add(id)
      if (name === 'dung') stopped.add(id)
      const undecided = name === 'kiem-khong-dat' && data.chua_ket_luan
      if (['khong-dat', 'thieu-bang-chung', 'ci-loi', 'tra-lai', 'tra-ba', 'merge-loi', 'kiem-khong-dat'].includes(name) && !undecided || name === 'hoi-owner' || lostMachine(event)) {
        // Who asks, and who sends a proposal back, are different troubles. What the bot of Orca only passes on is of the Owner.
        const vai = name === 'tra-lai' && !autonomous(event) ? 'owner' : event.vai, key = ['hoi-owner', 'tra-lai'].includes(name) ? name + ':' + vai : name
        repeated.of(key, () => ({ su_kien: name, vai, lan: 0, ticket: new Set() })).lan++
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
    ticket: { moi: n('tao'), xong: done.size, dung: stopped.size, dang_mo: open },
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
