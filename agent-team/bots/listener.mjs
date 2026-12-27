// Listener: takes what arrives on the assigned channels, makes tickets of it, and is the only one that writes to customers.
// An AI only sorts the messages. What it may choose from, and everything that follows, is decided here.
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { validateNotes } from '../core/contracts.mjs'
import { STATES } from '../core/flow.mjs'
import { verifyAndConsumeReportChallenge } from '../core/settings.mjs'
import { Refused } from '../step-journal/note.mjs'
import { answerOf, FOREVER, modelFor, roleGuide, sender, spend, ticketFolder, words } from './context.mjs'
import { github } from './release.mjs'
import { holdsSecret } from './tg-triage.mjs'

const assigned = (ctx, connection) => ctx.team.channels().filter(channel => channel.bat && (!connection || channel.ma.startsWith(connection + ':')))
/** Do `body` for every channel, with the project it was assigned to. One that fails holds up no other (MM-101); it is said at the end. */
async function everyChannel(ctx, body) {
  let busy = false, trouble
  // A channel that is off comes along as long as something of it may already be an issue on GitHub.
  const working = () => ctx.team.channels().filter(channel => channel.bat || ctx.team.incoming(channel.ma, 'tao').length)
  for (const { ma } of working()) {
    if (ctx.team.stopped('listener')) break
    // Another channel may have been reassigned while we waited for AI or GitHub.
    const channel = working().find(c => c.ma === ma)
    if (!channel) continue
    try { busy = await body(ctx.of(channel.du_an), channel) || busy } catch (error) {
      if (error.quota) throw error // the same for all of them
      trouble ??= error
    }
  }
  if (trouble) throw trouble
  return busy
}

/** One look at one connection. A connection that does not work holds up no other (MM-101). */
export async function receive(ctx, name, connection, signal) {
  const created = [], saved = ctx.team.cursor(name, { withRetry: true })
  // The project of each message, or false. Decided once, when it arrives: fetching its picture may take long, and may fail.
  const routed = new Map(Object.entries(saved.retry?.projects || {}))
  const keep = () => ctx.team.keepRouting(name, saved.cursor, { attempts: saved.retry?.attempts, projects: Object.fromEntries(routed) })
  try {
    // The connection waits for messages. A channel switched on meanwhile counts at once, one that moved keeps its project.
    const before = new Map(assigned(ctx, name).map(channel => [channel.ma, { ...channel, moves: ctx.team.movesOf(channel.ma).length }]))
    const now = kenh => ctx.team.channels().find(channel => channel.ma === kenh)
    const allowed = (channel, nguoi) => nguoi === undefined || !channel.nguoi_gui || channel.nguoi_gui.includes(nguoi)
    const route = (kenh, nguoi, ma) => {
      const key = `${kenh}/${ma}`
      if (routed.has(key)) return routed.get(key)
      const channel = now(kenh), old = before.get(kenh), left = old ? ctx.team.movesOf(kenh).slice(old.moves) : [], moved = left.length > 0
      // Moved while we waited, perhaps back again: nobody can say for which project it was written. The Owner is asked, wherever the channel goes next.
      const du_an = Boolean(channel?.bat && (allowed(channel, nguoi) || moved && allowed(old, nguoi))) && (moved ? [...left, channel.du_an] : channel.du_an)
      if (ma !== undefined) routed.set(key, du_an)
      return du_an
    }
    // The list of the moment it arrived counts. Somebody taken off it later may still be read up to then.
    const wanted = (kenh, nguoi, ma) => Boolean(route(kenh, nguoi, ma))
    // Kept before the first picture is fetched: the program may be stopped right there, and the batch comes again.
    const arrived = () => { if (routed.size) keep() }
    const onUnassigned = info => {
      if (!now(info.kenh)) ctx.team.recordUnassigned(info)
    }
    const onStart = async ({ chatId, ten, payload }) => {
      if (!payload) return
      const acceptedStart = verifyAndConsumeReportChallenge(ctx.home, { ket_noi: name, payload, chatId, chatName: ten })
      if (!acceptedStart) return
      try {
        await connection.send(chatId, 'Đã xác nhận: cuộc trò chuyện này sẽ nhận báo cáo từ Agent system.')
      } catch { /* destination is already saved */ }
    }
    const { messages, cursor, pending, attempts } = await connection.receive(saved.cursor, { wanted, arrived, onUnassigned, onStart, signal, attempts: saved.retry?.attempts })
    const accepted = messages.filter(m => wanted(m.kenh, m.nguoi, m.ma)).map(m => ({ ...m, du_an: route(m.kenh, m.nguoi, m.ma), da_nhan: true, anh: [] }))
    // Only retain routing decisions, never the pictures or text of a batch that Telegram will deliver again.
    let retry = cursor === saved.cursor ? saved.retry : undefined
    if (pending) retry = { attempts, projects: Object.fromEntries(pending.map(({ kenh, ma, nguoi }) => [`${kenh}/${ma}`, route(kenh, nguoi, ma)])) }
    const folder = join(ctx.home, 'anh')
    function savePicture(data) {
      const file = createHash('sha256').update(data).digest('hex').slice(0, 32) + (data[0] === 0x89 ? '.png' : data[0] === 0xff ? '.jpg' : '.webp')
      const path = join(folder, file)
      if (!existsSync(path)) {
        mkdirSync(folder, { recursive: true, mode: 0o700 })
        try {
          writeFileSync(path + '.tmp', data, { mode: 0o600 })
          renameSync(path + '.tmp', path)
          created.push(path)
        } finally { rmSync(path + '.tmp', { force: true }) }
      }
      return file
    }
    return ctx.team.received(name, accepted, cursor, { savePicture, retry })
  } catch (error) {
    for (const file of created) rmSync(file, { force: true })
    // The batch comes again. Remember whose it was, or a channel moved or switched off meanwhile would lose it to another repository.
    if (routed.size) try { keep() } catch { /* the store does not answer at all */ }
    if (signal?.aborted) return 0
    ctx.team.connectionFailed(name, error.message)
    throw Object.assign(new Error(`${name}: ${error.message}`), { again: true })
  }
}

