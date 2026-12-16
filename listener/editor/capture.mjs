// One authenticated, read-only observation for a root-pinned Webapp view.
import { chromium } from 'playwright'
import { createHash } from 'node:crypto'
import { readFileSync, lstatSync } from 'node:fs'
import { createServer, connect } from 'node:net'
import { hostname, networkInterfaces } from 'node:os'
import { isDeepStrictEqual as same } from 'node:util'

const must=ok=>{if(!ok)throw Error()}
const sha=data=>createHash('sha256').update(data).digest('hex')
const web='https://nexoratouch.com', api='https://api.nexoratouch.com/api/v1/'
const endpoints=['userprofile/me','merchant/business','merchant/services','merchant/categories',
  'merchant/pos/tags','merchant/staff?StatusFilter=Active&PageNumber=1&PageSize=1']
const clean=u=>u.protocol==='https:' && !u.hash && !u.port && !u.username && !u.password

// The approved services demo is wider than the evidence strip and may extend
// below the viewport. Only allow a pair pinned from the offline D2 fixture.
async function measureServices(page, view, idle) {
  const {action, reference} = view
  const url = web + '/dashboard/pos/settings/services'
  must(page.url() === url && web + view.path === url && view.query === 'gel' &&
    Object.keys(action).length === 4 &&
    action.action === 'filter_local' && action.target_ref === 'service-search' &&
    action.control_ref === 'gel' && action.subject_ref === 'other' &&
    Array.isArray(reference) && reference.length === 2 && reference[0] !== reference[1] &&
    reference.every(h => typeof h === 'string' && /^[a-f0-9]{64}$/.test(h)))
  const panel = page.getByRole('tabpanel')
  const by = (role, name) => panel.getByRole(role, {name, exact:true})
  const box = by('searchbox', 'Search services...')
  const mode = by('button', 'Card view')
  const all = by('button', 'All')
  const groups = panel.getByRole('group').filter({has:page.getByRole('button', {name:'All', exact:true})})
  const categories = groups.locator('button:not(:first-child)')
  const sections = panel.locator('section[aria-labelledby^="pos-card-category-"]')
  const titles = sections.locator('h2')
  const mask = [categories, titles]
  const cards = panel.getByRole('article')
  const subject = by('article', 'Wax Demo')
  const control = by('article', 'Gel Demo')
  const ready = async () => {
    // Full-page screenshots may start lazy resource reads. Never accept a
    // frame while one is outstanding or after the actor loses approval.
    for (let i = 0; i < 20 && !idle(); i++) await page.waitForTimeout(100)
    must(page.url() === url && idle() && await panel.count() === 1 &&
      await box.isEditable() && await mode.isEnabled() && await all.getAttribute('aria-pressed') === 'true' &&
      !await page.locator('[aria-busy=true]:visible,[role=dialog]:visible,[role=alertdialog]:visible').count())
  }
  await mode.waitFor({timeout:12000})
  await page.waitForLoadState('networkidle', {timeout:6000})
  await ready()
  must(await box.inputValue() === '' && await mode.getAttribute('aria-pressed') === 'false')
  await mode.click({timeout:2500})
  async function capture(after) {
    const count = after ? 1 : 2
    await control.waitFor({timeout:6000})
    await subject.waitFor({state:after ? 'detached' : 'visible', timeout:6000})
    await page.evaluate(() => document.fonts.ready)
    await page.waitForLoadState('networkidle', {timeout:6000})
    const y = await page.evaluate(() => scrollY)
    if (y) {
      await page.mouse.move(636,566)
      await page.mouse.wheel(0,-y)
    }
    await page.waitForTimeout(500)
    async function inspect() {
      await ready()
      must(await mode.getAttribute('aria-pressed') === 'true' &&
        await box.inputValue() === (after ? 'gel' : '') && await cards.count() === count &&
        await subject.count() === count-1 && await control.isVisible() && (after || await subject.isVisible()) &&
        await groups.count() === 1 && await categories.count() === 10 &&
        await titles.count() === await sections.count() && await titles.count() >= count)
      const clip = await panel.evaluate(p => {
        const input = p.querySelector('input[type=search]')
        const r = p.getBoundingClientRect(), b = input?.getBoundingClientRect()
        if (innerWidth !== 1440 || innerHeight !== 900 || scrollX || scrollY || !b ||
            p.querySelectorAll('input').length !== 1 || Math.abs(b.x-r.x) >= 0.4 ||
            r.bottom > document.documentElement.scrollHeight + 1 ||
            p.querySelector('img,canvas,iframe,video,object,embed,textarea,[contenteditable=true]')) return null
        const allowed = new Set(['Card view','List view','All','Add Service','Gel Demo','Wax Demo',
          '$0.00','15 min','15','min','Inactive','Edit','Delete','No services in this category yet.'])
        const walk = document.createTreeWalker(p,NodeFilter.SHOW_TEXT)
        while (walk.nextNode()) {
          const n = walk.currentNode, el = n.parentElement
          if (!n.textContent.trim() || !el.getClientRects().length ||
              el.closest('[role=group] button:not(:first-child),section[aria-labelledby^="pos-card-category-"] h2')) continue
          if (!allowed.has(n.textContent.trim())) return null
        }
        const clip = {x:Math.ceil(r.x), y:Math.ceil(r.y), width:Math.floor(b.width)-2, height:Math.floor(r.height)-1}
        for (const el of p.querySelectorAll('article,input')) {
          const a = el.getBoundingClientRect()
          if (a.x < clip.x-1 || a.y < clip.y-1 || a.bottom > clip.y+clip.height+1 ||
              a.right > clip.x+clip.width+2.5) return null
        }
        for (const el of document.querySelectorAll('body *')) {
          if (p.contains(el) || el.contains(p) || !el.getClientRects().length) continue
          const a = el.getBoundingClientRect()
          if (a.width && a.height && a.left < clip.x+clip.width && a.right > clip.x &&
              a.top < clip.y+clip.height && a.bottom > clip.y &&
              el.checkVisibility({opacityProperty:true,visibilityProperty:true})) return null
        }
        return clip
      })
      must(clip && clip.width >= 320 && clip.width <= 550 && clip.height > 220 && clip.height <= 2304 &&
        clip.x >= 0 && clip.x+clip.width <= 1440 && clip.y >= 0)
      const masks = []
      for (const loc of mask) {
        for (const b of await loc.evaluateAll(ns => ns.map(n => n.getBoundingClientRect().toJSON()))) {
          if (b.x >= clip.x+clip.width || b.right <= clip.x) continue
          const x = Math.ceil(Math.max(0,b.x-clip.x))+2, y = Math.ceil(b.y-clip.y)+2
          const u = Math.floor(Math.min(clip.width,b.right-clip.x))-2, v = Math.floor(b.bottom-clip.y)-2
          must(y >= 0 && v <= clip.height && v-y > 5)
          if (u > x) masks.push([x,y,u,v])
        }
      }
      const anchor = masks.find(([x,y,u,v]) => u-x >= 80 && v-y >= 10)
      must(anchor && masks.length >= count+1 && masks.length <= 220 && idle())
      const state = {ready:true,active:(await box.inputValue()) === view.query,
        control:await control.isVisible(),subject:await subject.isVisible()}
      must(state.active === after && state.control && state.subject !== after && idle())
      return {geometry:{clip,masks,mask:anchor},state}
    }
    const initial = await inspect()
    const {geometry,state} = initial
    const shot = () => page.screenshot({type:'png',fullPage:true,clip:geometry.clip,scale:'css',
      mask,maskColor:'#1b2a41',timeout:5000})
    const data = await shot()
    must(data.length < 240000 && sha(data) === reference[Number(after)] &&
      same(initial,await inspect()) && data.equals(await shot()) && same(initial,await inspect()))
    return {data,state,meta:{...geometry,sha256:sha(data),size:data.length}}
  }
  const before = await capture(false)
  await ready()
  await box.fill(view.query,{timeout:2500})
  const after = await capture(true)
  return pair(action,before,after)
}

