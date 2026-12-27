// Puts the step journal around an Agent that works in a sandbox. The Agent only writes notes into its own folder; this
// program, outside, checks them, takes the code of that moment and saves both. So the Agent needs no key and no Git of ours.
import { createHash } from 'node:crypto'
import { copyFileSync, existsSync, lstatSync, mkdirSync, readdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { Refused } from '../step-journal/note.mjs'
import { putBack, takeFrom } from '../step-journal/snapshot.mjs'
import { answer } from '../step-journal/store.mjs'
import { guide, left } from './context.mjs'

const NOTE = /^buoc-(\d{1,3})\.md$/
const pictures = dir => existsSync(dir) ? readdirSync(dir).filter(name => /^[\w.-]+\.png$/.test(name) && lstatSync(join(dir, name)).isFile()) : []
const carry = (from, to) => { mkdirSync(to, { recursive: true }); for (const name of pictures(from)) copyFileSync(join(from, name), join(to, name)) }

export async function ask(ctx, lease, request) {
  const reply = await answer(ctx.journal, JSON.stringify({ ...request, ticket: lease.ticket, token: lease.token }))
  if (!reply.ok) throw new Refused(reply.code, reply.message)
  return reply
}

/**
 * `goOn(saved)`: whether the code of the last step is where this Agent starts. `why`: what was wrong with the last try.
 * Returns an Agent that takes what runAgent takes.
 */
export function journaled(ctx, lease, { approval, goOn = () => true, why = '', every = 1000, onSaved = () => {} } = {}) {
  return async options => {
    const dir = options.ticketDir, repo = join(dir, 'repo'), box = join(dir, 'journal')
    const kept = join(ctx.evidence, 'ticket-' + lease.ticket, 'duyet-' + approval)
    mkdirSync(box, { recursive: true })
    const saved = await ask(ctx, lease, { op: 'get' })
    let before = ''
    if (saved.buoc) {
      const same = saved.base === lease.base && goOn(saved)
      if (same) {
        await putBack(ctx.mirror, { ...saved, patch: Buffer.from(saved.patch, 'base64') }, repo)
        carry(kept, join(dir, 'evidence'))
      }
      before = `\n## Nhật ký của các bước trước\n${same ? 'Code trong `repo/` đã là code của bước gần nhất.' : 'Code trong `repo/` KHÔNG phải code của các bước này. Chỉ đọc để tham khảo.'} Đánh số bước tiếp theo từ ${saved.buoc + 1}.\n\n${saved.tom_tat}`
    }
    const seen = new Map(), sizes = new Map()
    let busy = Promise.resolve(), lost = null
    /** Save the notes that are new. A note still being written changes between two looks and waits for the next one. */
    const save = (last = false) => busy = busy.then(async () => {
      for (const name of readdirSync(box).filter(name => NOTE.test(name)).sort((a, b) => NOTE.exec(a)[1] - NOTE.exec(b)[1])) {
        const data = left(box, name), hash = data && createHash('sha256').update(data).digest('hex')
        if (!data || seen.get(name) === hash) continue
        if (!last && sizes.get(name) !== hash) { sizes.set(name, hash); continue }
        const mark = (ending, text) => writeFileSync(join(box, name.replace(/md$/, ending)), text + '\n')
        try {
          const failed = /^Kết quả: *không thành/mi.test(data.toString('utf8'))
          const { cay, patch } = await takeFrom(ctx.mirror, lease.base, repo)
          const { buoc } = await ask(ctx, lease, { op: 'put', note: data.toString('utf8'), trang_thai: failed ? 'that-bai' : 'xong', cay, patch: patch.toString('base64') })
          carry(join(dir, 'evidence'), kept)
          seen.set(name, hash)
          mark('ok', `Đã lưu bước ${buoc}.`)
          onSaved(buoc, cay)
        } catch (error) {
          if (!(error instanceof Refused)) throw error
          if (error.code !== 'store') seen.set(name, hash) // the store may answer next time, a bad note stays bad
          mark('sua', error.message)
        }
      }
    }).catch(error => { lost = error })
    const watch = setInterval(save, every)
    try {
      return await options.agent({ ...options, agent: undefined,
        prompt: [options.prompt, guide('NHAT-KY.md').replaceAll('{thu_muc}', box), before, why && `\n## Lần trước chưa được nhận\n${why}\nSửa đúng điều này rồi ghi lại kết quả.`].filter(Boolean).join('\n') })
    } finally {
      clearInterval(watch)
      await save(true)
      if (lost) console.error(`[bots] nhật ký #${lease.ticket}: ${lost.message}`)
    }
  }
}
