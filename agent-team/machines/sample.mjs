// The sample for a new machine (MM-86): the same way as a real job, with a small page of our own and no ticket.
import { randomBytes } from 'node:crypto'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { answerOf, left } from '../bots/context.mjs'
import { readablePng } from '../bots/png.mjs'
import { commitBaseline, pngSize } from '../bots/tg-triage.mjs'
import { agentOf } from './accounts.mjs'

export const PAGE = '<!doctype html>\n<html lang="vi">\n<meta charset="utf-8">\n<title>Việc mẫu</title>\n<h1>Chưa sửa</h1>\n</html>\n'
const ORDER = `# Việc mẫu để thử máy

Đây là việc thử, không thuộc ticket nào. Làm đúng ba bước rồi dừng.

1. Đọc mã trong \`context/ma.txt\`. Trong \`repo/trang.html\`, đổi chữ "Chưa sửa" thành đúng mã đó. Không đổi gì khác, không tạo tệp khác trong \`repo/\`.
2. Mở tệp \`repo/trang.html\` bằng trình duyệt của máy (xem mục "Trình duyệt trên máy này"). Chụp ảnh trang, lưu vào \`evidence/thu.png\`.
3. Ghi \`RESULT.json\`: \`{ "ma": "<mã>" }\`.`

/** Gives the sample to one machine and says how it went: { dat, ly_do }, or { huy } when the machine was taken out meanwhile. */
export async function trySample({ home, desk, ten, model, effort, signal }) {
  if (!agentOf(model)) return Promise.resolve({ dat: false, ly_do: `Máy trạm không chạy được model ${model} qua Orca. Đổi model của bước sửa trong Admin rồi kiểm lại.` })
  const root = join(home, 'may-tram')
  mkdirSync(root, { recursive: true, mode: 0o700 })
  const dir = mkdtempSync(join(root, 'thu-')), ma = 'thu-' + randomBytes(6).toString('hex')
  for (const name of ['context', 'evidence', 'journal', 'repo']) mkdirSync(join(dir, name))
  writeFileSync(join(dir, 'context', 'ma.txt'), ma)
  writeFileSync(join(dir, 'repo', 'trang.html'), PAGE)
  const judge = () => {
    const page = left(join(dir, 'repo'), 'trang.html')?.toString('utf8'), wanted = PAGE.replace('Chưa sửa', ma)
    // On Windows an agent easily does this to every file it writes, and nobody sees it in the text.
    if (page !== wanted && page?.replace(/^\uFEFF/, '').replaceAll('\r\n', '\n').trim() === wanted.trim()) return 'Agent sửa đúng chữ nhưng làm đổi đầu tệp hoặc cách xuống dòng.'
    if (page !== wanted) return 'Agent chưa sửa đúng tệp.'
    try { if (answerOf(dir, 'RESULT.json').ma !== ma) return 'Agent ghi sai mã.' } catch (error) { return error.message }
    try { if (!readablePng(pngSize(join(dir, 'evidence', 'thu.png')).data)) return 'Ảnh chụp không đọc được.' } catch { return 'Agent không chụp được ảnh bằng trình duyệt.' }
    return ''
  }
  try {
    await commitBaseline(join(dir, 'repo'))
    if (signal?.aborted) return { huy: true } // removed while preparing the sample
    const job = { id: ma, ten: 'viec-mau', dir, model, effort, cai_dat: null, chuan_bi: [], bo_qua: '^(?!)', prompt: `${ORDER}\n\nThư mục làm việc: \`${dir}\`` }
    const { huy, loi } = await new Promise(answer => desk.give(ten, { ...job, sample: true }, { events() {}, answer }))
    if (huy || signal?.aborted) return { huy: true }
    const wrong = loi ? loi.reason || (loi.quota ? 'Tài khoản AI trên máy đã hết hạn mức.' : loi.message) : judge()
    return { dat: !wrong, ly_do: wrong }
  } finally { rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }) }
}
