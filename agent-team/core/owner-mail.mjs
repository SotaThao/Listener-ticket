// Size the parts when queuing them. Each has its own receipt, including after a restart.
const LIMIT = 4096 // Telegram
export const DECIDED = 'Bot Orca đã quyết:'
export const oneLine = text => text.replace(/[\p{Cc}\p{Zl}\p{Zp}\s]+/gu, ' ').trim()

// Telegram's adapter counts UTF-16 units. Never split a surrogate pair between messages.
const prefix = (text, size) => text.slice(0, size).replace(/[\ud800-\udbff]$/, '')
export const heading = ticket => `[${ticket.du_an}] #${ticket.so} ${prefix(oneLine(ticket.tieu_de), 200)}`

/** Keep the words of the Owner intact. Shorten the bot's explanation first. */
export function decision(ticket, lines, order) {
  const room = LIMIT - heading(ticket).length - DECIDED.length - 2
  const text = lines.filter(Boolean).join('\n'), more = '… (xem thêm trong Admin)'
  function short(size) {
    if (text.length <= size) return text
    if (lines[0].length <= size && size < lines[0].length + more.length) return lines[0]
    return prefix(text, size - more.length) + more
  }
  if (typeof order !== 'string' || !order.trim()) return [short(room)]
  const quote = `Theo lệnh của bạn: “${order}”`, left = room - quote.length - 1
  if (left >= lines[0].length) return [short(left) + '\n' + quote]

  const first = short(300) + '\n', parts = []
  for (let at = 0; at < order.length;) {
    const part = prefix(order.slice(at), room - 64 - (at ? 0 : first.length)) || order[at] // label and both numbers
    parts.push(part)
    at += part.length
  }
  return parts.map((part, i) => (i ? '' : first) + `Theo lệnh của bạn (phần ${i + 1}/${parts.length}): “${part}”`)
}
