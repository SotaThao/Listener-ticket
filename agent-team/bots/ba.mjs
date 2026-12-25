// BA: makes a ticket clear enough to work on, or says what is missing. It reads the ticket and never the channel (MM-93, MM-95).
import { Refused } from '../step-journal/note.mjs'
import { answerOf, session, wordList, words } from './context.mjs'

export async function clarify(ctx, claim) {
  const { ticket } = claim
  const dir = await session(ctx, claim, { bot: 'ba', guides: ['BA.md'], results: ['LAM-RO.json'], order: 'Hãy làm rõ ticket theo vai BA và ghi `LAM-RO.json`.' })
  const said = answerOf(dir, 'LAM-RO.json'), summary = words(said.summary), questions = wordList(said.questions, 3)
  const say = (event, data) => ctx.team.event('ba', ticket.id, event, data, claim.key)
  if (['bug', 'work'].includes(said.status)) {
    return say(said.status === 'bug' ? 'ro-loi' : 'ro-viec', { tieu_chi: wordList(said.criteria, 6), uu_tien: said.priority, do_kho: said.difficulty, tom_tat: summary })
  }
  if (!['ask', 'owner'].includes(said.status) || !questions.length) throw new Refused('result', 'LAM-RO.json có status không hợp lệ hoặc thiếu câu hỏi.')
  const cau_hoi = questions.join('\n')
  return said.status === 'ask' && ticket.nguon !== 'owner' ? say('hoi-khach', { cau_hoi }) : say('hoi-owner', { cau_hoi: [summary, cau_hoi].filter(Boolean).join('\n') })
}
