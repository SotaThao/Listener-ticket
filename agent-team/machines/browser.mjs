#!/usr/bin/env node
// The browser of a worker machine, for an Agent that Orca started: there it has no Playwright MCP.
//   node browser.mjs <address> <picture.png> [width] [height]     one picture
//   import { chromium } from '<this file>'                        a script of its own, for clicking and typing
import { realpathSync } from 'node:fs'
import { createRequire } from 'node:module'
import { basename, dirname, join, resolve } from 'node:path'
import { homedir } from 'node:os'
import { fileURLToPath } from 'node:url'

// Installed as <home>/app/agent-team/machines/browser.mjs, a newer one as <home>/ban/<version>/…, next to <home>/tools and <home>/browsers.
const app = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const home = process.env.AGENT_TEAM_MAY_HOME || (basename(app) === 'app' ? dirname(app) : basename(dirname(app)) === 'ban' ? dirname(dirname(app)) : join(homedir(), '.agent-team'))
process.env.PLAYWRIGHT_BROWSERS_PATH ||= join(home, 'browsers')
export const { chromium } = createRequire(join(home, 'tools', 'package.json'))('playwright')

// Node gives the real path here, but the one that was typed there (macOS: /tmp is a link).
if (process.argv[1] && realpathSync(fileURLToPath(import.meta.url)) === realpathSync(process.argv[1])) {
  const [url, picture, width = '1440', height = '1080'] = process.argv.slice(2)
  if (!url || !/\.png$/i.test(picture || '')) { console.error('Cách dùng: node browser.mjs <địa chỉ> <ảnh.png> [rộng] [cao]'); process.exit(1) }
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: Number(width), height: Number(height) } })
    page.on('console', message => { if (message.type() === 'error') console.log('console: ' + message.text().slice(0, 300)) })
    await page.goto(url, { waitUntil: 'load' })
    await page.waitForTimeout(500)
    await page.screenshot({ path: picture })
    console.log(`${await page.title()} · ${page.url()} · ${picture}`)
  } finally { await browser.close() }
}
