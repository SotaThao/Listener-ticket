// The sample for a new machine (MM-86): the same way as a real job, with a small page of our own and no ticket.
import { randomBytes } from 'node:crypto'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { answerOf, left } from '../bots/context.mjs'
import { readablePng } from '../bots/png.mjs'
import { commitBaseline, pngSize, splitModel } from '../bots/tg-triage.mjs'

export const PAGE = '<!doctype html>\n<html lang="vi">\n<meta charset="utf-8">\n<title>Việc mẫu</title>\n<h1>Chưa sửa</h1>\n</html>\n'
const ORDER = `# Việc mẫu để thử máy

Đây là việc thử, không thuộc ticket nào. Làm đúng ba bước rồi dừng.

1. Đọc mã trong \`context/ma.txt\`. Trong \`repo/trang.html\`, đổi chữ "Chưa sửa" thành đúng mã đó. Không đổi gì khác, không tạo tệp khác trong \`repo/\`.
2. Mở tệp \`repo/trang.html\` bằng công cụ trình duyệt playwright. Nếu trình duyệt không mở được tệp trên máy, chạy \`node\` để phục vụ tệp ở 127.0.0.1 rồi mở, xong thì tắt. Chụp ảnh trang, lưu vào \`evidence/thu.png\`.
3. Ghi \`RESULT.json\`: \`{ "ma": "<mã>" }\`.`

/** Gives the sample to one machine and says how it went: { dat, ly_do }. */
export function trySample({ home, desk, ten, model, effort }) {
  if (splitModel(model).provider !== 'codex') return Promise.resolve({ dat: false, ly_do: 'Máy trạm hiện chỉ chạy model của Codex. Đổi model của bước sửa trong Admin rồi kiểm lại.' })
  const root = join(home, 'may-tram')
  mkdirSync(root, { recursive: true, mode: 0o700 })
  const dir = mkdtempSync(join(root, 'thu-')), ma = 'thu-' + randomBytes(6).toString('hex')
  for (const name of ['context', 'evidence', 'journal', 'repo']) mkdirSync(join(dir, name))
  writeFileSync(join(dir, 'context', 'ma.txt'), ma)
  writeFileSync(join(dir, 'repo', 'trang.html'), PAGE)
  const judge = () => {
    if (left(join(dir, 'repo'), 'trang.html')?.toString('utf8') !== PAGE.replace('Chưa sửa', ma)) return 'Agent chưa sửa đúng tệp.'
    try { if (answerOf(dir, 'RESULT.json').ma !== ma) return 'Agent ghi sai mã.' } catch (error) { return error.message }
    try { if (!readablePng(pngSize(join(dir, 'evidence', 'thu.png')).data)) return 'Ảnh chụp không đọc được.' } catch { return 'Agent không chụp được ảnh bằng trình duyệt.' }
    return ''
  }
  return commitBaseline(join(dir, 'repo')).then(() => new Promise(done => desk.give(ten, { id: ma, dir, model, effort, cai_dat: null, chuan_bi: [], bo_qua: '^(?!)', prompt: `${ORDER}\n\nThư mục làm việc: \`${dir}\`` }, {
    events: () => {},
    answer: ({ loi }) => { const wrong = loi ? loi.quota ? 'Tài khoản AI trên máy đã hết hạn mức.' : loi.reason || loi.message : judge(); done({ dat: !wrong, ly_do: wrong }) },
  }))).finally(() => rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }))
}
