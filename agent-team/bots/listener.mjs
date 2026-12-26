// Listener: takes what arrives on the assigned channels, makes tickets of it, and is the only one that writes to customers.
// An AI only sorts the messages. What it may choose from, and everything that follows, is decided here.
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { validateNotes } from '../core/contracts.mjs'
import { STATES } from '../core/flow.mjs'
import { Refused } from '../step-journal/note.mjs'
import { answerOf, FOREVER, modelFor, roleGuide, sender, spend, ticketFolder, words } from './context.mjs'
import { github } from './release.mjs'
import { holdsSecret } from './tg-triage.mjs'

const assigned = (ctx, connection) => ctx.team.channels().filter(channel => channel.bat && (!connection || channel.ma.startsWith(connection + ':')))
/** Do `body` for every channel, with the project it was assigned to. One that fails holds up no other (MM-101); it is said at the end. */
async function everyChannel(ctx, body) {
  let busy = false, trouble
  for (const { ma } of assigned(ctx)) {
    if (ctx.team.stopped('listener')) break
    // Another channel may have been reassigned while we waited for AI or GitHub.
    const channel = assigned(ctx).find(c => c.ma === ma)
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
  let routing
  try {
    // The connection waits for messages. A channel switched on meanwhile counts at once, one that moved keeps its project.
    const before = new Map(assigned(ctx, name).map(channel => [channel.ma, channel.du_an]))
    const now = kenh => ctx.team.channels().find(channel => channel.ma === kenh)
    const kept = (kenh, ma) => saved.retry?.projects[`${kenh}/${ma}`]
    const original = (kenh, ma) => kept(kenh, ma) ?? before.get(kenh) ?? now(kenh)?.du_an
    const wanted = (kenh, nguoi, ma) => {
      const channel = now(kenh)
      return Boolean(channel && (channel.bat || kept(kenh, ma)) && original(kenh, ma) && (nguoi === undefined || !channel.nguoi_gui || channel.nguoi_gui.includes(nguoi)))
    }
    const { messages, cursor, pending, attempts } = await connection.receive(saved.cursor, { wanted, signal, attempts: saved.retry?.attempts })
    const accepted = messages.filter(m => wanted(m.kenh, m.nguoi, m.ma)).map(m => ({ ...m, du_an: original(m.kenh, m.ma), da_nhan: Boolean(kept(m.kenh, m.ma)), anh: [] }))
    routing = { attempts: saved.retry?.attempts, projects: { ...saved.retry?.projects, ...Object.fromEntries([...messages, ...pending || []].map(({ kenh, ma, nguoi }) => [`${kenh}/${ma}`, wanted(kenh, nguoi, ma) && original(kenh, ma)])) } }
    // Only retain routing decisions, never the pictures or text of a batch that Telegram will deliver again.
    let retry = cursor === saved.cursor ? saved.retry : undefined
    if (pending) retry = { attempts, projects: Object.fromEntries(pending.map(({ kenh, ma, nguoi }) => [`${kenh}/${ma}`, wanted(kenh, nguoi, ma) && original(kenh, ma)])) }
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
    // The batch comes again. Remember whose it was, or a channel moved meanwhile would take it to another repository.
    if (routing) try { ctx.team.keepRouting(name, saved.cursor, routing) } catch { /* the store does not answer at all */ }
    if (signal?.aborted) return 0
    ctx.team.connectionFailed(name, error.message)
    throw Object.assign(new Error(`${name}: ${error.message}`), { again: true })
  }
}

/** More for a ticket that is already there. False when the ticket is over and this must be something new. */
function add(ctx, ticket, messages, luu_y) {
  if (STATES[ticket.trang_thai].het) return false
  const noi_dung = messages.map(message => message.noi_dung).filter(text => text.trim()).join('\n\n') || '(chỉ có ảnh)'
  sender(ctx, ticket, 'listener')(ticket.trang_thai === 'cho-khach' ? 'khach-tra-loi' : 'bo-sung', { noi_dung, luu_y }, messages)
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
      if (ctx.team.stopped('listener') || !assigned(ctx).some(c => c.ma === channel.ma && c.du_an === channel.du_an)) return false
      const { status, code, number } = await github(ctx, { op: 'issue', source, title: messages[0].tieu_de, messages: texts, pictures })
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

export const sortMessages = (all, signal) => everyChannel(all, (ctx, channel) => sortChannel(ctx, channel, signal))
export const makeTickets = all => everyChannel(all, makeChannel)

/** Make the tickets before sorting the next channel, so it can see them even in the same round (EC-60). */
export async function sortAndMake(all, signal) {
  let quota
  const busy = await everyChannel(all, async (ctx, channel) => {
    let sorted, made
    try { if (!quota) sorted = await sortChannel(ctx, channel, signal) }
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
