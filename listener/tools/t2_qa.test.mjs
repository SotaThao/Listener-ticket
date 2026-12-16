// Offline DOM fixtures for the readback guard. No account, fixture image or network.
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { article } from './t2_qa.mjs'

const title = '[T2-E2E] trial-issue-png'
const marker = '[T2-E2E] trial-comment-png'
const url = 'https://github.com/example/test/issues/123'
const q = {qa:'reader', writer:'writer', repo:'example/test', repoId:7, label:'triage', issue:123, comment:567, marker}
const opened = '<div data-testid="header-state">Backlog<svg class="octicon-issue-opened"></svg></div>'
const item = '<div data-testid="comment-viewer-outer-box-demo">' +
  '<a href="/writer" data-testid="avatar-link">writer</a>' +
  '<a href="/example/test/issues/123#issuecomment-567">time</a><div data-testid="markdown-body">' + marker + '</div></div>'
const fixture = '<meta name="user-login" content="reader">' +
  '<meta name="octolytics-dimension-repository_id" content="7">' +
  '<meta name="octolytics-dimension-repository_nwo" content="example/test">' +
  '<main><h1>' + title + ' #123</h1>' + opened + '<button>Close issue</button>' +
  '<div data-testid="issue-labels"><span>triage</span></div>' +
  '<div data-testid="issue-body"><a href="/writer" data-testid="issue-body-header-author">writer</a>' +
  '<div data-testid="markdown-body">' + title + '</div></div>' +
  '<div data-testid="issue-timeline-container">' + item + '</div></main>'
const browser = await chromium.launch({headless:true})
try {
  const page = await browser.newPage({serviceWorkers:'block'})
  page.setDefaultTimeout(850)
  let html
  await page.route('**/*', route => route.request().url() === url
    ? route.fulfill({contentType:'text/html', body:html}) : route.abort())
  const check = async (body, request = q) => {
    html = body
    await page.goto(url)
    return article(page, {q:request, url, title})
  }
  assert.equal((await check(fixture)).permalink, url+'#issuecomment-567')
  assert.equal((await check(fixture, {...q, comment:null, marker:title})).permalink, url)
  assert.equal((await check(fixture.replace(opened, opened+opened))).author, 'writer')
  const negative = [
    fixture.replace(opened, opened+opened.replace('Backlog','Closed')),
    fixture.replace(opened, opened+opened.replace('issue-opened','issue-closed')),
    fixture.replace(opened, opened.repeat(3)),
    fixture.replace('<button>', '<button disabled>'),
    fixture.replace('</main>', '<button>Reopen issue</button></main>'),
    fixture.replace('issuecomment-567', 'issuecomment-568'),
    fixture.replace('href="/writer" data-testid="avatar-link"', 'href="/someone" data-testid="avatar-link"'),
    fixture.replace(item, item+item),
    fixture.replace(marker, marker + ' ' + marker),
    fixture.replace('content="reader"', 'content="writer"'),
    fixture.replace('content="7"', 'content="8"'),
    fixture.replace('content="example/test"', 'content="example/another"'),
    fixture.replace('#123', '#124'),
    fixture.replace(item, item+'<button>Load more</button>'),
    fixture.replace('</main>', '<div data-testid="markdown-body">'+marker+'</div></main>'),
  ]
  for (const body of negative) await assert.rejects(check(body))
  console.log(JSON.stringify({mode:'offline', accepted:3, denied:negative.length}))
} finally {
  await browser.close()
}
