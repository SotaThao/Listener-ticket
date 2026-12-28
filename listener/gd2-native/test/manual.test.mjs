import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { originalMessages } from '../microbig-gd2.mjs'
import { composeIssueBody, parseTaskMd, publishTicketResult } from '../publish.mjs'

const marker = '<!-- admin:ab000000-0000-4000-8000-000000000001 -->'
const primary = marker + '\n\n**Yêu cầu từ Admin**\n\n> Đổi nút'
const taskMd = '# PersonalProjectJob/microbig · task · #34 · v1\n\n' + marker + '\n<!-- ' + 'a'.repeat(64) + ' -->\n'
const issue = { number: 34, state: 'open', body: primary }

test('an Admin issue requires verified input and never reads Telegram comments', async t => {
  const get = t.mock.method(globalThis, 'fetch', async () => Response.json(issue))
  const opts = { number: 34, token: 'test' }
  await assert.rejects(originalMessages(opts), /admin-source/)
  const verifyAdmin = t.mock.fn(value => assert.deepEqual(value, issue))
  assert.equal(await originalMessages({ ...opts, verifyAdmin }), '')
  assert.equal(verifyAdmin.mock.callCount(), 1)
  assert.equal(get.mock.callCount(), 2)
  get.mock.mockImplementation(async () => Response.json({ ...issue, state: 'closed' }))
  await assert.rejects(originalMessages({ ...opts, verifyAdmin }), error => error.skipped === true)
})

test('the native publisher rechecks Admin proof on GET, keeps the request, and replaces only its report', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'admin-publish-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  writeFileSync(join(dir, 'RESULT.md'), '### 1. Tóm tắt\nKết quả')
  const task = parseTaskMd(taskMd)
  const opts = { ticketDir: dir, task, ghToken: 'test' }
  const patches = []
  t.mock.method(globalThis, 'fetch', async (_, options) => {
    if (options.method === 'PATCH') patches.push(JSON.parse(options.body).body)
    return Response.json(issue)
  })
  await assert.rejects(publishTicketResult(opts), /unverified_admin_source/)
  task.verifyAdmin = () => { throw new Error('source changed') }
  await assert.rejects(publishTicketResult(opts), /source changed/)
  assert.equal(patches.length, 0)
  task.verifyAdmin = value => assert.deepEqual(value, issue)
  await publishTicketResult(opts)
  assert.equal(patches.length, 1)
  const start = '<!-- gd2-native-result:start -->'
  assert.ok(patches[0].startsWith(primary + '\n\n' + start))
  const updated = composeIssueBody({ existingBody: patches[0], admin: true, formattedMd: 'updated', revTag: 'v2' })
  assert.equal(updated.split(start).length, 2)
  assert.ok(updated.startsWith(primary + '\n\n' + start))
  assert.ok(updated.includes('updated'))
})
