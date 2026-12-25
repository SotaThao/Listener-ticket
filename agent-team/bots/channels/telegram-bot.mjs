// A Telegram bot as a connection of Listener. A connection has two functions and nothing else of it is known outside:
//   receive(cursor) -> { messages: [{ kenh, ma, nguoi, noi_dung, tra_loi, pictures: [Buffer] }], cursor }
//   send(place, text, replyTo) -> the id of the message. An error with `sent: false` says that it did not arrive,
//   with `never` that trying again will not help.
// It is a bot of its own (BotFather), never the session the tg-triage of today works with (EC-72). In a group its privacy
// mode has to be off, or Telegram only shows it the messages that name it.
const SECONDS = 25, MAX_PICTURE = 10 << 20, MAX_TEXT = 4096

export function telegramBot(name, { token }, { fetch = globalThis.fetch, api = 'https://api.telegram.org' } = {}) {
  /** The address holds the token, so no error of the network may be shown as it is. */
  async function call(method, body, signal) {
    let response, answer
    try {
      response = await fetch(`${api}/bot${token}/${method}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
        redirect: 'error', signal: AbortSignal.any([AbortSignal.timeout((SECONDS + 20) * 1000), ...(signal ? [signal] : [])]) })
      answer = await response.json()
    } catch { throw new Error(`Telegram không trả lời ${method}`) }
    if (answer?.ok) return answer.result
    // Telegram refused it: nothing was done. Anything from 500 on is not known.
    throw Object.assign(new Error(`Telegram từ chối ${method}: ${response.status}`), response.status < 500 ? { sent: false, never: [400, 403].includes(response.status) } : {})
  }
  async function picture(id) {
    const { file_path: path, file_size: size } = await call('getFile', { file_id: id })
    if (!/^[\w./-]+$/.test(path) || path.includes('..') || size > MAX_PICTURE) throw new Error('Ảnh không hợp lệ')
    let data
    try {
      const response = await fetch(`${api}/file/bot${token}/${path}`, { redirect: 'error', signal: AbortSignal.timeout(60000) })
      if (response.ok) data = Buffer.from(await response.arrayBuffer())
    } catch { /* told below, without the address */ }
    if (!data || data.length > MAX_PICTURE) throw new Error('Không tải được ảnh')
    return data
  }

  return {
    async receive(cursor, { wanted = () => true, signal } = {}) {
      const updates = await call('getUpdates', { ...(cursor ? { offset: Number(cursor) } : {}), timeout: SECONDS, allowed_updates: ['message'] }, signal)
      const messages = []
      for (const { message } of updates) {
        if (!message || message.from?.is_bot) continue
        const kenh = `${name}:${message.chat.id}`, noi_dung = message.text ?? message.caption ?? ''
        const image = message.photo?.at(-1) ?? (/^image\/(?:png|jpeg|webp)$/.test(message.document?.mime_type || '') ? message.document : null)
        if ((!noi_dung.trim() && !image) || !wanted(kenh)) continue
        const pictures = []
        let missing = ''
        if (image) try { pictures.push(await picture(image.file_id)) } catch (error) { missing = `\n(${error.message})` }
        messages.push({ kenh, ma: String(message.message_id), nguoi: String(message.from?.id ?? message.sender_chat?.id ?? ''), noi_dung: noi_dung + missing,
          tra_loi: message.reply_to_message ? String(message.reply_to_message.message_id) : null, pictures })
      }
      return { messages, cursor: updates.length ? String(updates.at(-1).update_id + 1) : cursor }
    },
    async send(place, text, replyTo) {
      const sent = await call('sendMessage', { chat_id: Number(place), text: text.length > MAX_TEXT ? text.slice(0, MAX_TEXT - 1) + '…' : text, link_preview_options: { is_disabled: true },
        ...(replyTo ? { reply_parameters: { message_id: Number(replyTo), allow_sending_without_reply: true } } : {}) })
      return String(sent.message_id)
    },
  }
}
