// A Telegram bot as a connection of Listener. A connection has two functions and nothing else of it is known outside:
//   receive(cursor) -> { messages: [{ kenh, ma, nguoi, noi_dung, tra_loi, pictures: [Buffer] }], cursor }
//   send(place, text, replyTo) -> the id of the message. An error with `sent: false` says that it did not arrive,
//   with `never` that trying again will not help.
// It is a bot of its own (BotFather), never the session the tg-triage of today works with (EC-72). In a group its privacy
// mode has to be off, or Telegram only shows it the messages that name it.
const SECONDS = 25, MAX_PICTURE = 10 << 20, MAX_TEXT = 4096, PICTURE_TRIES = 3

export const telegramApiBase = override => (override || process.env.AGENT_TEAM_TELEGRAM_API || 'https://api.telegram.org').replace(/\/+$/, '')

/** One Telegram Bot API call. Never includes the token in thrown errors. */
export async function telegramCall(token, method, body = {}, { fetch = globalThis.fetch, api, signal, timeoutMs = 15000 } = {}) {
  const base = telegramApiBase(api)
  let response, answer
  try {
    const signals = [AbortSignal.timeout(timeoutMs), ...(signal ? [signal] : [])]
    response = await fetch(`${base}/bot${token}/${method}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
      redirect: 'error',
      signal: AbortSignal.any(signals),
    })
    answer = await response.json()
  } catch (error) {
    if (signal?.aborted) throw error
    throw Object.assign(new Error(`Telegram không trả lời ${method}`), { network: true })
  }
  if (answer?.ok) return answer.result
  throw Object.assign(
    new Error(`Telegram từ chối ${method}: ${response.status}`),
    { status: response.status, ...(response.status < 500 ? { sent: false, never: [400, 403].includes(response.status) } : {}) },
  )
}

/** Check a Telegram bot token with getMe + getWebhookInfo without changing anything on Telegram. */
export async function inspectTelegramBot(token, opts = {}) {
  const me = await telegramCall(token, 'getMe', {}, opts)
  const webhook = await telegramCall(token, 'getWebhookInfo', {}, opts)
  return {
    id: me.id,
    username: me.username || '',
    first_name: me.first_name || '',
    can_read_all_group_messages: Boolean(me.can_read_all_group_messages),
    webhook_url: typeof webhook?.url === 'string' ? webhook.url.trim() : '',
  }
}

const senderName = message => {
  const full = [message.from?.first_name, message.from?.last_name].filter(Boolean).join(' ').trim()
  return full || message.from?.username || message.sender_chat?.title || ''
}

const placeInfo = message => {
  const isPrivate = message.chat?.type === 'private'
  const ten = isPrivate ? (senderName(message) || String(message.chat?.id ?? '')) : (message.chat?.title || String(message.chat?.id ?? ''))
  return { ten, loai: isPrivate ? 'rieng' : 'nhom', isPrivate }
}

const startPayload = text => {
  if (typeof text !== 'string') return null
  const match = /^\/start(?:@[A-Za-z0-9_]+)?(?:\s+(\S+))?(?:\s|$)/.exec(text.trim())
  return match ? (match[1] ?? '') : null
}

export function telegramBot(name, { token }, { fetch = globalThis.fetch, api } = {}) {
  const base = telegramApiBase(api)
  const pollSeconds = Math.max(1, Math.min(SECONDS, Number(process.env.AGENT_TEAM_TG_POLL_SECONDS) || SECONDS))
  /** The address holds the token, so no error of the network may be shown as it is. */
  async function call(method, body, signal) {
    return telegramCall(token, method, body, { fetch, api: base, signal, timeoutMs: (pollSeconds + 20) * 1000 })
  }
  async function picture(id, signal) {
    const { file_path: path, file_size: size } = await call('getFile', { file_id: id }, signal)
    if (typeof path !== 'string' || !/^[\w./-]+$/.test(path) || path.includes('..') || size > MAX_PICTURE) throw Object.assign(new Error('Ảnh không hợp lệ'), { never: true })
    let response, data
    try {
      response = await fetch(`${base}/file/bot${token}/${path}`, { redirect: 'error', signal: AbortSignal.any([AbortSignal.timeout(60000), ...(signal ? [signal] : [])]) })
      if (response.ok) data = Buffer.from(await response.arrayBuffer())
    } catch { /* told below, without the address */ }
    if (!data?.length || data.length > MAX_PICTURE) throw Object.assign(new Error('Không tải được ảnh'), { never: data?.length > MAX_PICTURE || [400, 403, 404].includes(response?.status) })
    return data
  }

  const address = message => ({ kenh: `${name}:${message.chat.id}`, ma: String(message.message_id), nguoi: String(message.from?.id ?? message.sender_chat?.id ?? '') })
  let last
  return {
    async receive(cursor, { wanted = () => true, arrived = () => {}, onUnassigned, onStart, signal, attempts = last?.cursor === cursor ? last?.attempts : 0 } = {}) {
      const updates = await call('getUpdates', { ...(cursor ? { offset: Number(cursor) } : {}), timeout: pollSeconds, allowed_updates: ['message'] }, signal)
      // Inspect /start commands and unassigned chats before deciding which customer messages to take.
      const startUpdates = new Set()
      for (const update of updates) {
        const { message } = update
        if (!message || message.from?.is_bot || !message.chat) continue
        const text = message.text ?? ''
        const payload = startPayload(text)
        const { ten, loai, isPrivate } = placeInfo(message)
        if (payload !== null) {
          // /start never becomes a customer message.
          startUpdates.add(update)
          if (isPrivate && onStart) {
            await onStart({
              chatId: String(message.chat.id),
              ten,
              nguoi: String(message.from?.id ?? ''),
              payload,
            })
          }
          continue
        }
        if (onUnassigned) {
          const { kenh, nguoi } = address(message)
          onUnassigned({
            kenh,
            ten,
            loai,
            nguoi,
            ten_nguoi: senderName(message),
            luc: Date.now(),
          })
        }
      }
      // All of them have arrived now. Whether they are wanted must not depend on how long a picture takes.
      const take = new Set(updates.filter(update => {
        const { message } = update
        if (!message || message.from?.is_bot || startUpdates.has(update)) return false
        const { kenh, ma, nguoi } = address(message)
        return wanted(kenh, nguoi, ma)
      }))
      if (take.size) arrived()
      const messages = []
      for (const [index, update] of updates.entries()) {
        if (!take.has(update)) continue
        const { update_id, message } = update
        const { kenh, ma, nguoi } = address(message), noi_dung = message.text ?? message.caption ?? ''
        const image = message.photo?.at(-1) ?? (/^image\/(?:png|jpeg|webp)$/.test(message.document?.mime_type || '') ? message.document : null)
        if (!noi_dung.trim() && !image) continue
        const pictures = []
        let missing = ''
        if (image) try { pictures.push(await picture(image.file_id, signal)) } catch (error) {
          if (signal?.aborted) throw error
          // Acknowledge only the prefix. The caller saves the routing of all unprocessed messages with the failed offset.
          const count = String(update_id) === cursor ? attempts + 1 : 1
          if (!error.never && count < PICTURE_TRIES) {
            last = { cursor: String(update_id), attempts: count }
            const pending = updates.slice(index).flatMap(u => u.message && !u.message.from?.is_bot && !startUpdates.has(u) ? [address(u.message)] : [])
            return { ...last, messages, pending }
          }
          missing = `\n(Thiếu ảnh: ${error.message})`
        }
        messages.push({ kenh, ma, nguoi, noi_dung: noi_dung + missing,
          tra_loi: message.reply_to_message ? String(message.reply_to_message.message_id) : null, pictures })
      }
      if (updates.length) last = undefined
      return { messages, cursor: updates.length ? String(updates.at(-1).update_id + 1) : cursor }
    },
    async send(place, text, replyTo) {
      const sent = await call('sendMessage', { chat_id: Number(place), text: text.length > MAX_TEXT ? text.slice(0, MAX_TEXT - 1) + '…' : text, link_preview_options: { is_disabled: true },
        ...(replyTo ? { reply_parameters: { message_id: Number(replyTo), allow_sending_without_reply: true } } : {}) })
      return String(sent.message_id)
    },
  }
}
