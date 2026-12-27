#!/usr/bin/env node
// Runs one bot:  node run.mjs <settings.json> <listener|ba|dev|qa|giao|dieu-phoi> [machine]
// or every bot under the supervisor:  node run.mjs <settings.json> tat-ca
// or the gate for the machines the Owner added on Admin:  node run.mjs <settings.json> cong-may
// or the gate that has the sessions of real Telegram accounts, started by the supervisor:  node run.mjs <settings.json> telegram
// or one command of the bot of Orca, see orca-bot.mjs:  node run.mjs <settings.json> bot xem
// `dev` with a machine fixes what was given to that machine, without one it writes the proposals. Every bot is a process of
// its own, so one that stands still holds up nobody else (MM-96). Stopping it is always safe: it goes on where it was.
// A bot serves every project: which one it works for is written on the ticket it takes.
import { existsSync, mkdirSync, readFileSync, realpathSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { settingsOf } from '../core/settings.mjs'
import { openTeam } from '../core/team.mjs'
import { Refused } from '../step-journal/note.mjs'
import { handsOf } from '../machines/hands.mjs'
import { runGate } from '../machines/main.mjs'
import { clarify } from './ba.mjs'
import { telegramBot } from './channels/telegram-bot.mjs'
import { telegramUser } from './channels/telegram-user.mjs'
import { context, sender } from './context.mjs'
import { assign, checkGitHub, lookAtMachines, report, withoutGitHub } from './coordinator.mjs'
import { fix, propose } from './dev.mjs'
import { receive, sendOne, sortAndMake } from './listener.mjs'
import { botDesk, command } from './orca-bot.mjs'
import { accept, live, reproduce } from './qa.mjs'
import { deliver, watch } from './release.mjs'
import { summarize } from './summary.mjs'
import { runSupervisor } from './supervisor.mjs'
import { runTelegramGate } from './telegram-gate.mjs'
import { sandboxEnv } from './tg-triage.mjs'

const WORK = { 'dang-lam-ro': clarify, 'dang-tai-hien': reproduce, 'dang-de-xuat': propose, 'san-sang': assign, 'dang-chuyen': assign, 'dang-lam': fix, 'dang-kiem': accept, 'dang-giao': deliver, 'da-trien-khai': live }
const TRIES = 3 // MM-77: the same ticket failing again and again goes to the Owner
const PAUSE = 5000, LATER = 60000
const KINDS = { 'telegram-bot': telegramBot, 'telegram-user': telegramUser }

/** One ticket of this bot. Returns how long to wait before the next: 0 when there may be more to do. */
export async function turn(ctx, by, name, { may, failures = new Map(), work = WORK, skipProjects, leave } = {}) {
  const { team } = ctx, claim = team.claim(by, name, { may, skipProjects, leave })
  if (!claim) return skipProjects?.size ? LATER : PAUSE
  const { ticket } = claim, key = `${ticket.id} ${ticket.trang_thai}`
  try {
    await work[ticket.trang_thai](ctx.of(ticket.du_an), claim)
    failures.delete(key)
    return 0
  } catch (error) {
    if (['stale', 'changed', 'stopped'].includes(error.code)) return 0 // stopped by the Owner, or the customer wrote more: look at it as it is now
    console.error(`[${name}] ${ticket.du_an}#${ticket.so} ${ticket.trang_thai}: ${error.message}`)
    if (error.quota) {
      if (team.holds(claim)) team.release(claim)
      team.notice(ticket.id, 'het-quota', [error.reason, 'Việc dừng lại ở bước gần nhất và tự làm tiếp khi có hạn mức mới.'].filter(Boolean).join(' ')) // EC-13
      return LATER
    }
    if (error.again) {
      if (by !== 'giao') return LATER
      // Keep the failed ticket in its place. Try each other project before sleeping or retrying this one.
      if (team.holds(claim)) team.release(claim)
      skipProjects ??= new Set()
      skipProjects.add(ticket.du_an)
      return turn(ctx, by, name, { may, failures, work, skipProjects, leave })
    }
    const count = (failures.get(key) || 0) + 1
    failures.set(key, count)
    if (count < TRIES) return PAUSE
    failures.delete(key)
    const why = `Bot ${by} không làm được sau ${TRIES} lần: ${error.message}`
    if (team.holds(claim)) {
      const say = sender(ctx, claim, by)
      if (ticket.trang_thai === 'da-trien-khai') say('kiem-khong-dat', { ly_do: why, chua_ket_luan: true })
      else say('hoi-owner', { cau_hoi: why, ly_do: why })
    }
    return 0
  }
}

/** The connections of the settings: { "tg-thu": { "loai": "telegram-bot", "khoa": "<file with the token>" } }.
 *  When `team` is passed, a missing or unreadable token records an error on that connection without crashing other connections or Listener. */
export function connect(settings, team = null) {
  const out = {}
  for (const [name, entry] of Object.entries(settings.ket_noi || {})) {
    const { loai, khoa } = entry || {}
    if (!KINDS[loai]) {
      const msg = `Không có bộ nối loại "${loai}".`
      if (!team) throw new Error(msg)
      team.connectionFailed(name, msg, true)
      continue
    }
    if (loai === 'telegram-user') { // its key and its session are the gate's alone
      out[name] = KINDS[loai](name, { home: settings.home })
      continue
    }
    let token
    try {
      token = readFileSync(khoa, 'utf8').trim()
      if (!token) throw new Error('tệp khóa trống')
    } catch {
      const msg = 'Thiếu hoặc không đọc được tệp token của kết nối này.'
      if (!team) throw new Error(`${name}: ${msg}`)
      team.connectionFailed(name, msg, true)
      continue
    }
    out[name] = KINDS[loai](name, { token })
  }
  return out
}

async function main() {
  const [file, bot, may, far] = process.argv.slice(2)
  if (!file || !existsSync(file) || !['tat-ca', 'listener', 'ba', 'dev', 'qa', 'giao', 'dieu-phoi', 'cong-may', 'telegram', 'bot'].includes(bot)) {
    console.error('Cách dùng: node run.mjs <cài đặt.json> <tat-ca|listener|ba|dev|qa|giao|dieu-phoi|cong-may|telegram|bot> [tên máy, hoặc lệnh của bot]')
    process.exit(1)
  }
  if (bot === 'tat-ca') {
    await runSupervisor(file)
    return
  }
  const settings = settingsOf(file)
  mkdirSync(settings.home, { recursive: true, mode: 0o700 })
  const team = openTeam(join(settings.home, 'team.sqlite'))
  const stop = new AbortController()
  let exiting = false
  const bindShutdown = clean => {
    const end = () => {
      if (exiting) return
      exiting = true
      stop.abort()
      try { clean?.() } catch { /* ignore */ }
      try { team.close() } catch { /* ignore */ }
      process.exit(0)
    }
    for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, end)
    if (process.env.AGENT_TEAM_SUPERVISED === '1' && process.connected) {
      process.on('message', msg => { if (msg?.lenh === 'dung') end() })
      process.on('disconnect', end)
    }
    return end
  }

  if (bot === 'cong-may') {
    const gate = await runGate({ settings: file, given: settings, team })
    console.log(`[cong-may] ${gate.address.url}`)
    bindShutdown(() => gate.close())
    return
  }
  if (bot === 'telegram') {
    // Not `bindShutdown`: the sessions have to be closed before this process ends, or the next one finds them open.
    const end = code => { team.close(); process.exit(code) }
    let gate, over = false
    const stopGate = () => { over = true; gate?.close().then(() => end(0)) }
    for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, stopGate)
    if (process.env.AGENT_TEAM_SUPERVISED === '1' && process.connected) {
      process.on('message', msg => { if (msg?.lenh === 'dung') stopGate() })
      process.on('disconnect', stopGate)
    }
    try { gate = await runTelegramGate({ file, home: settings.home, team, onEnd: () => end(1) }) } catch (error) {
      console.error(`[telegram] ${error.message}`)
      end(1)
    }
    if (over) stopGate()
    return
  }
  if (bot === 'bot') {
    try { console.log(JSON.stringify(command({ home: settings.home, team, models: settings.models, cfg: { routes: settings.routes } }, process.argv.slice(4)), null, 2)) } catch (error) {
      console.error(error instanceof Refused ? error.message : error.stack)
      process.exitCode = 1
    } finally { team.close() }
    return
  }
  // Started by the gate: the Agent works on that machine, and the gate says whether it is there.
  const remote = far === '--xa' && process.send
  if (remote) process.on('disconnect', () => process.exit(0))
  const ctx = context({ home: settings.home, team, models: settings.models, routes: settings.routes, sandbox: settings.sandbox, quota: settings.quota, journals: settings.nhat_ky, ...(remote ? { deps: { agent: handsOf(process) } } : {}) })
  Object.assign(process.env, sandboxEnv(ctx))
  const name = may ? `${bot}-${may}` : bot
  bindShutdown()
  /** Do `body` for ever. It says how long to wait. An error of one round is written down and does not end the bot. */
  const loop = async body => {
    while (!stop.signal.aborted) {
      let pause
      try { pause = await body() } catch (error) {
        if (stop.signal.aborted) break
        console.error(`[${name}] ${error.message}`)
        pause = error.more ? 0 : LATER
      }
      if (pause && !stop.signal.aborted) await new Promise(done => {
        const t = setTimeout(done, pause)
        stop.signal.addEventListener('abort', () => { clearTimeout(t); done() }, { once: true })
      })
    }
  }
  const failures = new Map(), tickets = () => turn(ctx, bot, name, { may, failures })
  const more = something => something ? 0 : PAUSE
  if (may && !remote) { const beat = () => { try { team.beat(may) } catch (error) { console.error(`[${name}] ${error.message}`) } }; beat(); setInterval(beat, 20000).unref() }
  if (bot === 'listener') {
    const connections = connect(settings, team)
    await Promise.all([
      ...Object.entries(connections).map(([key, connection]) => loop(async () => { await receive(ctx, key, connection, stop.signal); return 1000 })),
      loop(async () => { if (team.stopped('listener')) return PAUSE; return more(await sortAndMake(ctx, stop.signal)) }),
      loop(async () => more(await sendOne(ctx, name, connections))),
    ])
  } else if (bot === 'giao') {
    await Promise.all([loop(tickets), loop(async () => { await watch(ctx); return LATER })])
  } else if (bot === 'dieu-phoi') {
    const { ten } = settings.bot_orca || {}, desk = ten && botDesk(ctx, { ten, program: `node "${fileURLToPath(import.meta.url)}" "${resolve(file)}" bot` })
    const to = settings.bao_cao, connections = to?.ket_noi ? connect(settings, team) : {}, connection = to?.ket_noi && to?.den ? connections[to.ket_noi] : null
    await Promise.all([loop(() => { const broken = withoutGitHub(ctx); return turn(ctx, bot, name, { failures, leave: ticket => broken(ticket) || Boolean(desk?.leave(ticket)) }) }), loop(async () => { lookAtMachines(ctx); return PAUSE }),
      loop(async () => { await checkGitHub(ctx); return LATER }),
      ...(desk ? [loop(async () => await desk.tell() ? PAUSE : LATER)] : []),
      ...(connection ? [loop(async () => more(await report(ctx, name, text => connection.send(to.den, text)))),
        // A mistake in the numbers is written down by the loop and stops neither the reports above nor any other bot.
        loop(() => { summarize(ctx, to.gio); return LATER })] : [])])
  } else await loop(tickets)
}

// Node gives the real path here, but the one that was typed there (macOS: /tmp is a link).
if (process.argv[1] && realpathSync(fileURLToPath(import.meta.url)) === realpathSync(process.argv[1])) await main()
