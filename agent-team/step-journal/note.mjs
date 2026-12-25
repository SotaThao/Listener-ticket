// What a step says, as Markdown a person and any Agent can read. The fields at the top are JSON values, which is also YAML.
export const STEP = ['Đã hiểu', 'Đã thử', 'Đã chọn', 'Đã đổi', 'Chưa chắc', 'Bước tiếp theo']
export const FINAL = ['Nguyên nhân', 'Cách sửa', 'Đã thử nhưng không được', 'Bài học']
const NOTE_LIMIT = 60000

export class Refused extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
  }
}

/** { title, parts: { heading: text } }. Every heading has to be there and to say something, "Không có" is enough. */
export function parseNote(text, headings) {
  if (typeof text !== 'string' || text.length > NOTE_LIMIT) throw new Refused('note', `Nhật ký phải là chữ và ngắn hơn ${NOTE_LIMIT} ký tự.`)
  const lines = text.replace(/^\ufeff/, '').replace(/\r\n?/g, '\n').normalize('NFC').replace(/^---\n[\s\S]*?\n---\n/, '').split('\n')
  const parts = {}
  let title = '', current = null
  for (const line of lines) {
    const heading = /^## +(.+?)\s*$/.exec(line)?.[1]
    if (headings.includes(heading)) {
      if (parts[heading]) throw new Refused('note', `Mục "${heading}" có hai lần.`)
      parts[current = heading] = []
    } else if (current) parts[current].push(line)
    else title ||= /^# +(?:Bước \d+: *)?(.+?)\s*$/.exec(line)?.[1] || ''
  }
  for (const heading of Object.keys(parts)) parts[heading] = parts[heading].join('\n').trim()
  const missing = headings.filter(heading => !parts[heading])
  if (!title) missing.unshift('tên ở dòng "# ..."')
  if (missing.length) throw new Refused('note', 'Nhật ký thiếu: ' + missing.join(', ') + '. Không có gì để ghi thì viết "Không có".')
  return { title: title.slice(0, 200), parts }
}

export function format(fields, title, parts) {
  return ['---', ...Object.entries(fields).map(([name, value]) => `${name}: ${JSON.stringify(value)}`), '---', '', '# ' + title,
    ...Object.entries(parts).flatMap(([heading, text]) => ['', '## ' + heading, '', text]), ''].join('\n')
}

export function readFields(text) {
  const fields = {}
  for (const line of (/^---\n([\s\S]*?)\n---\n/.exec(text)?.[1] || '').split('\n')) {
    const at = line.indexOf(': ')
    if (at > 0) fields[line.slice(0, at)] = JSON.parse(line.slice(at + 2))
  }
  return fields
}