export async function measure(page,view,idle) {
  if (view.captureMode === 'services-d2') return measureServices(page,view,idle)
  must(view.captureMode === undefined)
  const {action,query,labels,masks}=view
  const loc=s=>page.locator(s)
  const root=loc(view.root), control=loc(view.control), item=loc(view.subject), target=loc(view.target)
  must(['select_tab','filter_local'].includes(action.action) && masks.length>=2)
  const url=web+view.path
  const checked=async after=>{
    must(page.url()===url && await root.count()===1 && await control.count()===1 &&
      await target.count()===1 && await item.count()<=1 && await root.isVisible() && await control.isVisible())
    const ready=loc(after?view.readyAfter:view.readyBefore)
    must(await ready.count()===1 && await ready.isVisible() && await loc('[aria-busy=true]:visible').count()===0)
    const tab=action.action==='select_tab'
    const value=tab?await target.getAttribute('aria-selected'):await target.inputValue()
    must(tab?value===String(after):value===(after?query:''))
    must(idle())
    return {ready:true,active:after,control:true,subject:await item.isVisible()}
  }
  async function capture(after) {
    await loc(after?view.readyAfter:view.readyBefore).first().waitFor({state:'visible',timeout:6000})
    await root.scrollIntoViewIfNeeded()
    await page.evaluate(()=>document.fonts.ready)
    await page.waitForTimeout(500)
    const state=await checked(after)
    must(after || state.subject)
    const box=await root.boundingBox()
    const clip={x:Math.ceil(box.x),y:Math.ceil(box.y),width:Math.floor(box.width)-1,height:Math.floor(box.height)-1}
    must(clip.width>=320 && clip.width<=550 && clip.height>220 && clip.height<=1080 &&
      clip.x>=0 && clip.y>=0 && clip.x+clip.width<=1440 && clip.y+clip.height<=1080)
    const hidden=masks.map(loc), rectangles=[]
    for(const l of hidden) {
      must(await l.count()===1 && await l.isVisible())
      const b=await l.boundingBox()
      const r=[Math.ceil(b.x-clip.x)+2,Math.ceil(b.y-clip.y)+2,
               Math.floor(b.x+b.width-clip.x)-2,Math.floor(b.y+b.height-clip.y)-2]
      must(r[0]>=0 && r[1]>=0 && r[2]<=clip.width && r[3]<=clip.height && r[0]<r[2] && r[1]<r[3])
      rectangles.push(r)
    }
    const mask=rectangles.find(([x,y,u,v])=>u-x>=80 && v-y>=10)
    must(mask)
    const safe=()=>root.evaluate((el,{labels,masks})=>{
      const masked=node=>masks.some(s=>node.closest(s))
      for(const node of [el,...el.querySelectorAll('*')]){
        if(masked(node) || !node.getClientRects().length)continue
        const css=getComputedStyle(node)
        if(css.backgroundImage!=='none'||node.matches('input,textarea,select,img,canvas,iframe,video,object,embed,svg,image'))return false
        for(const n of node.childNodes)if(n.nodeType===3 && n.textContent.trim() && !labels.includes(n.textContent.trim()))return false
        for(const pseudo of ['::before','::after'])if(!['none','normal','""'].includes(getComputedStyle(node,pseudo).content))return false
      }
      for(const n of document.querySelectorAll('body *')){
        if(n.contains(el)||el.contains(n))continue
        const r=n.getBoundingClientRect(), box=el.getBoundingClientRect()
        if(r.width && r.height && r.left<box.right && r.right>box.left && r.top<box.bottom && r.bottom>box.top &&
           n.checkVisibility({opacityProperty:true,visibilityProperty:true}))return false
      }
      return true
    },{labels,masks})
    must(await safe())
    const shot=()=>page.screenshot({type:'png',mask:hidden,maskColor:'#1b2a41',clip,animations:'disabled',caret:'hide'})
    const data=await shot()
    must(data.length<240000 && same(state,await checked(after)) && await safe() &&
      same(box,await root.boundingBox()) && (await shot()).equals(data) && idle())
    return {data,state,meta:{sha256:sha(data),size:data.length,clip,mask,masks:rectangles}}
  }
  const before=await capture(false)
  if(action.action==='select_tab'){
    must(await target.getAttribute('role')==='tab')
    await target.click({timeout:2500})
  } else {
    must(typeof query==='string' && query.trim() && query.length<=80)
    await target.fill(query,{timeout:2500})
  }
  const after=await capture(true)
  return pair(action,before,after)
}