/** More for a ticket that is already there. False when the ticket is over and this must be something new. */
function add(ctx, ticket, messages, luu_y) {
  if (STATES[ticket.trang_thai].het) return false
  const noi_dung = messages.map(message => message.noi_dung).filter(text => text.trim()).join('\n\n') || '(chỉ có ảnh)'
  sender(ctx, ticket, 'listener')(ctx.team.answers(ticket.id) ? 'khach-tra-loi' : 'bo-sung', { noi_dung, luu_y }, messages)
  return true
}

const TRIES = 3
const failed = new Map() // how often the messages of a channel could not be sorted, since this program started

async function askAgent(ctx, channel, messages, open, signal) {
  const root = join(ctx.cfg.data, 'work') // the sandbox opens no other folder than this and those of the tickets
  mkdirSync(root, { recursive: true, mode: 0o700 })
  const dir = mkdtempSync(join(root, 'tin-')), { model, effort } = modelFor(ctx, 'analysis'), began = Date.now()
  let usage
  try {
    writeFileSync(join(dir, 'TIN.json'), JSON.stringify({ tin_moi: messages.map(({ ma, nguoi, noi_dung, tra_loi, anh }) => ({ ma, nguoi, noi_dung, tra_loi, anh: anh.length })),
      ticket_dang_mo: open.map(ticket => ({ ticket: ticket.so, tieu_de: ticket.tieu_de, trang_thai: ticket.ten_trang_thai,
        ...(ticket.trang_thai === 'cho-khach' ? { dang_hoi: ctx.team.history(ticket.id).findLast(event => event.su_kien === 'hoi-khach').du_lieu.cau_hoi } : {}) })) }, null, 2))
    usage = (await ctx.deps.agent({ ticketDir: dir, model, effort, storageState: null, staffSession: null, codexBin: ctx.cfg.sandbox, timeoutMs: FOREVER, signal,
      prompt: [roleGuide(['LISTENER.md']), '\n---\n# Việc hiện tại', `- **Thư mục:** \`${dir}\``, '\nHãy phân loại các tin trong `TIN.json` và ghi `PHAN-LOAI.json`.'].join('\n') }))?.usage
    const { viec } = answerOf(dir, 'PHAN-LOAI.json'), left = new Map(messages.map(message => [message.ma, message]))
    if (!Array.isArray(viec)) throw new Refused('result', 'PHAN-LOAI.json thiếu viec.')
    const groups = viec.map(item => {
      const members = (Array.isArray(item?.tin) ? item.tin : []).map(ma => { const found = left.get(String(ma)); left.delete(String(ma)); return found })
      const ticket = open.find(ticket => ticket.so === item?.ticket), title = words(item?.tieu_de, 100)
      if (!members.length || members.includes(undefined) || !['moi', 'bo-sung', 'bo-qua', 'khong-ro'].includes(item.loai) || (item.loai === 'bo-sung' && !ticket) || (item.loai === 'moi' && !title)) throw new Refused('result', 'PHAN-LOAI.json không khớp với các tin.')
      validateNotes(item.luu_y)
      return { loai: item.loai, members, ticket, title, luu_y: item.luu_y }
    })
    if (left.size) throw new Refused('result', `PHAN-LOAI.json bỏ sót tin ${[...left.keys()].join(', ')}.`)
    return groups
  } finally {
    spend(ctx, { id: 0, so: 0 }, 'listener', model, usage, began, 'done')
    rmSync(dir, { recursive: true, force: true })
  }
}

