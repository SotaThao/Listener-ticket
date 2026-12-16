// Offline only. The launcher provides an unshared network namespace.
import {networkInterfaces} from 'node:os'
import {appendFileSync, existsSync, readFileSync, renameSync, writeFileSync} from 'node:fs'
import {randomUUID} from 'node:crypto'
import assert from 'node:assert/strict'
import {chromium} from 'playwright'
import {serve} from './editor.mjs'

assert(Object.keys(networkInterfaces()).every(name => name === 'lo'))
const kind = process.argv[2], fault = process.argv[3]
assert(['issue','append','feedback','n9','evidence','refresh','upload'].includes(kind))
const creating = kind === 'issue', issue = creating ? 43 : Number(process.argv[4] || 42)
assert(Number.isSafeInteger(issue) && issue > 0)
const actor = 'fixture-writer', repo = 'PersonalProjectJob/telegram-agent'
const origin = 'https://github.com', home = origin+'/'+repo, root = home+'/issues/'
const target = root+issue
const esc = s => s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const files = new Map()
let posted, selected

// One private synthetic server directory per scenario, one process at a time.
// Only completed upload/submit effects survive. Never restore a writer draft.
const persistent = process.argv[5] === 'persistent'
const statePath = '/fixture-state/server.json'
if (persistent && existsSync(statePath)) {
  const saved = JSON.parse(readFileSync(statePath,'utf8'))
  assert.equal(saved.kind,kind)
  assert.equal(saved.issue,issue)
  selected = saved.selected
  posted = saved.posted
  for (const [url,file] of saved.files)
    files.set(url,{...file,body:Buffer.from(file.body,'base64')})
}
// Intentionally leave the HTTP response pending until the external drill ends this unit.
async function waitForCut(event) {
  if (!persistent || fault !== 'pending-'+event) return
  const flag = '/fixture-state/pending'
  writeFileSync(flag+'.tmp',event,{mode:0o600,flag:'wx'})
  renameSync(flag+'.tmp',flag)
  await new Promise(() => {})
}
function persist() {
  if (!persistent) return
  const tmp = statePath+'.'+randomUUID()+'.tmp'
  const data = {
    kind,issue,selected:selected ?? ['triage'],posted:posted ?? null,
    files:Array.from(files,([url,file]) => [url,{...file,body:file.body.toString('base64')}]),
  }
  writeFileSync(tmp,JSON.stringify(data),{flag:'wx',mode:0o600})
  renameSync(tmp,statePath)
}
async function capture(page,name) {
  try {
    await page.screenshot({path:'/shots/'+name+'.png',fullPage:true,timeout:4000})
  } catch {
    console.error('Fixture screenshot unavailable: '+name)
  }
}
const browser = await chromium.launch({headless:true})