function pair(action,before,after) {
  must(!before.data.equals(after.data))
  return {sample:{role:'owner',action:action.action,safe:true,before:before.state,after:after.state},
          files:{'01-before.png':before.meta,'02-after.png':after.meta},
          frames:{'01-before.png':before.data.toString('base64'),'02-after.png':after.data.toString('base64')}}
}

// D2 has a dedicated tenant and two independent pins. The most recently
// opened UI role is not proof of ownership.
export function verifyD2Binding(name, data, identities) {
  const id = (v, key) => {
    must(typeof v === 'string' && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(v) &&
      /[1-9a-f]/i.test(v) && sha(JSON.stringify(v)) === identities[key].digest)
  }
  const business = row => {
    must(row && (Object.hasOwn(row,'id') || Object.hasOwn(row,'businessId')))
    for (const key of ['id','businessId']) {
      if (Object.hasOwn(row,key)) id(row[key],'merchant/business')
    }
  }
  if (name === 'userprofile/me') {
    id(data.id,name)
    must(data.hasBusiness === true)
    business(data.business)
    if (Object.hasOwn(data,'businessId')) id(data.businessId,'merchant/business')
  } else {
    must(name === 'merchant/business' && data.isPublic === true && data.onboardingStep === 5)
    business(data)
    id(data.ownerUserProfileId,'userprofile/me')
  }
}

