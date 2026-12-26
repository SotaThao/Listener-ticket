// BA: makes a ticket clear enough to work on, or says what is missing. It reads the ticket and never the channel (MM-93, MM-95).
import { Refused } from '../step-journal/note.mjs'
import { answerOf, sender, session, wordList, words } from './context.mjs'

export async function clarify(ctx, claim) {
  const { ticket } = claim
  const { dir } = await session(ctx, claim, { bot: 'ba', guides: ['BA.md'], results: ['LAM-RO.json'], order: 'Hãy làm rõ ticket theo vai BA và ghi `LAM-RO.json`.' })
  const said = answerOf(dir, 'LAM-RO.json'), summary = words(said.summary), questions = wordList(said.questions, 3)
  const say = sender(ctx, claim, 'ba', said.luu_y)
  if (['bug', 'work'].includes(said.status)) {
    const tieu_chi = Array.isArray(said.criteria) && said.criteria.map(line => words(line))
    const request = { tieu_chi, uu_tien: said.priority, do_kho: said.difficulty, tom_tat: summary }
    return said.status === 'bug'
      ? say('ro-loi', { ...request, hien_tuong: words(said.observed), mong_doi: words(said.expected) })
      : say('ro-viec', { ...request, pham_vi: words(said.scope) })
  }
  if (!['ask', 'owner'].includes(said.status)) throw new Refused('result', 'LAM-RO.json có status không hợp lệ.')
  const cau_hoi = questions.join('\n')
  return said.status === 'ask' && ticket.nguon !== 'owner' ? say('hoi-khach', { cau_hoi }) : say('hoi-owner', { cau_hoi: cau_hoi && [summary, cau_hoi].filter(Boolean).join('\n') })
}