function askOwner(team, kenh, members, luu_y, reason = '') {
  const group = members.map(message => message.ma), pictures = members.flatMap(message => message.anh).length
  const detail = pictures || reason ? `Tin ${group.join(', ')} · ${pictures} ảnh. ${reason}` : ''
  const text = members.map(message => message.noi_dung).join('\n').slice(0, 1000)
  team.sort(kenh, group, 'hoi-owner', { nhom: group[0], luu_y, from: members[0].trang_thai, bao: `${kenh}: ${[detail.trim(), text.trim()].filter(Boolean).join('\n')}` })
}

/** Decide for every new message where it goes. The decision is kept before anything is made of it. */
async function sortChannel(ctx, channel, signal) {
    const { team } = ctx
    let busy = false
    // An answer to a message we know needs no AI.
    const pending = new Map(team.incoming(channel.ma, 'tao').map(m => [m.ma, m]))
    for (const message of team.incoming(channel.ma, 'moi').filter(message => message.tra_loi)) {
      const parent = pending.get(message.tra_loi)
      if (parent) {
        const { nhom, tieu_de, luu_y } = parent
        team.sort(channel.ma, message.ma, 'tao', { nhom, tieu_de, luu_y, from: 'moi' })
        pending.set(message.ma, parent)
        busy = true
        continue
      }
      const ticket = team.ticketAt(channel.ma, message.tra_loi)
      if (ticket) busy = add(ctx, ticket, [message]) || busy
    }
    const ready = () => team.incoming(channel.ma, 'moi', { waitForIssuesOf: channel.du_an })
    const messages = ready().slice(0, 30)
    if (!messages.length) return busy
    const open = team.list().filter(ticket => ticket.du_an === channel.du_an && ticket.nguon !== 'owner' && !STATES[ticket.trang_thai].het)
    let groups
    const key = ctx.home + '/' + channel.ma
    try {
      groups = await askAgent(ctx, channel, messages, open, signal)
      failed.delete(key)
    } catch (error) {
      if (error.quota || signal?.aborted) throw error
      failed.set(key, (failed.get(key) || 0) + 1)
      if (failed.get(key) < TRIES) throw error
      failed.delete(key)
      groups = [{ loai: 'khong-ro', members: messages }] // the Owner reads them instead
    }
    // Meanwhile the Owner may have queued a matching issue on another channel, or switched this one off. Then sort them again later.
    if (!ready().length || !assigned(ctx).some(c => c.ma === channel.ma)) return busy
    for (const { loai, members, ticket, title, luu_y } of groups) {
      if (loai === 'bo-sung' && add(ctx, team.get(ticket.id), members, luu_y)) continue
      const group = members.map(message => message.ma)
      if (loai === 'moi') team.sort(channel.ma, group, 'tao', { nhom: group[0], tieu_de: title, luu_y, from: 'moi' })
      else if (loai === 'bo-qua') team.sort(channel.ma, group, 'bo-qua', { from: 'moi' })
      else askOwner(team, channel.ma, members, luu_y)
    }
    return true
}

