#!/usr/bin/env node
// Read only: node status.mjs <data file>            the queues and the tickets
//            node status.mjs <data file> <id>       everything that happened to one ticket
import { existsSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { ROLES } from './flow.mjs'
import { openTeam } from './team.mjs'

const [file, id] = process.argv.slice(2)
if (!file || !existsSync(file)) {
  console.error('Cách dùng: node status.mjs <tệp dữ liệu> [mã ticket]')
  process.exit(1)
}
let team
try {
  // SQLite may create sidecars even in read-only mode. A closed queue needs none, a live one needs its WAL.
  const wal = existsSync(file + '-wal')
  if (wal && !existsSync(file + '-shm')) throw new Error('Hàng chờ thiếu tệp -shm. Hãy đóng các bot rồi xem lại cùng tệp dữ liệu gốc.')
  team = openTeam(wal ? file : pathToFileURL(file).href + '?immutable=1', { readOnly: true })
  if (id) {
    const ticket = team.get(Number(id))
    console.log(`#${ticket.so} ${ticket.tieu_de} — ${ticket.ten_trang_thai}`)
    for (const e of team.history(ticket.id)) console.log(`${e.luc}  ${ROLES[e.vai]}: ${e.su_kien}  ${e.tu === e.den ? '' : `${e.tu || 'mới'} → ${e.den}`}`)
  } else {
    for (const [bot, q] of Object.entries(team.queues())) console.log(`${ROLES[bot]}: ${q.cho} chờ, ${q.dang_lam} đang làm, ${q.tin_cho_gui} tin chờ gửi${q.tam_dung ? ' (tạm dừng)' : ''}`)
    for (const t of team.list()) console.log(`${t.id}  ${t.du_an}#${t.so}  ${t.ten_trang_thai}  ${t.nguoi_giu || '-'}  ${t.tieu_de}`)
  }
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
} finally {
  team?.close()
}
