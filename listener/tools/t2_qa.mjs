// T2.G read-only probe. Run only inside t2_qa.sh with an isolated headless clipboard.
import { chromium } from 'playwright'
import { readFileSync, existsSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { hostname } from 'node:os'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'

const github = 'https://github.com'
const privateHost = 'private-user-images.githubusercontent.com'
const hosts = new Set(['github.com', 'github.githubassets.com', 'avatars.githubusercontent.com', privateHost])
const digest = value => createHash('sha256').update(value).digest('hex')
const text = async el => (await el.innerText()).replace(/\s+/g, ' ').trim()
const positive = n => Number.isSafeInteger(n) && n > 0

async function one(locator) {
  await locator.first().waitFor({state: 'visible'})
  assert.equal(await locator.count(), 1)
  return locator
}

function inputs() {
  assert.equal(hostname(), 'gw-01')
  assert(!existsSync('/gate/approval.json') && !existsSync('/receipts/t2.sqlite'))
  const mounted = readFileSync('/proc/self/mountinfo', 'utf8').split('\n').map(row => row.split(' '))
  assert(mounted.some(row => row[4] === '/auth/session.json' && row[5].split(',').includes('ro')))
  const q = JSON.parse(readFileSync(0, 'utf8'))
  const target = JSON.parse(readFileSync('/gate/target.json', 'utf8'))
  assert.deepEqual(target, {
    repo: 'PersonalProjectJob/telegram-agent', repoId: 1411467012, writer: 'SotaThao',
    qa: 'SotaThao', qaMode: 'same-account', qaAuth: 'shared-readonly', label: 'triage',
  })
  const {job, nonce, issue, comment, marker, ...binding} = q
  assert.deepEqual(binding, target)
  assert(/^[a-f0-9]{48}$/.test(nonce))
  assert(positive(issue) && (comment === null || positive(comment)))
  const parts = /^([a-zA-Z0-9_-]{1,80}):(issue|comment):png$/.exec(job)
  assert(parts && parts[2] === (comment === null ? 'issue' : 'comment'))
  assert.equal(marker, '[T2-E2E] ' + job.replaceAll(':', '-'))
  const title = '[T2-E2E] ' + parts[1] + '-issue-png'
  const repo = github + '/' + target.repo
  const url = repo + '/issues/' + issue
  const search = repo + '/issues?q=' + encodeURIComponent('is:issue "' + parts[1] + '-issue-png" in:title')
  return {q, repo, url, title, search}
}

async function identity(page, q) {
  const meta = name => page.locator('meta[name="' + name + '"]').getAttribute('content')
  assert.equal(await meta('user-login'), q.qa)
  assert.equal(await meta('octolytics-dimension-repository_id'), String(q.repoId))
  assert.equal(await meta('octolytics-dimension-repository_nwo'), q.repo)
  if (await page.locator('meta[name=octolytics-dimension-repository_public]').count()) {
    assert.equal(await meta('octolytics-dimension-repository_public'), 'false')
  }
}

async function visit(page, url, q) {
  const res = await page.goto(url, {waitUntil: 'load', timeout: 30000})
  assert(res && res.status() === 200 && !res.request().redirectedFrom())
  assert.equal(page.url(), url)
  await identity(page, q)
}

async function findIssue(page, {q, repo, url, title, search}) {
  await visit(page, repo, q)
  const header = page.locator('#repo-title-component:visible, #repository-container-header:visible').first()
  await one(header.getByText('Private', {exact:true}))
  await one(header.locator('a[href="/' + q.repo + '"]:visible').filter({hasText:/^telegram-agent$/i}))
  await visit(page, search, q)
  const links = page.locator('main a[data-testid=issue-listitem-title-link]:visible')
  const hit = await one(links.filter({hasText:title}))
  assert.equal(await text(hit), title)
  assert.equal(new URL(await hit.getAttribute('href'), github).href, url)
  assert.equal(await links.count(), 1)
  assert.equal(await page.locator('main').getByRole('link', {name:/^Next/i}).count(), 0)
  assert.equal(await page.locator('main').getByRole('button', {name:/^Next/i}).count(), 0)
  assert.equal(page.url(), search)
}

export async function article(page, {q, url, title}) {
  assert.equal(page.url(), url)
  await identity(page, q)
  const main = page.locator('main')
  assert.equal(await text(await one(main.locator('h1:visible'))), title + ' #' + q.issue)
  // Scrolling to a comment can reveal a second, sticky issue header.
  const states = main.locator('[data-testid=header-state]:visible')
  await states.first().waitFor({state:'visible'})
  const shown = await states.all()
  assert(shown.length === 1 || shown.length === 2)
  const expected = await text(shown[0])
  assert(['Backlog', 'Open'].includes(expected))
  for (const state of shown) {
    assert.equal(await text(state), expected)
    await one(state.locator('svg.octicon-issue-opened:visible'))
    assert.equal(await state.locator('svg.octicon-issue-closed').count(), 0)
  }
  const close = await one(main.getByRole('button',{name:/^Close (?:issue|with comment)$/i}))
  assert(await close.isEnabled())
  assert.equal(await main.getByRole('button', {name:/^Reopen issue$/i}).count(), 0)
  await one(main.locator('[data-testid=issue-labels]').getByText(q.label, {exact:true}))
  const body = '[data-testid=markdown-body]:not(:has([data-testid=markdown-body]))'
  const hit = await one(main.locator(body).filter({hasText:q.marker}))
  assert.equal((await hit.innerText()).split(q.marker).length, 2)
  const comment = q.comment !== null
  const wrapper = comment
    ? '[data-testid=issue-timeline-container] [data-testid^=comment-viewer-outer-box-]'
    : '[data-testid=issue-body]'
  const block = await one(main.locator(wrapper).filter({has:page.locator(body).filter({hasText:q.marker})}))
  assert.equal(await block.locator(body).count(), 1)
  const author = await one(block.locator(comment ? 'a[data-testid=avatar-link]:visible'
                                                : '[data-testid=issue-body-header-author]:visible'))
  assert.equal(await text(author), q.writer)
  assert.equal(new URL(await author.getAttribute('href'), github).href, github + '/' + q.writer)
  let permalink = page.url()
  const links = block.locator('a[href*="#issuecomment-"]')
  if (comment) {
    assert.equal(await main.locator(wrapper).count(), 1)
    assert.equal(await main.getByRole('button', {name:/load more|show .*comments|earlier comments/i}).count(), 0)
    permalink = new URL(await (await one(links)).getAttribute('href'), github).href
    assert.equal(permalink, url + '#issuecomment-' + q.comment)
  } else {
    assert.equal(await links.count(), 0)
  }
  return {block, hit, author:await text(author), permalink}
}

async function markdown(page, block) {
  const button = await one(block.locator('button[aria-haspopup]:visible').filter({
    has:page.locator('svg.octicon-kebab-horizontal'),
  }))
  assert.equal(await page.locator('[role=menu]:visible').count(), 0)
  await button.click()
  const menu = await one(page.locator('[role=menu]:visible'))
  assert.equal(await button.getAttribute('aria-expanded'), 'true')
  const copy = await one(menu.getByText('Copy Markdown', {exact:true}))
  await copy.click()
  await page.waitForFunction(() => navigator.clipboard.readText().then(s => s.length > 0), null, {timeout:4000})
  return page.evaluate(() => navigator.clipboard.readText())
}

async function imageEvidence(hit, raw, responses) {
  const id = raw.match(/src="https:\/\/github\.com\/user-attachments\/assets\/([0-9a-f-]{36})"/)?.[1]
  assert(id)
  const image = await one(hit.locator('img'))
  await image.scrollIntoViewIfNeeded()
  const [src, width, height] = await image.evaluate(async el => {
    let timer
    try {
      await Promise.race([el.decode(), new Promise((_, fail) => {timer = setTimeout(fail, 12000)})])
      if (!el.complete || !el.naturalWidth) throw Error()
      return [el.currentSrc, el.naturalWidth, el.naturalHeight]
    } finally { clearTimeout(timer) }
  })
  const u = new URL(src)
  assert.equal(u.origin, 'https://' + privateHost)
  assert(!u.username && !u.password && !u.hash)
  assert(new RegExp('^/[0-9]+/[0-9]+-' + id + '\\.png$').test(u.pathname))
  assert.equal(await image.locator('xpath=ancestor::a[1]').getAttribute('href'), src)
  const response = responses.get(src)
  assert(response && response.status() === 200 && response.headers()['content-type'] === 'image/png')
  const bytes = await response.body()
  assert(bytes.length > 0 && bytes.length <= 10485760)
  return {width, height, bytes:bytes.length, sha256:digest(bytes)}
}

async function inspect(browser, spec) {
  const {q, url, repo, search} = spec
  const ctx = await browser.newContext({
    storageState:'/auth/session.json', serviceWorkers:'block', acceptDownloads:false, locale:'en-US',
  })
  await ctx.routeWebSocket(/.*/, ws => ws.close())
  await ctx.route('**/*', route => {
    const req = route.request()
    const u = new URL(req.url())
    if (['GET', 'HEAD'].includes(req.method()) && u.protocol === 'https:' && !u.port &&
        !u.username && !u.password && hosts.has(u.hostname) &&
        (!req.isNavigationRequest() || [repo, search, url].includes(u.href))) {
      return route.continue()
    }
    return route.abort('blockedbyclient')
  })
  await ctx.grantPermissions(['clipboard-read','clipboard-write'], {origin:github})
  const page = await ctx.newPage()
  page.setDefaultTimeout(10000)
  stage = 'TARGET'
  await findIssue(page, spec)
  stage = 'ISSUE'
  const responses = new Map()
  page.on('response', res => {
    if (res.request().resourceType() === 'image' && new URL(res.url()).hostname === privateHost) {
      responses.set(res.url(), res)
    }
  })
  await visit(page, url, q)
  await page.bringToFront()
  const {block, hit, author, permalink} = await article(page, spec)
  stage = 'MARKDOWN'
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), '')
  const raw = await markdown(page, block)
  assert(raw.startsWith(q.marker + '\n\n') && raw.length < 16384)
  const media = await imageEvidence(hit, raw, responses).catch(() => null)
  stage = 'RECHECK'
  const again = await article(page, spec)
  assert(again.author === author && again.permalink === permalink)
  return {...q, author, permalink, private:true, open:true, matches:1, bodyHash:digest(raw), media}
}

let stage = 'SANDBOX'
async function main() {
  let browser
  try {
    const spec = inputs()
    browser = await chromium.launch({headless:true, proxy:{server:'http://127.0.0.1:17893'}})
    const proof = await inspect(browser, spec)
    await browser.close()
    console.log(JSON.stringify(proof))
  } catch {
    if (browser) await browser.close().catch(() => {})
    console.error('READ_ONLY_HOLD_' + stage)
    process.exitCode = 1
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) await main()
