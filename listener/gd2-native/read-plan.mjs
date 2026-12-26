import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { Refused } from './microbig-workspace.mjs'

const strings = (value, max) => Array.isArray(value) && value.length <= max
  && value.every(v => typeof v === 'string' && v.trim() && v.length <= 1200)

/** The Owner approves this file, so its shape is checked here. The Listener checks its paths again. */
export function readPlan(ticketDir, profile) {
  const refuse = why => { throw new Refused('plan', why) }
  const text = value => typeof value === 'string' && value.trim() && value.length <= 1200
  let plan
  try { plan = JSON.parse(profile ? profile.raw : readFileSync(join(ticketDir, 'PLAN.json'), 'utf8')) } catch { refuse('PLAN.json thiếu hoặc không đọc được') }
  const ready = plan?.status === 'ready'
  if (!ready && plan?.status !== 'unclear') refuse('status phải là ready hoặc unclear')
  if (!text(plan.summary)) refuse('summary trống hoặc dài quá 1200 ký tự')
  if (!Array.isArray(plan.findings) || plan.findings.length > 6) refuse('findings phải là danh sách, tối đa 6 tệp')
  plan.findings.forEach((f, i) => {
    // Next.js names a folder [[...slug]]: only a whole ".." step leaves the source.
    if (typeof f?.path !== 'string' || !/^[A-Za-z0-9_][A-Za-z0-9_./()[\]-]{0,249}$/.test(f.path) || f.path.split('/').includes('..')) refuse(`đường dẫn tệp thứ ${i + 1} không hợp lệ`)
    if (!text(f.observation)) refuse(`observation của tệp thứ ${i + 1} trống hoặc dài quá 1200 ký tự`)
  })
  for (const key of ['proposed', 'checks', 'questions']) if (!strings(plan[key], 12)) refuse(`${key} phải là danh sách tối đa 12 câu, mỗi câu tối đa 1200 ký tự`)
  // Ready without a file to edit is an answer too: nothing in the code has to change now.
  if (ready && plan.findings.length && !(plan.proposed.length && plan.checks.length)) refuse('ready có tệp cần sửa thì phải có proposed và checks')
  if (!ready && !plan.questions.length) refuse('unclear cần ít nhất một câu hỏi')
  if (profile) profile.validate(plan)
  return plan
}
