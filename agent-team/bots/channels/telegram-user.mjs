// A real Telegram account as a connection, with the same two functions as telegram-bot.mjs. The session is open in the gate
// alone (telegram-gate.mjs). Listener and Điều phối ask it here, each over the socket in the data folder.
import { existsSync, readFileSync } from 'node:fs'
import { createConnection } from 'node:net'
import { join } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'

const SECONDS = 25, REACH_MS = 20000, MAX_SOCKET = 100

/** Where the gate listens. Windows has no socket file: the pipe has a random name, kept in a file only this account may read. */
export const pipeFile = home => join(home, 'cong-telegram.json')
export function gateAddress(home) {
  if (process.platform === 'win32') return existsSync(pipeFile(home)) ? JSON.parse(readFileSync(pipeFile(home), 'utf8')).ong : null
  const path = join(home, 'telegram.sock')
  if (Buffer.byteLength(path) > MAX_SOCKET) throw Object.assign(new Error(`Đường dẫn "${path}" dài quá ${MAX_SOCKET} byte nên không mở được Cổng Telegram. Hãy đặt thư mục dữ liệu ở đường dẫn ngắn hơn.`), { sent: false })
  return path
}

const once = (address, request, { signal, timeoutMs }) => new Promise((resolve, reject) => {
  let asked = false, raw = ''
  const socket = createConnection(address)
  const lost = why => reject(Object.assign(new Error('Cổng Telegram ngắt giữa chừng.'), { asked, cause: why }))
  const stop = () => { socket.destroy(); reject(signal.reason) }
  signal?.addEventListener('abort', stop, { once: true })
  socket.setEncoding('utf8')
  socket.setTimeout(timeoutMs, () => { socket.destroy(); lost() })
  socket.on('connect', () => { asked = true; socket.write(JSON.stringify(request) + '\n') })
  socket.on('data', data => { raw += data })
  socket.on('error', lost)
  socket.on('close', () => {
    signal?.removeEventListener('abort', stop)
    try { resolve(JSON.parse(raw)) } catch (error) { lost(error) }
  })
})

/** Ask the gate once. It starts together with the bots, so one that is not there yet is waited for. `repeat`: asking twice does no harm. */
export async function askGate(home, request, { signal, timeoutMs = 60000, reachMs = REACH_MS, repeat = false } = {}) {
  for (const until = Date.now() + reachMs; ; await wait(200, undefined, { signal })) {
    signal?.throwIfAborted()
    const address = gateAddress(home)
    let answer
    try {
      if (address) answer = await once(address, request, { signal, timeoutMs })
    } catch (error) {
      if (signal?.aborted) throw error
      if (error.asked && !repeat) throw new Error('Cổng Telegram ngắt trước khi trả lời.')
    }
    if (answer?.ok) return answer.ket_qua
    if (answer) {
      const { ok, loi, ...more } = answer
      throw Object.assign(new Error(loi), more)
    }
    if (Date.now() > until) throw Object.assign(new Error('Cổng Telegram chưa chạy.'), { sent: false, network: true })
  }
}

export function telegramUser(name, { home }) {
  const seconds = Math.max(1, Math.min(SECONDS, Number(process.env.AGENT_TEAM_TG_POLL_SECONDS) || SECONDS))
  let known = 0 // the last message whose address Listener has already heard, while its picture was still on the way
  return {
    async receive(cursor, { wanted = () => true, arrived = () => {}, onUnassigned, onStart, signal } = {}) {
      const { tin, cho, la, ma, loi } = await askGate(home, { lenh: 'nhan', ten: name, cursor: cursor ? Number(cursor) : null, biet: known, giay: seconds },
        { signal, timeoutMs: (seconds + 20) * 1000, repeat: true })
      const address = ({ chat, ma, nguoi }) => ({ kenh: `${name}:${chat}`, ma, nguoi })
      for (const { chat, ten_chat, nguoi, ten_nguoi } of la) onUnassigned?.({ kenh: `${name}:${chat}`, ten: ten_chat, loai: 'nhom', nguoi, ten_nguoi, luc: Date.now() })
      for (const { chat, ten_chat, ma: payload } of ma) await onStart?.({ chatId: chat, ten: ten_chat, nguoi: chat, payload })
      if (loi && !tin.length && !cho.length && !la.length && !ma.length) throw new Error(loi)
      const take = new Set([...tin, ...cho].filter(message => { const { kenh, ma, nguoi } = address(message); return wanted(kenh, nguoi, ma) }))
      if (take.size) arrived()
      known = cho.at(-1)?.dong ?? known
      return {
        messages: tin.filter(message => take.has(message)).map(message => ({ ...address(message), noi_dung: message.noi_dung, tra_loi: message.tra_loi, pictures: message.anh.map(data => Buffer.from(data, 'base64')) })),
        cursor: tin.length ? String(tin.at(-1).dong) : cursor,
        ...(cho.length ? { pending: cho.map(address), attempts: 0 } : {}),
      }
    },
    async send(place, text, replyTo) {
      return (await askGate(home, { lenh: 'gui', ten: name, den: String(place), noi_dung: text, tra_loi: replyTo ? String(replyTo) : null }, { timeoutMs: 300000 })).ma
    },
  }
}
