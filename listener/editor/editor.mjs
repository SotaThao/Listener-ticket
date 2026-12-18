// Inject only two fresh, host-guarded pages. The supervisor owns credentials,
// sandbox egress, isolated clipboard, deadlines and authorization before I/O.
// No standalone launcher. No API writes. One editor and one press per process.
import {createHash, randomUUID} from 'node:crypto'
import {createInterface} from 'node:readline'

const origin = 'https://github.com'
export const mimes = {
  jpg:'image/jpeg', png:'image/png', webp:'image/webp',
  pdf:'application/pdf', txt:'text/plain', csv:'text/csv', md:'text/markdown',
  json:'application/json', html:'text/html', zip:'application/zip',
  docx:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  pptx:'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
const link = /https:\/\/github\.com\/user-attachments\/(?:assets\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|files\/[1-9]\d*\/[a-zA-Z0-9][a-zA-Z0-9_-]*\.[a-z0-9]+)/g
const limit = 10 * 1024 * 1024
const sha = data => createHash('sha256').update(data).digest('hex')
const positive = i => Number.isSafeInteger(i) && i > 0
const check = x => { if (!x) throw Error() }
async function one(el, visible = true) {
  check(await el.count() === 1 && (!visible || await el.isVisible()))
  return el
}
async function visit(page, url) {
  const r = await page.goto(url,{waitUntil:'domcontentloaded',timeout:30000})
  check(r?.status() === 200 && !r.request().redirectedFrom() && page.url() === url)
}
function fresh(s) { check(positive(s.deadline) && Date.now() < 1000*s.deadline) }
function validate(s) {
  fresh(s)
  check(typeof s.repo === 'string' && /^[\w-]+\/[\w.-]+$/.test(s.repo))
  check(!['.','..'].includes(s.repo.split('/')[1]) && positive(s.repo_id))
  check(typeof s.actor === 'string' && /^[a-zA-Z0-9-]+(?:\[bot\])?$/.test(s.actor))
  check(['private','public'].includes(s.visibility))
  check(['issue','append','feedback','n9','evidence','refresh','upload','gd2'].includes(s.kind))
  check(!['evidence','upload','gd2'].includes(s.kind) || s.visibility === 'private')
  if (s.kind === 'upload') check(s.op === 'open' && Array.isArray(s.restored) && !s.restored.length)
  check(Array.isArray(s.labels) && s.labels.every(x => typeof x === 'string' && x.trim() && !/[,\r\n]/.test(x)))
  check(s.kind === 'issue' ? s.issue === null && s.labels.length : positive(s.issue) && !!s.labels.length === (s.kind === 'refresh'))
}
const home = s => origin+'/'+s.repo
const root = s => home(s)+'/issues/'
const form = s => root(s)+(s.issue ?? 'new?labels='+encodeURIComponent(s.labels.join(',')))
async function identity(page,s,url) {
  const meta = async name => (await one(page.locator('meta[name="'+name+'"]'),false)).getAttribute('content')
  const dim = 'octolytics-dimension-repository_'
  const verify = async () => {
    check(page.url() === url && await meta('user-login') === s.actor)
    check(await meta(dim+'id') === String(s.repo_id) && await meta(dim+'nwo') === s.repo)
    if (await page.locator('meta[name="'+dim+'public"]').count())
      check(await meta(dim+'public') === String(s.visibility === 'public'))
  }
  await verify()
  const header = page.locator('#repo-title-component:visible, #repository-container-header:visible').first()
  const anchor = 'a[href="/'+s.repo+'"]:visible'
  const name = s.repo.split('/')[1]
  if (await header.count()) {
    check((await (await one(header.locator(anchor))).innerText()).trim() === name)
    await one(header.getByText(s.visibility === 'private' ? 'Private' : 'Public',{exact:true}))
  } else {
    check(url.startsWith(root(s)) && !await page.locator('[data-testid=repo-visibility-label]:visible').count())
    const nav = await one(page.locator('header [data-testid=top-nav-center] '+anchor))
    check((await nav.innerText()).trim() === name)
    const tab = await page.context().newPage()
    try {
      await visit(tab,home(s))
      await identity(tab,s,home(s))
    } finally { await tab.close() }
    await verify()
  }
  check(page.url() === url)
  return {repo:s.repo,repo_id:s.repo_id,actor:s.actor,visibility:s.visibility}
}
async function labels(page,s) {
  if (s.issue !== null && s.kind !== 'refresh') return [] // No label operation for a comment.
  const chips = page.locator('main :is(a[href^="/'+s.repo+'/labels/"],.IssueLabel,[data-testid=issue-label]):visible')
  const names = []
  for (const chip of await chips.all()) {
    if (await chip.locator('xpath=ancestor::*[@role="menu" or @role="listbox" or @role="dialog" or @data-testid="markdown-body"]').count()) continue
    names.push((await chip.innerText()).trim())
  }
  check(names.length === s.labels.length && new Set(names).size === names.length)
  check(s.labels.every(x => names.includes(x)) && new Set(s.labels).size === names.length)
  return s.labels
}
async function target(page,number) {
  const heading = await one(page.locator('main h1:visible'))
  const text = (await heading.innerText()).trim()
  check(text.endsWith('#'+number))
  const states = page.locator('main :is([data-testid=header-state],[data-testid=issue-state],.State):visible')
  check(await states.count())
  for (const state of await states.all()) {
    const name = (await state.innerText()).trim()
    check(name === 'Open' || (name === 'Backlog' && await state.locator('svg.octicon-issue-opened').count()))
    check(!await state.locator('svg.octicon-issue-closed').count())
  }
  check(!await page.getByRole('button',{name:/^Reopen issue$/i}).count())
  return text.slice(0,-String(number).length-1).trim()
}
async function original(page,s) {
  await identity(page,s,form(s))
  check(await target(page,s.issue) === s.expectedTitle)
  await labels(page,s)
  const card = await one(page.locator('main [data-testid=issue-body]'))
  const author = await one(card.locator('a[data-testid=issue-body-header-author]'))
  check((await author.innerText()).trim() === s.actor)
  check(new URL(await author.getAttribute('href'),origin).href === origin+'/'+s.actor)
  const prior = await source(page,card)
  check(sha(Buffer.from(prior)) === s.expected)
  for (const old of s.historical) {
    check(old.match(link)?.[0] === old && prior.split(old).length === 2)
  }
  return prior
}
async function inspect(page,s,draft) {
  const info = await identity(page,s,form(s))
  const main = await one(page.locator('main'))
  const creating = s.issue === null
  if (!creating) await target(page,s.issue)
  const title = creating ? await one(main.locator(
    'input:is([placeholder="Title" i],[placeholder="Add a title" i],[aria-label="Title" i]):visible,textarea[placeholder="Add a title" i]:visible'
  )) : null
  const body = await one(main.locator(['refresh','gd2'].includes(s.kind) ?
    '[data-testid=issue-body] textarea:visible' : 'textarea:visible:not([placeholder="Add a title" i])'))
  check(await body.isEditable() && (!title || await title.isEditable()))
  const name = creating ? /^(Create|Create issue|Submit new issue|Create [(] control enter [)])$/i : s.kind==='gd2' ? /^Save$/i : s.kind === 'refresh' ? /^Update comment$/i : /^Comment$/i
  const scope = s.kind==='gd2' ? await one(main.locator('[data-testid=issue-body]')) : await one(body.locator('xpath=ancestor::*[self::form or self::main][1]'))
  const submit = await one(scope.getByRole('button',{name}))
  const state = {...info,issue:s.issue,opened:true,labels:await labels(page,s),
    title:title ? await title.inputValue() : s.kind === 'refresh' ? s.expectedTitle : '', body:await body.inputValue()}
  check(page.url() === form(s) && state.title === draft.title && state.body === draft.body)
  return {state,scope,title,body,submit}
}
async function proof(page,url) {
  // Browser GET only. The supervisor must enforce the approved redirect allowlist.
  const [r] = await Promise.all([
    page.waitForResponse(res => {
      if (res.status() !== 200 || res.request().resourceType() !== 'fetch') return false
      let req = res.request()
      while (req.redirectedFrom()) req = req.redirectedFrom()
      return req.url() === url && req.method() === 'GET'
    },{timeout:15000}),
    page.evaluate(async u => {
      const response = await fetch(u,{cache:'no-store',mode:'no-cors',credentials:'same-origin'})
      await response.arrayBuffer()
    },url),
  ])
  const dest = new URL(r.url())
  check(r.url() === url || ['https://private-user-images.githubusercontent.com',
    'https://github.com','https://objects.githubusercontent.com',
    'https://github-production-user-asset-6210df.s3.amazonaws.com'].includes(dest.origin))
  check(!dest.username && !dest.password && !dest.hash)
  const bytes = await r.body()
  check(bytes.length && bytes.length <= limit)
  return [url,sha(bytes),bytes.length]
}
async function upload(page,s,draft,q) {
  check(typeof q.ext === 'string' && Object.hasOwn(mimes,q.ext) && typeof q.data === 'string' && q.data.length <= 13981016)
  const buffer = Buffer.from(q.data,'base64')
  check(buffer.length && buffer.length <= limit && buffer.toString('base64') === q.data)
  const file = {buffer,mimeType:mimes[q.ext],name:'sample.'+q.ext}
  const {scope,body} = await inspect(page,s,draft)
  const input = scope.locator('input[type=file]')
  if (await input.count()) {
    await one(input,false)
    check(await input.isEnabled() && !await input.inputValue())
    fresh(s)
    await input.setInputFiles(file,{timeout:Math.max(1,s.deadline*1000-Date.now())})
  } else {
    const button = await one(scope.getByRole('button',{name:/^Paste, drop, or click to add files$/i}))
    const [picker] = await Promise.all([page.waitForEvent('filechooser'),button.click()])
    check(picker.page() === page && await picker.element().evaluate(el => el.type === 'file' && !el.files.length && !el.disabled))
    await inspect(page,s,draft)
    fresh(s)
    await picker.setFiles(file,{timeout:Math.max(1,s.deadline*1000-Date.now())})
  }
  await page.waitForFunction(() => Array.from(document.querySelectorAll('main textarea')).some(
    el => el.getClientRects().length && el.value.includes('/user-attachments/')) ,null,{timeout:60000})
  const value = await body.inputValue()
  const md = value.trim().match(/^(!?)\[[^\]\r\n]*\]\(([^()\s]+)\)$/)
  const html = value.trim().match(/^<img\s+[^<>]*?\bsrc=["']([^"']+)["'][^<>]*\/?>$/i)
  const url = md?.[2] || html?.[1]
  check(url && url.match(link)?.[0] === url && value.split('https://').length === 2)
  const image = mimes[q.ext].startsWith('image/')
  check(image === !!(html || md?.[1]))
  check(image ? url.includes('/assets/') : url.includes('/files/') && url.endsWith('.'+q.ext))
  const [,digest,size] = await proof(page,url)
  check(digest === sha(buffer) && size === buffer.length)
  await inspect(page,s,{title:draft.title,body:value})
  await body.fill('')
  await inspect(page,s,draft)
  return {request:q.request,url,digest,size}
}

