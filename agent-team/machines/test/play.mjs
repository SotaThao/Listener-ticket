// One temporary machine. Only the fake command can see the scripted state.
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { orcaHands } from '../orca.mjs'

export const fake = fileURLToPath(new URL('fake-orca.mjs', import.meta.url))
export function play(t, fields = {}) {
  const root = mkdtempSync(join(tmpdir(), 'máy thử-')), home = join(root, 'may'), file = join(root, 'fake.json'), book = join(home, 'orca.json')
  mkdirSync(home)
  const said = [], fresh = () => orcaHands({ home, every: 5, log: message => said.push(message) })
  const read = path => JSON.parse(readFileSync(path, 'utf8')), write = (path, data) => writeFileSync(path, JSON.stringify(data))
  write(file, { accounts: { system: 80, a: 5, b: 30 }, selected: 'system', home, record: true, ...fields })
  const settings = { AGENT_TEAM_ORCA: fake, FAKE_ORCA: file }
  for (const [key, value] of Object.entries(settings)) {
    const old = process.env[key]
    process.env[key] = value
    t.after(() => { if (old === undefined) delete process.env[key]; else process.env[key] = old })
  }
  t.after(() => rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }))
  return { root, home, book, said, fresh, hands: fresh(), state: () => read(file), change: data => write(file, { ...read(file), ...data }),
    saved: () => read(book), save: data => write(book, { kho: {}, ...data }) }
}
