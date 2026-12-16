// Run on the OWNER's machine (headed browser): node export_state.mjs --target github|nexora --out FILE
// Log in by hand, press Enter in this terminal, and the site's session is saved as a Playwright storageState.
// Only cookies/origins of that one site are kept; an existing output file is never overwritten.
// github: listener/editor/live.mjs state() keeps cookies of github.com / .github.com and needs exactly one
//   `user_session` among them (qa.json and writer.json: two fresh logins of the SAME company account).
// nexora: listener/editor/capture.mjs loads the whole file as storageState for https://nexoratouch.com.
import { chromium } from 'playwright'
import { existsSync, writeFileSync } from 'node:fs'
import { createInterface } from 'node:readline/promises'
import { parseArgs } from 'node:util'
import { pathToFileURL } from 'node:url'

const SITES = {
  github: { start: 'https://github.com/login', host: h => h === 'github.com' || h === '.github.com',
            origin: () => false },
  nexora: { start: 'https://nexoratouch.com/', host: h => /^\.?([a-z0-9-]+\.)*nexoratouch\.com$/.test(h),
            origin: o => { try { const u = new URL(o); return u.protocol === 'https:' && SITES.nexora.host(u.hostname) } catch { return false } } },
}

export function filterState(target, state) {
  const site = SITES[target]
  const cookies = state.cookies.filter(c => site.host(c.domain))
  const origins = state.origins.filter(o => site.origin(o.origin))
  if (target === 'github' && cookies.filter(c => c.name === 'user_session').length !== 1)
    throw new Error('expected exactly one user_session cookie for github.com: log in to GitHub first')
  if (target === 'nexora' && cookies.length === 0 && origins.length === 0)
    throw new Error('no nexoratouch.com session found: log in first')
  return { cookies, origins }
}

async function main() {
  const { values } = parseArgs({ options: { target: { type: 'string' }, out: { type: 'string' } } })
  if (!SITES[values.target] || !values.out) throw new Error('usage: node export_state.mjs --target github|nexora --out FILE')
  if (existsSync(values.out)) throw new Error('refusing to overwrite ' + values.out)
  const browser = await chromium.launch({ headless: false })
  try {
    const context = await browser.newContext()
    const page = await context.newPage()
    await page.goto(SITES[values.target].start)
    const rl = createInterface({ input: process.stdin, output: process.stdout })
    await rl.question('Log in in the browser window, then press Enter here... ')
    rl.close()
    let login
    if (values.target === 'github') {
      await page.goto('https://github.com/')
      if (new URL(page.url()).origin !== 'https://github.com') throw new Error('check GitHub sign-in')
      login = await page.locator('meta[name="user-login"]').getAttribute('content', { timeout: 5000 })
      if (!login) throw new Error('missing authenticated GitHub login')
      console.log('Set [gd2].actor to', login)
    }
    const state = filterState(values.target, await context.storageState())
    if (login) state.login = login
    writeFileSync(values.out, JSON.stringify(state), { flag: 'wx', mode: 0o600 })
    console.log(`saved ${state.cookies.length} cookies, ${state.origins.length} origins to ${values.out} (mode 0600)`)
  } finally {
    await browser.close()
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(error => { console.error('FAIL: ' + error.message); process.exit(1) })
}