function application() {
  const form = document.querySelector('form')
  const edit = document.querySelector('#edit')
  if (edit) edit.onclick = () => { form.hidden=false; edit.hidden=true }
  const body = form.querySelector('textarea')
  const submit = form.querySelector('button[type=submit]')
  const upload = async event => {
    submit.disabled = true
    const file = event.target.files[0]
    const ext = file.name.split('.').pop()
    const response = await fetch('/__fixture/upload/'+ext,{method:'POST',body:await file.arrayBuffer()})
    const {url,image} = await response.json()
    event.target.value = ''
    const md = '['+file.name+']('+url+')'
    body.value += image ? (ext === 'png' ? '<img alt="test" src="'+url+'" />' : '!'+md) : md
    submit.disabled = false
  }
  const input = form.querySelector('input[type=file]')
  if (input) input.onchange = upload
  else form.querySelector('button[type=button]').onclick = () => {
    const picker = document.createElement('input')
    picker.type = 'file'
    picker.onchange = upload
    picker.click()
  }
  form.onsubmit = async event => {
    event.preventDefault()
    submit.disabled = true
    const response = await fetch('/__fixture/submit',{
      method:'POST',body:JSON.stringify(Object.fromEntries(new FormData(form))),
    })
    const {url} = await response.json()
    if (location.href === url) location.reload()
    else location.assign(url)
  }
}
function card(text,comment) {
  let html = '<p>'+esc(text)+'</p>'
  for (const [url,{image}] of files) {
    if (!text.includes(url)) continue
    const inline = image && /(?:!\[[^\]\n]*\]\(|<img\s+[^>]*\bsrc=["'])$/i.test(text.slice(0,text.indexOf(url)))
    html += '<a href="'+url+'">'+(inline ? '<img src="'+url+'">' : 'attachment')+'</a>'
  }
  return '<article data-testid="'+(comment ? 'comment-viewer-outer-box-'+comment : 'issue-body')+'">'+
    '<a data-testid="'+(comment ? 'avatar-link' : 'issue-body-header-author')+'" href="/'+actor+'">'+actor+'</a>'+
    (comment ? '<a href="#issuecomment-'+comment+'">now</a>' : '')+
    '<textarea class="js-comment-field" readonly hidden>'+String.fromCharCode(10)+esc(text)+'</textarea>'+
    '<div data-testid="markdown-body">'+html+'</div></article>'
}
function render(url,qa) {
  let content = ''
  if (url !== home) {
    const labels = selected ?? ['triage']
    for (const name of labels)
      content += '<a href="/'+repo+'/labels/'+encodeURIComponent(name)+'">'+esc(name)+'</a>'
    if (url === target) {
      content += '<h1>'+(creating ? esc(posted.title) : 'Existing issue')+' #'+issue+'</h1>'+
        '<span class="State">'+(fault === 'closed' ? 'Closed' : 'Open')+'</span>'
      if (!creating && kind !== 'refresh') content += card('Existing description',null)
    }
    if (kind === 'refresh') {
      const prior='<!-- tg:-8:41 -->\nPrevious'
      if (posted) content+=card(posted.body,null)
      else {
        content=content.replace(card('Existing description',null),'')
        content+=card(prior,null).replace('</article>',
          '<button id="edit">Edit</button><form hidden><textarea name="body">'+esc(prior)+'</textarea>'+
          '<input type="file"><button type="submit">Update comment</button></form></article>')
        content+='<script>('+application.toString()+')()</script>'
      }
    } else if (posted) {
      content += card(posted.body+(qa && fault === 'qa-body' ? ' changed' : ''),creating ? null : 12345)
      if (qa && fault === 'duplicate') content += card(posted.body,12346)
    } else {
      content += '<form>'+(creating ? '<input name="title" placeholder="Title">' : '')+
        '<textarea name="body"></textarea>'+
        (creating ? '<button type="button">Paste, drop, or click to add files</button>' : '<input type="file">')+
        '<button type="submit">'+(creating ? 'Create issue' : 'Comment')+'</button></form>'+
        '<script>('+application.toString()+')()</script>'
    }
  }
  return '<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">'+
    '<meta name="user-login" content="'+(qa && fault === 'wrong-actor' ? 'other' : actor)+'">'+
    '<meta name="octolytics-dimension-repository_id" content="1411467012">'+
    '<meta name="octolytics-dimension-repository_nwo" content="'+repo+'">'+
    '<meta name="octolytics-dimension-repository_public" content="false">'+
    '<header id="repository-container-header"><a href="/'+repo+'">telegram-agent</a><span>Private</span></header>'+
    (persistent ? '<style>body{font:16px/1.5 sans-serif;margin:2rem;overflow-wrap:anywhere}a{margin-right:1rem}input,textarea,button{font:inherit;margin:.5rem 0}input[name=title],textarea{width:98%}textarea{height:24rem}p{white-space:pre-wrap}img{max-width:100%}</style>' : '')+
    '<main>'+content+'</main>'
}
async function page(qa) {
  const ctx = await browser.newContext({serviceWorkers:'block',acceptDownloads:false})
  await ctx.routeWebSocket(/.*/,ws => ws.close())
  await ctx.route('**/*',async route => {
    const r = route.request(), url = r.url(), u = new URL(url)
    if (u.origin !== origin) return route.abort()
    const submitting = url === origin+'/__fixture/submit'
    const ext = /^\/__fixture\/upload\/([a-z]+)$/.exec(u.pathname)?.[1]
    // Count actual attempts, including rejected duplicates or QA writes.
    if (persistent && r.method() === 'POST' && (submitting || ext)) {
      const log = submitting ? 'submit.log' : 'upload.log'
      appendFileSync('/fixture-state/'+log,qa ? 'qa\n' : 'writer\n',{mode:0o600})
    }
    if (!qa && !posted && r.method() === 'POST') {
      if (submitting) {
        // The submitted form remains visible until this route responds.
        if (persistent) await capture(r.frame().page(),'writer')
        posted = r.postDataJSON()
        persist()
        await waitForCut('submit')
        return route.fulfill({json:{url:target}})
      }
      if (ext) {
        const image = ['png','webp','jpg'].includes(ext)
        const asset = origin+'/user-attachments/'+(image ? 'assets/'+randomUUID() : 'files/'+(100+files.size)+'/sample.'+ext)
        const contentType = image ? 'image/'+(ext === 'jpg' ? 'jpeg' : ext) : 'application/octet-stream'
        files.set(asset,{image,contentType,body:r.postDataBuffer()})
        persist()
        await waitForCut('upload')
        return route.fulfill({json:{url:asset,image}})
      }
    }
    if (r.method() !== 'GET') return route.abort()
    if (persistent && creating && !posted && url === target)
      return route.fulfill({status:404,body:'No such synthetic issue'})
    if (files.has(url)) {
      const {body,contentType} = files.get(url)
      return route.fulfill({contentType,body:qa && fault === 'qa-bytes' && r.resourceType() === 'fetch' ? Buffer.from('changed') : body})
    }
    if (!qa && creating && !posted && url.startsWith(root+'new?labels=')) selected = u.searchParams.get('labels').split(',')
    else if (url !== home && url !== target) return route.abort()
    return route.fulfill({contentType:'text/html',body:render(url,qa)})
  })
  return ctx.newPage()
}
try {
  const writer = await page(false), reader = await page(true)
  await serve(writer,reader,{offline:true,guard(q,run) {
    if (q.op === 'open' || q.op === 'observe') assert.equal(q.kind,kind)
    return run()
  }})
  if (kind === 'upload') {
    assert(!posted)
    assert.equal(await writer.locator('[data-testid^=comment-viewer-outer-box-]').count(),0)
  }
  if (persistent && posted && reader.url() === target) await capture(reader,'qa')
} finally {
  await browser.close()
}