// These optional bootstrap requests are aborted before route.fetch. They
// must never gain a route to the network or change the six-read allowlist.
const auxiliary = new Set(['userprofile/verified-status','community/features','merchant/payment-methods',
  'merchant/restaurant/availability','Notifications/unread-count','community/chat/sessions',
  'community/connect/requests'])
export function denyD2Locally(request) {
  const u = new URL(request.url()), kind = request.resourceType()
  if (!clean(u) || request.postData() || request.isNavigationRequest() || request.redirectedFrom()) return false
  if (request.method() === 'POST') return kind === 'fetch' &&
    u.href === 'https://api.nexoratouch.com/hubs/community-chat/negotiate?negotiateVersion=1'
  if (request.method() !== 'GET') return false
  if (u.origin !== web && !u.href.startsWith(api)) return (
    (kind === 'script' && u.href === 'https://js.stripe.com/dahlia/stripe.js') ||
    (kind === 'stylesheet' && u.href ===
      'https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&display=swap'))
  if (u.origin === web && !u.search) return (
    (kind === 'image' && ['/nexi/nexi-button.png','/assets/nexora-logo.png','/assets/icon_eco.svg'].includes(u.pathname)) ||
    (kind === 'media' && ['/nexi/nexi-idle.mp4','/nexi/nexi-greeting-en.mp3'].includes(u.pathname)))
  if (kind !== 'fetch' || !u.href.startsWith(api)) return false
  const path = u.pathname.slice(new URL(api).pathname.length)
  if (auxiliary.has(path)) return true
  const m = /^merchant\/(businesses|pos|restaurant)\/[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\/(\w[\w-]*)$/i.exec(path)
  return !!m && ({businesses:'locations',pos:'spin-wheel',restaurant:'access'})[m[1]] === m[2]
}

async function run() {
  const {deadline,view}=JSON.parse(readFileSync(0,'utf8'))
  must(hostname()==='gw-01' && process.getuid()===966 && Object.keys(networkInterfaces()).every(k=>k==='lo'))
  const st=lstatSync('/nexora.json')
  must(st.isFile() && st.uid===966 && (st.mode&0o777)===0o600 && st.size<=1048576 && st.nlink===1)
  const site=new URL(web+view.path)
  must(clean(site) && site.origin===web && site.pathname.startsWith('/dashboard/') && !site.search &&
       site.href===web+view.path && lstatSync('/nexora.sock').isSocket())
  const relay=createServer(c=>{const p=connect('/nexora.sock');c.on('error',()=>p.destroy());p.on('error',()=>c.destroy());c.pipe(p).pipe(c)})
  await new Promise((ok,no)=>relay.once('error',no).listen(17894,'127.0.0.1',ok))
  let browser
  try {
    browser=await chromium.launch({headless:true,proxy:{server:'http://127.0.0.1:17894'}})
    const ctx=await browser.newContext({viewport:{width:1440,height:view.captureMode === 'services-d2' ? 900 : 1080},deviceScaleFactor:1,
      acceptDownloads:false,serviceWorkers:'block',storageState:'/nexora.json',locale:'en-US'})
    const counters=new Map(), validated=new Set(), d2=view.captureMode==='services-d2'
    const page=await ctx.newPage()
    if(d2) must(view.path==='/dashboard/pos/settings/services' && same(view.reads,endpoints) &&
      /^[a-f0-9]{64}$/.test(view.documentSha))
    let inflight=0, failed=false
    await ctx.routeWebSocket(/.*/,ws=>ws.close())
    await ctx.route('**/*',async route=>{
      const r=route.request(), u=new URL(r.url()), name=r.url().slice(api.length)
      let response
      inflight++
      try {
        must(clean(u) && Number.isSafeInteger(deadline) && Date.now()<deadline*1000 &&
             !r.redirectedFrom() && !failed)
        if(d2) {
          must(r.frame()===page.mainFrame() && !r.serviceWorker())
          if(denyD2Locally(r)) return await route.abort('blockedbyclient')
        }
        must(r.method()==='GET' && !r.postData())
        const read=r.url().startsWith(api) && endpoints.includes(name) && view.reads.includes(name)
        const asset=u.origin===web && Object.hasOwn(view.static,r.url())
        const document=u.href===site.href && r.isNavigationRequest()
        if(d2) {
          if(asset) must(/^\/assets\/[a-zA-Z0-9_.-]+\.(?:css|js|woff2?)$/.test(u.pathname) && !u.search)
          must(document || (!r.isNavigationRequest() && (asset || (read && r.resourceType()==='fetch'))))
        } else must(read || asset || document)
        const n=1+(counters.get(u.href)||0)
        counters.set(u.href,n)
        must(n<=(read?4:1))
        const options={maxRedirects:0,maxRetries:0,timeout:12000}
        if(d2 && !read) options.headers={'accept-encoding':'identity'}
        response=await route.fetch(options)
        must(response.status()===200)
        if(d2 && document) must(sha(await response.body())===view.documentSha)
        if(asset)must(sha(await response.body())===view.static[r.url()])
        if(d2 && read) {
          if(name==='userprofile/me' || name==='merchant/business')
            verifyD2Binding(name, await response.json(), view.identities)
          validated.add(name)
        } else if(read && ['userprofile/me','merchant/business'].includes(name)) {
          const pin=view.identities[name], json=await response.json()
          const v=pin.path.reduce((obj,key)=>Object.hasOwn(obj,key)?obj[key]:null,json)
          must(v!=null && ['string','number'].includes(typeof v) && sha(JSON.stringify(v))===pin.digest)
          if(name==='userprofile/me'){
            const role=pin.rolePath.reduce((obj,key)=>Object.hasOwn(obj,key)?obj[key]:null,json)
            must(typeof role==='string' && role.toLowerCase()==='owner')
          }
          validated.add(name)
        }
        await route.fulfill({response})
      } catch {
        failed=true
        await route.abort('blockedbyclient').catch(()=>{})
      } finally {inflight--;await response?.dispose().catch(()=>{})}
    })
    await page.goto(site.href,{waitUntil:'domcontentloaded',timeout:20000})
    const active=()=>validated.size===(d2?endpoints.length:2) && !failed && !inflight && Date.now()<deadline*1000 && ctx.pages().length===1
    const pair=await measure(page,view,active)
    must(active())
    process.stdout.write(JSON.stringify(pair))
  } finally {
    await browser?.close()
    relay.close()
  }
}
if(process.argv[1]==='/kit/capture.mjs')run().catch(()=>{process.exitCode=1})