const cards = 'main :is([data-testid=issue-body],[data-testid^=comment-viewer-outer-box-])'
async function source(page,card) {
  const raw = card.locator(':scope > textarea.js-comment-field[readonly]')
  if (await raw.count()) return (await one(raw,false)).inputValue()
  // Only use Copy Markdown inside a disposable, isolated QA clipboard.
  const menu = await one(card.locator('button[aria-haspopup]:visible:not([data-testid^=tasklist-])').filter({
    has:page.locator('svg.octicon-kebab-horizontal'),
  }))
  const nonce = randomUUID()
  await page.evaluate(v => navigator.clipboard.writeText(v),nonce)
  await menu.click()
  const copy = page.locator('[role=menu]:visible').getByText('Copy Markdown',{exact:true})
  await copy.waitFor()
  check(await menu.getAttribute('aria-expanded') === 'true')
  await copy.click()
  const handle = await page.waitForFunction(async n => {
    const text = await navigator.clipboard.readText()
    return text !== n && text
  },nonce,{timeout:4000})
  try { return await handle.jsonValue() } finally { await handle.dispose() }
}
async function readback(page,s,issue,marker,request) {
  const url = root(s)+issue
  await visit(page,url)
  await page.bringToFront()
  await page.locator(cards).first().waitFor()
  const info = await identity(page,s,url)
  const heading = await target(page,issue)
  await labels(page,s)
  const main = page.locator('main')
  check(!await main.getByRole('button',{name:/load more|show .*comments|earlier comments/i}).count())
  check(!await main.locator('[aria-busy=true]:visible').count())
  const posts = await page.locator(cards).all()
  let matches = 0, hit, body
  for (const card of posts) {
    await one(card)
    const text = await source(page,card)
    if (text.includes(marker)) {
      matches += text.split(marker).length-1
      hit = card
      body = text
    }
  }
  check(matches === 1)
  const created = s.issue === null || s.kind === 'refresh'
  check((await hit.getAttribute('data-testid') === 'issue-body') === created)
  check(await page.locator('main [data-testid=issue-body]').count() === 1)
  const author = await one(hit.locator(created ? '[data-testid=issue-body-header-author]' : 'a[data-testid=avatar-link]'))
  check((await author.innerText()).trim() === s.actor)
  check(new URL(await author.getAttribute('href'),origin).href === origin+'/'+s.actor)
  let comment = null
  if (!created) {
    const anchor = await one(hit.locator('a[href*="#issuecomment-"]:not([data-testid=markdown-body] a)'))
    const href = new URL(await anchor.getAttribute('href'),url)
    comment = Number(href.hash.slice('#issuecomment-'.length))
    check(positive(comment) && href.href === url+'#issuecomment-'+comment && issue === s.issue)
  }
  const rendered = await one(hit.locator('[data-testid=markdown-body]:not(:has([data-testid=markdown-body]))'))
  const media = []
  for (const asset of body.match(link) ?? []) {
    const before = body.slice(0,body.indexOf(asset))
    if (/(?:!\[[^\]\n]*\]\(|<img\s+[^>]*\bsrc=["'])$/i.test(before)) {
      const id = asset.split('/').at(-1)
      const img = await one(rendered.locator('img[src*="'+id+'"],img[data-canonical-src="'+asset+'"]'))
      await img.scrollIntoViewIfNeeded()
      check(await img.evaluate(async (el,expected) => {
        await el.decode()
        return el.currentSrc === expected && el.complete && el.naturalWidth > 0 && el.naturalHeight > 0
      },asset))
    } else {
      await one(rendered.locator('a[href="'+asset+'"]'))
    }
    media.push(await proof(page,asset))
  }
  await identity(page,s,url)
  check(await target(page,issue) === heading && await page.locator(cards).count() === posts.length)
  return {...info,request,issue,comment,matches,title:created ? heading : '',body,media}
}

// The managed issue belongs to the GĐ1 writer. The browser login is a distinct
// collaborator. Bind both the URL and GitHub's current issue node and revision.
export function issueBinding(doc) {
  const ids = new Set(Array.from(doc.matchAll(/\bid:"(I_[a-zA-Z0-9_-]{8,64})"/g), m=>m[1]))
  const versions = Array.from(doc.matchAll(/\bbodyVersion:"([a-f0-9]{64})"/g),m=>m[1])
  check(ids.size===1 && versions.length===1)
  return {node:[...ids][0],version:versions[0]}
}

async function managedPage(page,s,edit) {
  fresh(s)
  const url=form(s)
  const response=await page.goto(url,{waitUntil:'domcontentloaded',timeout:45000})
  check(response?.status()===200 && !response.request().redirectedFrom() && page.url()===url)
  const binding=issueBinding(await response.text())
  const card=await one(page.locator('main [data-testid=issue-body]'))
  await page.locator('main textarea:visible').first().waitFor({timeout:45000})
  await page.bringToFront()
  await identity(page,s,url)
  const title=await target(page,s.issue)
  const author=await one(card.locator('a[data-testid=issue-body-header-author]'))
  const owner=s.repo.split('/')[0]
  check((await author.innerText()).trim().toLowerCase()===owner.toLowerCase() &&
        new URL(await author.getAttribute('href'),origin).href.toLowerCase()===(origin+'/'+owner).toLowerCase())
  const chips=await page.locator('main [data-testid=issue-labels] a:visible').allInnerTexts()
  const labels=chips.map(x=>x.trim()).sort()
  check(labels.length && labels.every(Boolean) && new Set(labels).size===labels.length)
  // Default is the legacy Bug pair. Other categories require explicit intent.
  const categories=labels.filter(l=>['task','feedback','feature','question','bug','needs-human'].includes(l))
  check(categories.length===1 && categories[0]===(s.text_intent??s.observation_intent??'bug'))
  let body
  if(edit){
    const menu=await one(card.locator('button[aria-haspopup]:visible:not([data-testid^=tasklist-])')
      .filter({has:page.locator('svg.octicon-kebab-horizontal')}))
    await menu.click()
    const item=page.locator('[role=menu]:visible').getByText('Edit',{exact:true})
    await item.waitFor()
    check(await menu.getAttribute('aria-expanded')==='true')
    await (await one(item)).click()
    const box=card.locator('textarea:visible')
    await box.waitFor()
    body=await (await one(box)).inputValue()
  }else body=await source(page,card)
  check(page.url()===url && body.length<=65536 && sha(Buffer.from(body))===binding.version)
  if(s.text_intent || s.observation_intent) textSection(body,s.text_intent??s.observation_intent,!!s.observation_intent)
  fresh(s)
  return {...binding,title,body,labels,state:'open',number:s.issue}
}

// A source assessment is a separate capability. It can replace one plain-text
// section for the same category, never remove a Bug pair or touch the GĐ1 body.
function textSection(body,intent,allowPair=false) {
  const start='<!-- tg-gd2:start -->', end='<!-- tg-gd2:end -->'
  const i=body.indexOf(start), j=body.indexOf(end)
  if(i<0 && j<0) return {base:body}
  check(i>1 && i<j && i===body.lastIndexOf(start) && j===body.lastIndexOf(end))
  const header=start+'\n## GĐ2 · Phân tích '+({task:'Task',feedback:'Feedback',bug:'Bug'})[intent]+'\n'
  const section=body.slice(i,j)
  check(section.startsWith(header))
  let text=section.slice(header.length)
  const urls=Array.from(text.matchAll(link),m=>m[0])
  if(allowPair && urls.length){
    check(urls.length===2 && urls.every(u=>u.includes('/assets/')))
    const tail='![Trước]('+urls[0]+')\n\n![Sau]('+urls[1]+')\n'
    check(text.endsWith(tail))
    text=text.slice(0,-tail.length)
  }
  check(text.trim() && !/[<>@#\x60\[\]\\!&=|~*{}]/.test(text) &&
        !/(?:https?:|www\.|\/\/)/i.test(text))
  return {base:body.slice(0,i-2)+body.slice(j+end.length),prefix:body.slice(0,i),
          suffix:body.slice(j+end.length),offset:i,urls}
}

function bugSection(body) {
  const start='<!-- tg-gd2:start -->', end='<!-- tg-gd2:end -->'
  const i=body.indexOf(start), j=body.indexOf(end)
  if(i<0 && j<0) return null
  check(i>1 && i<j && i===body.lastIndexOf(start) && j===body.lastIndexOf(end))
  return {prefix:body.slice(0,i),suffix:body.slice(j+end.length),text:body.slice(i+start.length,j)}
}

function managedEditor(w,qa) {
  let plan,initial,filled,done=false
  const draft={title:'',body:''},files=[],requests=new Set()
  const equal=(x,y)=>check(JSON.stringify(x)===JSON.stringify(y))
  const checkPair=()=>{
    check(Array.isArray(plan.files) && plan.files.length===2)
    if(plan.files[0][0]===plan.files[1][0]) equal(plan.files[0],plan.files[1])
  }
  const verifyPair=async()=>{
    if(plan.text_intent) {
      check(plan.files.length===0 && plan.mode!=='attach')
      return
    }
    checkPair()
    for(const asset of plan.files){
      fresh(plan)
      const [url]=asset
      check(typeof url==='string' && url.match(link)?.[0]===url && url.includes('/assets/'))
      equal(await proof(qa,url),asset)
    }
  }
  return async q=>{
    check(!done)
    if(q.op==='open'){
      check(!plan && q.kind==='gd2' && q.visibility==='private' && q.rehearsal===false &&
            positive(q.issue) && ['read','attach','save'].includes(q.mode))
      validate(q)
      if(Object.hasOwn(q,'text_intent')) {
        check(['task','feedback','bug'].includes(q.text_intent) && q.mode!=='attach' &&
              Array.isArray(q.files) && q.files.length===0)
      }
      if(Object.hasOwn(q,'observation_intent')) {
        check(['task','feedback'].includes(q.observation_intent) && !q.text_intent &&
              Array.isArray(q.files) && q.files.length===(q.mode==='attach'?0:2))
      }
      plan=q
      if(q.mode==='read'){
        done=true
        const current=await managedPage(qa,q,false)
        await verifyPair()
        return {current}
      }
      initial=await managedPage(w,q,true)
      check(initial.body.startsWith(q.marker+'\n') && initial.body.split(q.marker).length===2)
      plan.node=initial.node
      plan.version=initial.version
      const textarea=await one(w.locator('main [data-testid=issue-body] textarea:visible'))
      await textarea.fill('')
      await inspect(w,q,draft)
      return {current:initial}
    }
    check(plan)
    fresh(plan)
    if(q.op==='attach'){
      check(plan.mode==='attach' && files.length<2 && q.ext==='png' &&
            /^[a-f0-9]{32}$/.test(q.request) && !requests.has(q.request))
      requests.add(q.request)
      const item=await upload(w,plan,draft,q)
      check(!files.some(f=>f[0]===item.url))
      files.push([item.url,item.digest,item.size])
      return item
    }
    if(q.op==='finish'){
      if(q.reuse===true){
        check(plan.mode==='attach' && files.length===1)
        files.push([...files[0]])
      }
      check(plan.mode==='attach' && files.length===2)
      await inspect(w,plan,draft)
      done=true
      return {files}
    }
    check(plan.mode==='save')
    if(q.op==='fill'){
      check(!filled && q.body.length<=65536 && q.body.startsWith(plan.marker+'\n') &&
        q.body.split(plan.marker).length===2 && q.body!==initial.body)
      const {body}=await inspect(w,plan,draft)
      if(plan.text_intent || plan.observation_intent) {
        const intent=plan.text_intent??plan.observation_intent, pair=!!plan.observation_intent
        const old=textSection(initial.body,intent,pair), next=textSection(q.body,intent,pair)
        check(next.offset && (old.offset ?
          old.prefix===next.prefix && old.suffix===next.suffix :
          next.prefix.endsWith('\n\n') && old.base===next.base))
        if(pair) equal(next.urls,plan.files.map(([url])=>url))
      }else {
        checkPair()
        const old=bugSection(initial.body), next=bugSection(q.body)
        if(next) {
          check(next.text.startsWith('\n## GĐ2 · Kiểm tra trên Webapp\n'))
          check(old ? old.prefix===next.prefix && old.suffix===next.suffix :
            next.prefix.endsWith('\n\n') && initial.body===next.prefix.slice(0,-2)+next.suffix)
        }else check(!old && q.body.startsWith(initial.body+'\n'))
        const added=next?next.text:q.body.slice(initial.body.length)
        equal(Array.from(added.matchAll(link),m=>m[0]),plan.files.map(([url])=>url))
        const [before,after]=plan.files.map(([url])=>url)
        const pair='![Trước]('+before+')\n\n![Sau]('+after+')'
        if(next) {
          check(added.includes(pair))
          const other=added.slice('\n## GĐ2 · Kiểm tra trên Webapp\n'.length).replace(pair,'')
          check(!/[<>@#!\[\]]/.test(other) && !/(?:https?:|www\.|\/\/)/i.test(other))
        }else check(added==='\n![image]('+before+')\n![image]('+after+')')
      }
      await body.fill(q.body)
      draft.body=q.body
      await inspect(w,plan,draft)
      filled=true
      return {digest:sha(Buffer.from(q.body))}
    }
    check(q.op==='press' && filled)
    done=true
    equal(await managedPage(qa,plan,false),initial)
    await w.bringToFront()
    const {submit}=await inspect(w,plan,draft)
    check(await submit.isEnabled())
    fresh(plan)
    await submit.click({timeout:8000})
    await w.locator('main [data-testid=issue-body] textarea:visible').waitFor({state:'hidden',timeout:45000})
    const after=await managedPage(qa,plan,false)
    equal(after,{...initial,body:draft.body,version:sha(Buffer.from(draft.body))})
    await verifyPair()
    return {current:after}
  }
}

export async function serve(writerPage,qaPage,{offline=false,guard=(_q,run)=>run(),stdin=process.stdin,stdout=process.stdout}={}) {
  const w = writerPage, qa = qaPage
  check(w.context() !== qa.context())
  for (const page of [w,qa]) page.setDefaultTimeout(10000)
  let s, marker, post, landed, filled = false, failed = false
  const draft = {title:'',body:''}, requests = new Set(), assets = new Set()
  const files = []
  let finished = false
  function reserve(id) {
    check(typeof id === 'string' && /^[a-zA-Z0-9_.:-]{1,256}$/.test(id) && !requests.has(id))
    requests.add(id)
  }
  const managed=managedEditor(w,qa)
  let inManaged=false
  async function dispatch(q) {
    if (inManaged || q.kind==='gd2') {
      check(!s && !failed)
      inManaged=true
      return managed(q)
    }
    if (s?.kind === 'upload') {
      check(!finished && !failed && ['inspect','attach','finish'].includes(q.op))
      fresh(s)
      if (q.op === 'finish') {
        await inspect(w,s,draft)
        finished = true
        return {files}
      }
      if (q.op === 'attach') check(q.ext === 'png')
    }
    if (q.op === "open" || q.op === "observe") check(!q.rehearsal || offline)
    if (q.op === "open" && q.kind === "refresh") check(offline && q.rehearsal === true)
    if (q.op === 'observe') {
      check(!s && !failed && positive(q.number) && (q.issue === null || q.number === q.issue))
      validate({...q,deadline:Math.ceil(Date.now()/1000)+60})
      failed = true
      return readback(qa,q,q.number,q.marker,q.request)
    }
    if (q.op === 'readback') {
      check(landed && post === q.request)
      return readback(qa,s,landed,marker,post)
    }
    check(!failed && !post)
    if (q.op === 'open') {
      check(!s)
      validate(q)
      s = q
      await visit(qa,home(s))
      await identity(qa,s,home(s))
      await visit(w,form(s))
      if (s.kind === 'refresh') {
        const prior = await original(w,s)
        const card = w.locator('main [data-testid=issue-body]')
        await (await one(card.getByRole('button',{name:'Edit',exact:true}))).click()
        const body = await one(card.locator('textarea:visible'))
        check(await body.inputValue() === prior)
        await body.fill('')
        draft.title = s.expectedTitle
        for (const old of s.historical) assets.add(old)
      }
      await w.locator('main textarea:visible').first().waitFor()
      await inspect(w,s,draft)
      for (const [url,digest,size] of s.restored) {
        check(typeof url === 'string' && url.match(link)?.[0] === url && !assets.has(url))
        const [,actual,bytes] = await proof(qa,url)
        check(actual === digest && bytes === size)
        assets.add(url)
      }
    } else {
      check(s)
      if (q.op === 'attach') {
        check(!filled)
        reserve(q.request)
        const result = await upload(w,s,draft,q)
        check(!assets.has(result.url))
        assets.add(result.url)
        if (s.kind === 'upload') files.push([result.url,result.digest,result.size])
        return result
      }
      if (q.op === 'fill') {
        check(!filled && typeof q.title === 'string' && typeof q.body === 'string')
        check(s.issue === null ? q.title.trim() : q.title === (s.kind === 'refresh' ? s.expectedTitle : ''))
        const comments = q.body.match(/<!-- *[A-Za-z0-9_][A-Za-z0-9_.:/= -]{0,255}-->/g) || []
        marker = s.marker ?? (comments.length === 1 ? comments[0] : null)
        check(comments.includes(marker) && q.body.split(marker).length === 2)
        const urls = q.body.match(link) || []
        check(urls.length === assets.size && new Set(urls).size === assets.size && urls.every(x => assets.has(x)))
        check(q.body.toLowerCase().split('/user-attachments/').length === urls.length+1)
        const {title,body} = await inspect(w,s,draft)
        if (title) await title.fill(q.title)
        await body.fill(q.body)
        Object.assign(draft,{title:q.title,body:q.body})
        filled = true
      } else if (q.op === 'press') {
        check(filled)
        reserve(q.request)
        post = q.request
        const count = await w.locator(cards).count()
        if (s.kind === 'refresh') {
          await visit(qa,form(s))
          await original(qa,s)
        }
        const {submit} = await inspect(w,s,draft)
        check(await submit.isEnabled())
        fresh(s)
        await submit.click({timeout:Math.max(1,s.deadline*1000-Date.now())})
        if (s.kind === 'refresh')
          await w.locator('main [data-testid=issue-body] form').waitFor({state:'hidden',timeout:45000})
        else await w.locator(cards).nth(count).waitFor({timeout:45000})
        const u = new URL(w.url())
        const number = Number(u.pathname.split('/').at(-1))
        check(positive(number) && (s.issue === null || number === s.issue))
        check(u.origin+u.pathname === root(s)+number && !u.search && !u.username && !u.password)
        landed = number
        return {}
      } else check(q.op === 'inspect')
    }
    return (await inspect(w,s,draft)).state
  }
  const input = createInterface({input:stdin,crlfDelay:Infinity})
  for await (const line of input) {
    let result, done = false
    try {
      const q = JSON.parse(line)
      done = q.op === 'close'
      result = {ok:true,...(done ? {} : await guard(q,()=>dispatch(q)))}
    } catch {
      failed = true
      result = {ok:false}
    }
    stdout.write(JSON.stringify(result)+'\n')
    if (done) break
  }
  stdin.pause()
}