/** The groups that were decided become tickets: first on GitHub, then in the queue of BA. Both may be repeated. */
async function makeChannel(ctx, channel) {
    const groups = Map.groupBy(ctx.team.incoming(channel.ma, 'tao'), message => message.nhom)
    for (const [first, messages] of groups) {
      const source = `${channel.ma}/${first}`, texts = messages.map(message => message.noi_dung), pictures = messages.flatMap(message => message.anh).length
      const now = ctx.team.channels().find(c => c.ma === channel.ma && c.du_an === channel.du_an)
      if (ctx.team.stopped('listener') || !now) return false
      // Switched off: no new issue. But the one that was asked for may be there, and only its number got lost.
      const { status, code, number } = await github(ctx, now.bat ? { op: 'issue', source, title: messages[0].tieu_de, messages: texts, pictures } : { op: 'find', source })
      if (status === 'missing') {
        askOwner(ctx.team, channel.ma, messages, messages[0].luu_y, 'Kênh bị tắt trước khi tạo ticket. Chọn ticket đang mở, hoặc bật lại kênh rồi tạo ticket mới.')
        continue
      }
      if (status === 'refused' && code === 'github_422') {
        askOwner(ctx.team, channel.ma, messages, messages[0].luu_y, 'GitHub từ chối tạo ticket 3 lần (422).')
        continue
      }
      if (status !== 'done') throw new Error(`GitHub không nhận ticket: ${code}`)
      let ticket
      try { ticket = ctx.team.create('listener', { du_an: channel.du_an, so: number, tieu_de: messages[0].tieu_de, noi_dung: texts.filter(text => text.trim()).join('\n\n') || '(chỉ có ảnh)',
        nguon: source, luu_y: messages[0].luu_y }, messages.map(message => message.ma)) } catch (error) {
        if (error.code !== 'exists') throw error
        // Trying again finds the same issue. Do not let it hold up the other messages of the project.
        askOwner(ctx.team, channel.ma, messages, messages[0].luu_y, `Issue #${number} đã thuộc một ticket khác trong hàng chờ.`)
        continue
      }
      await ticketFolder(ctx, ticket)
    }
    return groups.size > 0
}

export const sortMessages = (all, signal) => everyChannel(all, async (ctx, channel) => channel.bat && sortChannel(ctx, channel, signal))
export const makeTickets = all => everyChannel(all, makeChannel)

/** Make the tickets before sorting the next channel, so it can see them even in the same round (EC-60). */
export async function sortAndMake(all, signal) {
  let quota
  const busy = await everyChannel(all, async (ctx, channel) => {
    let sorted, made
    try { if (!quota && channel.bat) sorted = await sortChannel(ctx, channel, signal) }
    catch (error) { if (!error.quota) throw error; quota = error }
    finally { made = await makeChannel(ctx, channel) } // a sort failure must not hold up a previous decision (MM-101)
    return made || sorted
  })
  if (quota) throw quota
  return busy
}

/** One message to a customer. What cannot be sent there goes to the Owner (MM-100). */
export async function sendOne(ctx, name, connections) {
  const { team } = ctx, message = team.takeMessage('listener', name)
  if (!message) return false
  const at = message.ticket.nguon.lastIndexOf('/'), kenh = message.ticket.nguon.slice(0, at), channel = team.channels().find(channel => channel.ma === kenh)
  const connection = connections[kenh.split(':')[0]], text = message.noi_dung
  if (!channel || channel.du_an !== message.ticket.du_an || channel.chi_doc || !connection || holdsSecret(text)) { team.messageNotSent(name, message.id, true); return true }
  try {
    team.messageSent(name, message.id, `${kenh}/${await connection.send(kenh.slice(kenh.indexOf(':') + 1), text, message.ticket.nguon.slice(at + 1))}`)
  } catch (error) {
    // Refused for sure: it waits. Otherwise it stays "being sent", and the next look asks the Owner whether it is there (MM-25).
    const more = error.sent === false && team.messageNotSent(name, message.id, Boolean(error.never))
    throw Object.assign(error, { again: true, more })
  }
  return true
}
