// One authenticated run under a root-pinned Webapp grant.
import { createInterface } from 'node:readline'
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

// Browser traffic is read-only. A separately authorized QA setup has exactly one
// mutation on the same Playwright session, with identity and record readback.
const apiOrigin = new URL(api).origin
const categories = '/api/v1/merchant/categories', tags = '/api/v1/merchant/transaction-categories'
const uuid = s => typeof s === 'string' && /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(s) && /[1-9a-f]/i.test(s)
const qaName = s => typeof s === 'string' && /^GD2 QA [a-zA-Z0-9][a-zA-Z0-9 -]{0,38}$/.test(s) && s.trim() === s

async function prepare(view, request) {
  const {endpoint,action} = view, {write,previous} = action
  const {op,label,value} = action.steps[0]
  must([categories,tags].includes(endpoint) && view.reads.includes(endpoint) &&
    op === 'prepare' && label === 'QA' && qaName(value) && ['create','edit'].includes(write))
  const read = async () => {
    const rows = await request(endpoint)
    must(Array.isArray(rows) && rows.every(r => uuid(r.id) && typeof r.name === 'string'))
    return rows
  }
  const rows = await read()
  const matching = (items,name) => items.filter(r => r.name.trim().toLowerCase() === name.toLowerCase())
  must(!matching(rows,value).length)
  let id
  if (write === 'create') {
    must(previous === '')
    id = await request(endpoint,'POST',{name:value})
    must(uuid(id) && !rows.some(r => r.id === id))
  } else {
    const old = matching(rows,previous)
    must(qaName(previous) && old.length === 1 && old[0].name === previous &&
      !old[0].imageUrl && !old[0].description && sha(old[0].id) === view.previous_sha &&
      (endpoint !== categories || (old[0].menuItemCount === 0 && old[0].bannerCount === 0)))
    id = old[0].id
    must(await request(endpoint + '/' + id,'PUT',{name:value}) === true)
  }
  const current = await read(), found = matching(current,value)
  must(found.length === 1 && found[0].id === id && found[0].name === value &&
    (write !== 'edit' || !matching(current,previous).length))
  return sha(id)
}

const guardPath = (path, business) => {
  const slug = business.slug || business.businessSlug
  return path.replace(/:(\w+)/g, (_,key) => {
    if (key === 'businessId') return business.id || business.businessId
    must(['businessSlug','salonSlug'].includes(key) && typeof slug === 'string' && /^[\w-]{1,80}$/.test(slug))
    return slug
  })
}

// Staff sessions are separate. A linked grant pins exactly one active salon.
const personalPages = new Map([
  ['staff-dashboard-home', ['/staff']],
  ['staff-earnings-payments', ['/staff/earnings','/staff/payments','/staff/tips','/staff/transactions']],
  ['staff-salons', ['/staff/salons']],
  ['staff-work-orders-calendar', ['/staff/calendar','/staff/work-orders']],
  ['taxiq-staff', ['/staff/taxiq',...['deductions','receipts','logs','income','payouts'].map(s=>'/staff/taxiq/'+s)]]
])

export function verifyStaff(name, data, pins, businessPin) {
  const match = (id, key) => must(uuid(id) && sha(JSON.stringify(id)) === pins[key].digest)
  if (name === 'staff/businesses' && businessPin !== undefined) {
    must(data.totalCount === 1 && Array.isArray(data.items) && data.items.length === 1)
    const [link] = data.items
    must(link.linkStatus === 1 && link.role === 0 && uuid(link.businessId) &&
      sha(JSON.stringify(link.businessId)) === businessPin)
    return link.businessId
  }
  if (name === 'staff/link-requests' && businessPin && data.totalCount === 1) {
    must(Array.isArray(data.items) && data.items.length === 1)
    const [request] = data.items
    must(request.status === 'Active' && request.businessRole === 'Staff' && uuid(request.businessId) &&
      sha(JSON.stringify(request.businessId)) === businessPin)
    return
  }
  if (name === 'staff/businesses' || name === 'staff/link-requests') {
    must(data.totalCount === 0 && Array.isArray(data.items) && !data.items.length)
    return
  }
  match(data.id, name)
  if (name === 'userprofile/me') {
    must(data.hasStaffProfile === true && data.hasBusiness === false &&
      (data.lastActiveRole == null || data.lastActiveRole === 'Staff'))
    if (data.staffProfileId != null) match(data.staffProfileId,'staff/profile')
  } else {
    must(name === 'staff/profile' && data.isLocalStaff === false)
    match(data.userProfileId,'userprofile/me')
  }
}

function scheduleRead(path, url, view) {
  const match = /^staff\/pos\/([^/]+)\/schedule\/(calendar|today|requests)$/.exec(path)
  if (!match || !uuid(match[1]) || sha(JSON.stringify(match[1])) !== view.staffBusiness) return false
  if (view.action.module !== 'staff-work-orders-calendar' || view.path !== '/staff/calendar') return false
  if (match[2] === 'today') return !url.search
  if (match[2] === 'requests') return !url.search
  return /^\?from=\d{4}-\d{2}-\d{2}&to=\d{4}-\d{2}-\d{2}$/.test(url.search)
}

function staffRead(url, view) {
  const path = url.pathname.slice('/api/v1/'.length)
  if (['userprofile/me','staff/profile'].includes(path)) return !url.search
  if (scheduleRead(path,url,view)) return true
  if (path === 'staff/pos/work-orders' || path === 'staff/pos/work-orders/calendar') {
    if (view.action.module !== 'staff-work-orders-calendar' || !view.reads.includes(url.pathname)) return false
    const q = url.searchParams
    const id = q.get('businessId')
    if (!uuid(id) || sha(JSON.stringify(id)) !== view.staffBusiness || q.getAll('businessId').length !== 1 ||
        q.getAll('date').length !== 1 || !/^\d{4}-\d{2}-\d{2}$/.test(q.get('date'))) return false
    const statuses = q.getAll('status')
    return [...q.keys()].every(k => ['businessId','date','status'].includes(k)) &&
      (!statuses.length || (path === 'staff/pos/work-orders' && statuses.length <= 12 &&
        statuses.every(value => /^[A-Za-z0-9_]{1,32}$/.test(value))))
  }
  if (path === 'staff/link-requests') {
    if (!['staff-salons','staff-dashboard-home'].includes(view.action.module) || !view.reads.includes(url.pathname)) return false
    const query = new URLSearchParams(url.search)
    query.sort()
    if (view.staffBusiness && query.toString() === 'PageNumber=1&PageSize=50&statuses=active') return true
    return ['PageNumber=1&PageSize=50&statuses=WaitingStaffAcceptance','PageNumber=1&PageSize=50'].includes(query.toString())
  }
  const keys = new Set()
  for (const [key,value] of url.searchParams) {
    const k = key.toLowerCase()
    if (keys.has(k) || !/^(page|pagenumber|pagesize|type|status|datefrom|dateto|from|to|startdate|enddate|year|month|period|timezone|date|taxyear)$/.test(k)
        || !/^[a-z0-9_:+. /-]{1,48}$/i.test(value)) return false
    keys.add(k)
  }
  if (path === 'staff/businesses') return true
  if (!view.reads.includes(url.pathname)) return false
  return /^(?:staff\/(?:dashboard\/(?:statistics|summary)|payments(?:\/stats)?|tips|payouts(?:\/stats)?|reports\/income|pos\/work-orders\/pending-acceptance-count)|taxiq\/staff\/(?:deductions|mileage|payouts\/(?:history|pending)|self-reported-incomes|tax-years|tip-ledger))$/.test(path)
}

export function allowedRead(url,view,business) {
  if (url.origin !== apiOrigin || !url.href.startsWith(api)) return false
  if (view.slot === 'staff') return staffRead(url,view)
  const path = url.pathname
  if (['/api/v1/userprofile/me','/api/v1/merchant/business'].includes(path)) return !url.search
  // Owner setup status on the dashboard uses the two exact D2 bootstrap reads.
  if (/^\/dashboard(?:\/|\?|$)/.test(view.path) &&
      (url.href === api + 'merchant/services' ||
       url.href === api + 'merchant/staff?StatusFilter=Active&PageNumber=1&PageSize=1')) return true
  if (/^\/api\/v1\/(?:customer(?:-auth)?|authentication|pos-device|integrations|userprofile|taxiq\/admin)(?:\/|$)/i.test(path)) return false
  if (/\/(?:gifs|ice-servers|deal-demand|forms-reports|tax-reminders|staff\/|touch(?:\/|$)|one-?qr|readers?|card-payment|public\/|auth\/|export|download|token|sso|impersonate|redirect|join|invite|claim)/i.test(path)) return false
  for (const [key,value] of url.searchParams) {
    if (!/^[a-zA-Z][\w.]{0,48}$/.test(key) || /(?:id|token|secret|url|key|code|session|impersonat|staff|location|business)/i.test(key) ||
        !/^[\p{L}\p{N} .,:_+-]{0,100}$/u.test(value)) return false
  }
  return view.reads.some(template => {
    if (/:((?!businessId|businessSlug|salonSlug)\w+)/.test(template)) return false
    return path === guardPath(template,business)
  })
}

async function target(page,step) {
  const {op,label} = step, named = {name:label,exact:true}
  let el
  if (op === 'tab') el = page.getByRole('tab',named)
  else if (op === 'click') el = page.getByRole('button',named).or(page.getByRole('menuitem',named))
  else if (op === 'select') el = page.getByRole('combobox',named)
  else if (op === 'fill') el = page.getByRole('searchbox',named).or(page.getByRole('textbox',named))
    .or(page.getByPlaceholder(label,{exact:true}))
  else {
    must(op === 'read')
    el = page.getByText(label,{exact:true})
    if (!await el.filter({visible:true}).count()) el = page.getByLabel(label,{exact:true}).or(
      page.getByPlaceholder(label,{exact:true}))
  }
  return el.filter({visible:true})
}

async function perform(page,step,el) {
  const {op,value} = step
  await el.scrollIntoViewIfNeeded({timeout:3500})
  must((!el.count || await el.count() === 1) && await el.isVisible())
  if (op === 'read') return
  must(await el.isEnabled() && await el.evaluate(n =>
    !n.closest('a, [contenteditable=true], [role=alertdialog], [type=submit], [type=password]') &&
    !(n.tagName === 'BUTTON' && n.type === 'submit' && n.form)))
  const opts = {timeout:3000}
  if (op === 'fill') {
    must(await el.evaluate(n => n.matches('textarea,input[type=search],input[type=text],input:not([type])') &&
      !/password|otp|secret|session|token|mail|phone|payment|card/i.test([n.id,n.name,n.autocomplete].join(' '))))
    await el.fill(value,opts)
  } else if (op === 'select') {
    await el.selectOption({label:value},opts)
  } else {
    must(op === 'click' || op === 'tab')
    await el.click(opts)
    if (op === 'tab') must(await el.getAttribute('aria-selected') === 'true')
    return
  }
  // Controlled inputs may reflect the route update asynchronously. Only read again.
  const until = Date.now() + 2000
  for (;;) {
    const timeout = until - Date.now()
    must(timeout > 0)
    const current = op === 'fill' ? await el.inputValue({timeout}) :
      await el.evaluate(n => n.selectedOptions.length === 1 && n.selectedOptions[0].label, null, {timeout})
    if (current === value) return
    await page.waitForTimeout(Math.min(50,Math.max(0,until - Date.now())))
  }
}

// Capture the live viewport. Suppress text, generated content, all media, values
// and backgrounds containing images. The outline marks the measured element.
// Redact both exposed edges of the crop, verified again by the image vault.
async function masked(page,anchor,after,observe) {
  await anchor.scrollIntoViewIfNeeded({timeout:4000})
  await page.evaluate(() => document.fonts.ready)
  const inspect = async () => {
    const state = await observe()
    const region = await anchor.evaluate(el => {
      const box = el.getBoundingClientRect()
      if (box.width < 1 || box.height < 1 || innerWidth !== 1440 || innerHeight < 380 ||
          document.querySelector('dialog[open],iframe,object,embed') ||
          [...document.querySelectorAll('*')].some(n => n.shadowRoot)) return null
      const path = []
      for (let p=el; p.parentElement; p=p.parentElement)
        path.unshift(':nth-child(' + ([...p.parentElement.children].indexOf(p)+1) + ')')
      const x = Math.round(Math.max(0,Math.min(900,box.x+Math.min(240,box.width/2)-270)))
      const y = Math.round(Math.max(0,Math.min(innerHeight-360,box.y+Math.min(150,box.height/2)-180)))
      if (box.bottom <= y+18 || box.y >= y+342 || box.right <= x || box.x >= x+540) return null
      const imageBox = el.localName === 'img' ? [box.x,box.y,box.width,box.height] : null
      return {selector:'html > '+path.join(' > '),clip:{x,y,width:540,height:360},imageBox}
    })
    must(region)
    return {state,...region}
  }
  const initial = await inspect(), {state,clip,selector,imageBox} = initial
  // Media stays hidden. Show only its measured outline on the second frame.
  const imageOutline = after && imageBox ?
    'body::after {content:""!important;display:block!important;position:fixed!important;z-index:2147483646!important;' +
    'left:'+imageBox[0]+'px!important;top:'+imageBox[1]+'px!important;width:'+imageBox[2]+'px!important;' +
    'height:'+imageBox[3]+'px!important;outline:3px solid #007ca8!important;pointer-events:none!important}' : ''
  const style = [
    '* {transition:none!important;animation:none!important;color:transparent!important; -webkit-text-fill-color:transparent!important; text-shadow:none!important; background-image:none!important; list-style:none!important; caret-color:transparent!important; mask-image:none!important;}',
    'img,svg,canvas,video,audio,object,embed,iframe,picture,input[type=image],input[type=file],[contenteditable],meter,progress {visibility:hidden!important}',
    '*::before,*::after,*::marker,*::placeholder {content:none!important;color:transparent!important;-webkit-text-fill-color:transparent!important;}',
    // Native focus rings animate outside the masked input by a pixel on Chromium.
    'input:focus,textarea:focus,select:focus {outline:none!important;}',
    'html::before,html::after {content:""!important;visibility:visible!important;display:block!important;position:fixed!important;left:0!important;width:100vw!important;height:18px!important;background:#1b2a41!important;z-index:2147483647!important}',
    'html::before {top:' + clip.y + 'px!important} html::after {top:' + (clip.y+342) + 'px!important}',
    imageOutline,
    after ? selector + ' {outline:3px solid #007ca8!important;outline-offset:2px!important}' : ''
  ].join('\n')
  // Geometrically cover text (including emoji), native controls and media even
  // if the site overrides a stylesheet. Reject pseudo content and image paints.
  const masks = [[2,2,538,16],[2,344,538,358]]
  const controls = page.locator('input,textarea,select,option,img,svg,canvas,video,audio,object,embed,iframe,picture,[contenteditable],meter,progress')
  const text = page.locator('xpath=//*[text()[normalize-space(.) != ""]]')
  const mask = [text,controls].map(item => item.filter({visible:true}))
  const shield = await page.addStyleTag({content:style})
  try {
    const verify = async () => {
      must(same(initial,await inspect()) && await page.evaluate(() => {
        for (const el of document.querySelectorAll('body, body *')) {
          if (!el.getClientRects().length) continue
          const css = getComputedStyle(el)
          if (css.visibility !== 'visible') continue
          if (css.backgroundImage !== 'none' || css.borderImageSource !== 'none' ||
              css.maskImage !== 'none' || css.listStyleImage !== 'none') return false
          for (const pseudo of ['::before','::after','::marker'])
            if (!['none','normal','""'].includes(getComputedStyle(el,pseudo).content)) return false
          if (css.webkitTextFillColor !== 'rgba(0, 0, 0, 0)' || css.textShadow !== 'none') return false
        }
        return true
      }))
    }
    const shot = () => page.screenshot({type:'png',clip,mask,maskColor:'#1b2a41',
      animations:'disabled',caret:'hide',scale:'css',timeout:5000})
    await verify()
    const data = await shot()
    await verify()
    must(data.length < 240000 && data.equals(await shot()))
    await verify()
    return {data,state,meta:{clip,mask:masks[0],masks,sha256:sha(data),size:data.length}}
  } finally { await shield.evaluate(item => item.remove()) }
}

// Build a control vocabulary from the exact verified UI build, never a feed
// response. QA names may also appear as text. No unverified field values or URLs cross this boundary.
function controlNames() {
  const names = new Set(), known = new Set(), words = new Set()
  return {
    add(bytes) {
      for (const [,word] of bytes.toString().matchAll(/["'>]([^"'<>\\\r\n]{1,120})(?=["'<])/gu)) {
        if (names.size >= 80000) break
        const text = word.trim().replace(/\s+/g,' ')
        names.add(text)
        if (words.size < 80000 && /^[\p{L} .!?-]+$/u.test(text))
          for (const token of text.toLowerCase().split(/[ .!?-]+/)) words.add(token)
      }
    },
    remember(...values) {
      for (const value of values)
        if (typeof value === 'string' && value.length <= 120) known.add(value)
    },
    get(value,control=false) {
      if (!value || /(?:password|passcode|\botp\b|token|session|bearer|secret|cookie|@|https?:|[?&]\w+=|\d{6}|[\w-]{32})/i.test(value)) return ''
      if (known.has(value) || names.has(value) || qaName(value)) return value
      // Composed controls often include a live count or two translated labels.
      const parts = value.toLowerCase().split(/[ .,!?()–—-]+/u).filter(Boolean)
      return control && parts.length && parts.every(part => words.has(part) || /^\d{1,4}$/.test(part)) ? value : ''
    }
  }
}

// ElementHandles pin the exact nodes shown to the agent. Never re-resolve
// a stale ordinal to a potentially unrelated element after a re-render.
function inspectControl(n) {
  if (!n.isConnected) return null
  const tag = n.localName
  const role = n.getAttribute('role') || ({a:'link',img:'image',select:'combobox',textarea:'textbox',
    input:n.type === 'search'?'searchbox':'textbox',button:'button'})[tag] || (/^h[1-6]$/.test(tag)?'heading':'text')
  const title = (n.getAttribute('aria-label') || n.placeholder || (tag==='img'||tag==='select'?'':n.innerText) || '')
    .trim().replace(/\s+/g,' ')
  const box = n.getBoundingClientRect()
  const info = {role,label:title.length<=120?title:'',box:[box.left,box.top,box.width,box.height].map(Math.round),
    disabled:n.matches(':disabled,[aria-disabled=true]'),selected:n.matches('[aria-selected=true],[aria-checked=true],:checked')}
  if (tag === 'select') {
    info.options = Array.from(n.options).slice(0,32).map(o => o.label)
    info.value = n.selectedOptions[0]?.label || ''
  }
  if (tag === 'input' || tag === 'textarea') {
    const described = (n.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id=>document.getElementById(id)?.textContent)
    const field = [n.id,n.name,n.autocomplete,n.type,n.placeholder,n.title,n.getAttribute('aria-label'),
      ...described,...Array.from(n.labels || [],label=>label.textContent)].join(' ')
    if (/password|passcode|pin|otp|one.time|verification|security.code|secret|session|token|phone|mail|payment|card|cvv|cvc|cc-|mật khẩu|xác thực/i.test(field)) return null
    if (!/^\s*\d[\d\s-]*$/.test(n.value)) info.value = n.value
  }
  if (tag === 'img') {
    const fit = getComputedStyle(n).objectFit, w = n.clientWidth, h = n.clientHeight
    info.image = {width:n.naturalWidth,height:n.naturalHeight,fit,loaded:n.complete && n.naturalWidth>0,
      cropped:null}
    if (info.image.loaded && w && h && ['cover','contain','fill'].includes(fit)) {
      const scale = Math.max(w/n.naturalWidth,h/n.naturalHeight)
      info.image.cropped = fit === 'cover' && Math.max(n.naturalWidth*scale-w,n.naturalHeight*scale-h)>1
    }
  }
  return info
}

async function interactive(page,action,channel,names,staff,ready,settle,complete) {
  let sequence = 0, mark, pinned, held
  const steps = [], refs = new Map()
  const roles = new Set(['button','tab','menuitem','link','textbox','searchbox','combobox','image','img',
    'heading','status','text','checkbox','radio','option','switch','slider','listbox'])
  async function snapshot() {
    await ready()
    for (const row of refs.values()) if (row.el !== mark?.el && row.el !== mark?.anchor?.el)
      await row.el.dispose()
    refs.clear()
    await held?.dispose()
    held = await page.evaluateHandle(() => {
      const found = []
      for (const n of document.querySelectorAll('button,input,select,textarea,a,img,h1,h2,h3,h4,h5,h6,[role],label,[data-testid],p,span,div')) {
        if (n.closest('[contenteditable=true],[aria-hidden=true],[type=password],[type=hidden],script,style,svg')) continue
        if (n.matches('p,span,div') && !n.hasAttribute('role') &&
            (n.children.length || !n.textContent.trim() || n.closest('button,a,[role],label'))) continue
        const b = n.getBoundingClientRect()
        if (b.width <= 0 || b.height <= 0 || b.right <= 0 || b.bottom <= 0 || b.x >= innerWidth ||
            b.y >= innerHeight || getComputedStyle(n).visibility !== 'visible') continue
        found.push(n)
      }
      return found.sort((a,b)=>Number(a.matches('div:not([role]),span:not([role]),p'))-
        Number(b.matches('div:not([role]),span:not([role]),p'))).slice(0,160)
    })
    const controls = []
    let bytes = 0
    for (const handle of (await held.getProperties()).values()) {
      const el = handle.asElement(), info = el && await el.evaluate(inspectControl)
      const label = info && names.get(info.label,info.role!=='text')
      if (!info || !roles.has(info.role) || (!label && info.role === 'text')) {
        await handle.dispose()
        continue
      }
      const ref = 'e'+(++sequence)
      const item = {...info,label,ref}
      if (info.options) item.options = info.options.map(value=>names.get(value,true)).filter(Boolean)
      if (Object.hasOwn(info,'value')) item.value = names.get(info.value,!!info.options)
      bytes += Buffer.byteLength(JSON.stringify(item))+1
      if (bytes > 60000) {await handle.dispose(); continue}
      refs.set(ref,{el,info,ref,tag:info.role+' '+sequence})
      controls.push(item)
    }
    await ready()
    return {controls,marked:mark?.ref || null,incomplete:!complete()}
  }
  const live = async entry => {
    if (!entry || !await entry.el.isVisible()) return false
    const now = await entry.el.evaluate(inspectControl)
    return now && now.label === entry.info.label && now.role === entry.info.role && same(now.box,entry.info.box)
  }
  const record = (op,entry) => steps.push({op,label:entry?.tag || 'page',value:''})
  const visible = async () => ({ready:true,subject:true})
  const seal = async (entry,state) => {
    const absent = state === 'absent'
    must(state === 'visible' || (!staff && (absent || state === 'cropped')))
    if (absent) must(entry === mark && mark.anchor && await live(mark.anchor) && names.get(mark.info.label,true) && mark.unique && complete())
    else must(await live(entry))
    const anchor = absent ? mark.anchor : entry
    const observeState = async () => {
      await ready()
      let subject = true
      if (absent) {
        const named = await target(page,{op:'read',label:mark.info.label})
        const count = await named.count()
        must(count<=1 && complete())
        subject = count === 1 || await mark.el.isVisible()
      } else {
        const now = await entry.el.evaluate(inspectControl)
        must(now && now.role === entry.info.role && now.label === entry.info.label)
        if (now.image) must(now.image.loaded)
        if (state === 'cropped') {
          must(typeof now.image?.cropped === 'boolean' && same(now.image,entry.info.image))
          subject = now.image.cropped
        }
      }
      return {ready:true,subject}
    }
    const after = await masked(page,anchor.el,true,observeState)
    must(same(after.state,await observeState()) && await live(anchor))
    const result = pair(action,mark.before,after)
    const proposal = {...action,steps,check:{label:entry.tag,state}}
    return {result,proposal}
  }
  let error
  for (let i=0; i<48; i++) {
    const snap = await snapshot()
    channel.send(error ? {error,snapshot:snap} : {snapshot:snap})
    const command = await channel.next()
    await ready()
    const {op,ref,value,state,ms,dy} = command
    const entry = op === 'check' && state === 'absent' && mark && ref === mark.ref ? mark : refs.get(ref)
    error = undefined
    if (op === 'snapshot') continue
    if (staff && !['mark','read','scroll','wait','check'].includes(op)) {error='denied_action';continue}
    if (op === 'check' && !mark) {error='mark_required';continue}
    if (op === 'check') {
      let sealed
      try { sealed = await seal(entry,state) }
      catch { error='check_unavailable';continue }
      channel.send({proposal:sealed.proposal})
      const ack = await channel.next()
      must(ack.op === 'commit' && /^[a-f0-9]{64}$/.test(ack.scenario_sha))
      await ready()
      Object.assign(sealed.result.sample,{scenario_sha:ack.scenario_sha,steps:steps.map(s=>s.op),write:'none'})
      return sealed.result
    }
    if (op === 'wait' || op === 'scroll') {
      if (op === 'wait' && Number.isSafeInteger(ms) && ms>=100 && ms<=5000) await page.waitForTimeout(ms)
      else if (op === 'scroll' && Number.isSafeInteger(dy) && dy && Math.abs(dy)<=2000) {
        await page.mouse.wheel(0,dy)
        await settle()
      } else {error='invalid_command';continue}
      record(op)
      continue
    }
    if (!await live(entry)) {error='stale_ref';continue}
    const {el,info} = entry
    try {
      if (op === 'mark') {
        const before = await masked(page,el,false,visible)
        must(await live(entry))
        const anchor = [...refs.values()].find(x=>x!==entry && x.info.role==='heading' && names.get(x.info.label))
        const unique = !!info.label && await (await target(page,{op:'read',label:info.label})).count() === 1
        mark = {...entry,before,anchor,unique}
      } else if (op === 'read') {
        await el.scrollIntoViewIfNeeded({timeout:3000})
      } else {
        const permitted = {click:['button','menuitem','checkbox','radio','switch'],tab:['tab'],
          fill:['textbox','searchbox'],select:['combobox']}
        const label = names.get(info.label,true)
        if (!label || info.disabled || /\b(delete|remove|send|pay|refund|transfer|checkout|submit|publish|save|confirm|invite|export|download|permission|logout)\b/i.test(label)) {
          error='denied_action';continue
        }
        if (op === 'hover') await el.hover({timeout:3000})
        else if (op === 'press') {
          must(['ArrowDown','ArrowUp','ArrowLeft','ArrowRight','Home','End','Escape','Tab'].includes(value) &&
            await el.evaluate(n=>!n.closest('form,a,[contenteditable=true],[role=alertdialog],[type=password]')))
          await el.press(value,{timeout:3000})
        } else {
          must(Object.hasOwn(permitted,op) && permitted[op].includes(info.role))
          if (op === 'fill' || op === 'select') must(typeof value === 'string' && /^[\p{L}\p{M}\p{N} .,\-]{0,100}$/u.test(value))
          await perform(page,{op,value},el)
          if (op === 'fill' || op === 'select') names.remember(value)
        }
        await settle()
      }
      record(op,entry)
    } catch { error='interaction_failed' }
  }
  throw Error()
}

export async function dynamicCapture(ctx,page,view,deadline,fetchRoute=(route,opts)=>route.fetch(opts),channel) {
  const {action} = view
  must(view.captureMode === 'scenario' && action.action === 'scenario' && /^[a-f0-9]{64}$/.test(view.scenario_sha) &&
    Number.isSafeInteger(deadline) && (channel ?
      action.live === true && action.write === 'none' && !view.endpoint && !action.steps && !action.check :
      !action.live && action.steps.length > 0 && action.steps.length <= 8))
  const names = channel && controlNames()
  const active = () => Date.now() < deadline*1000 && ctx.pages().length === 1 && !page.isClosed()
  const local = (await ctx.storageState()).origins.find(item=>item.origin === web).localStorage
  const keys = local.filter(item => item.name === 'nexora_v3_nexora_auth_tokens')
  must(keys.length === 1)
  const token = JSON.parse(keys[0].value).accessToken
  must(typeof token === 'string' && token.length && !/\s/.test(token))
  const authorization = 'Bearer ' + token
  const options = {maxRedirects:0,maxRetries:0,timeout:10000}
  let spent = false, failed = false, incomplete = false, inflight = 0
  const request = async (path,method='GET',data) => {
    const writing = method !== 'GET'
    must(active() && !failed && !inflight && (!writing || !spent))
    if (writing) spent = true // No retry even after a timeout or ambiguous response.
    const url = apiOrigin + path
    const headers = {authorization,accept:'application/json'}
    if (writing) headers['content-type'] = 'application/json'
    const req = {url:()=>url,method:()=>method,postData:()=>data?JSON.stringify(data):null,headers:()=>headers}
    const response = await fetchRoute({request:()=>req,fetch:opts=>ctx.request.fetch(url,opts)},
      {...options,method,headers,...(data?{data}:{})})
    try {
      must(response.status() === (method === 'POST' ? 201 : 200) && active())
      return await response.json()
    } finally { await response.dispose() }
  }
  const staff = view.slot === 'staff'
  must(staff || (view.slot == null && view.staffBusiness === undefined))
  let salon
  const membership = async () => verifyStaff('staff/businesses',
    await request('/api/v1/staff/businesses?PageNumber=1&PageSize=1'),view.identities,view.staffBusiness)
  if (staff) {
    must(personalPages.get(action.module)?.includes(view.path) && action.write === 'none' &&
      (channel || action.check.state === 'visible' && action.steps.every(s=>s.op === 'read')) && !view.endpoint)
    for (const name of ['userprofile/me','staff/profile']) {
      const profile = await request('/api/v1/'+name)
      verifyStaff(name,profile,view.identities)
      if (channel) names.remember(profile.fullName,profile.displayName,profile.firstName,profile.lastName)
    }
    salon = await membership()
  }
  let business
  if (!staff) {
    const me = await request('/api/v1/userprofile/me')
    verifyD2Binding('userprofile/me',me,view.identities)
    business = await request('/api/v1/merchant/business')
    verifyD2Binding('merchant/business',business,view.identities)
    if (channel) names.remember(me.fullName,me.displayName,me.firstName,me.lastName,business.name,business.businessName)
  }
  // Use only the account's verified business ID. Never follow a ticket-supplied detail link.
  const staffPath = salon && view.path === '/staff/work-orders' ? view.path + '/' + salon : view.path
  const site = new URL(web + (staff ? staffPath : guardPath(view.path,business)))
  must(clean(site) && site.origin === web && (staff || !/^\/(?:staff|a)(?:\/|$)/.test(site.pathname)))
  await ctx.routeWebSocket(/.*/,ws=>ws.close())
  // Lazy chunks arrive in bursts. Hand a freed slot directly to the oldest waiter.
  const counters = new Map(), waiting = []
  let available = 5
  await ctx.route('**/*', async route => {
    const r = route.request(), u = new URL(r.url())
    const deny = () => route.abort('blockedbyclient').catch(()=>{})
    let response, reserved = false
    inflight++
    try {
      must(active() && !failed && !r.redirectedFrom())
      if (!clean(u) || ![web,apiOrigin].includes(u.origin)) return await deny()
      if (u.pathname === '/api/v1/userprofile/verified-status') return await deny()
      if (salon && u.origin === apiOrigin && r.method() === 'GET' &&
          /^\/api\/v1\/staff\/clock\/[a-f0-9-]{36}\/status$/i.test(u.pathname)) return await deny()
      if (salon && u.origin === apiOrigin && r.method() === 'GET' && view.path !== '/staff/calendar' &&
          u.pathname === '/api/v1/staff/pos/'+salon+'/schedule/today') return await deny()
      if (salon && u.origin === apiOrigin && r.method() === 'GET' && [
        '/api/v1/staff/beeps/active', '/api/v1/merchant/pos/'+salon+'/access',
        '/api/v1/merchant/restaurant/'+salon+'/access',
        '/api/v1/merchant/restaurant/'+salon+'/cameras/access/me'
      ].includes(u.pathname)) return await deny()
      // Block background features without treating them as data for the selected screen.
      if (staff && u.origin === apiOrigin && r.method() === 'GET' && !view.reads.includes(u.pathname) &&
          ['community/connect/me','staff/pos/work-orders/pending-acceptance-count','taxiq/staff/tax-years',
            'staff/payment-methods','staff/ai-assistant/status'].includes(u.pathname.slice('/api/v1/'.length))
            && u.pathname.startsWith('/api/v1/')) return await deny()
      if (denyD2Locally(r) && !view.reads.includes(u.pathname)) return await deny()
      must(r.frame() === page.mainFrame() && !r.serviceWorker() && r.method() === 'GET' && !r.postData())
      const read = u.origin === apiOrigin && ['xhr','fetch'].includes(r.resourceType()) && allowedRead(u,view,business)
      const asset = u.origin === web && !u.search && /^\/assets\/[a-zA-Z0-9_.-]+\.(?:css|js|woff2?)$/.test(u.pathname)
        && Object.hasOwn(view.static,u.href)
      const document = r.isNavigationRequest() && u.href === site.href && r.resourceType() === 'document'
      if (!(asset || read || document)) {
        if (u.origin === apiOrigin && ['xhr','fetch'].includes(r.resourceType())) {
          // An aborted business read may produce a false empty state.
          must(!view.reads.includes(u.pathname) && !u.pathname.startsWith(tags))
          incomplete = true
        }
        must(!r.isNavigationRequest() && !['script','stylesheet'].includes(r.resourceType()))
        return await deny()
      }
      const count = 1+(counters.get(u.href)||0)
      counters.set(u.href,count)
      must(count <= (document?2:8) && counters.size <= 2000)
      const headers = {'accept-encoding':'identity'}
      if (read) {
        const initial = r.headers()
        must(initial.authorization === authorization && !Object.keys(initial).some(k =>
          /^x-(?:impersonation|business|location|tenant|merchant|staff)/i.test(k)))
        Object.assign(headers,{authorization,origin:web,accept:'application/json'})
      }
      if (available > 0) available--
      else await new Promise(resolve => waiting.push(resolve))
      reserved = true
      must(active() && !failed)
      response = await fetchRoute(route,{...options,headers})
      must(active() && response.status() === 200)
      if (read) {
        const name = u.href.slice(api.length).split('?')[0]
        if (staff && ['userprofile/me','staff/profile','staff/businesses','staff/link-requests'].includes(name))
          verifyStaff(name,await response.json(),view.identities,view.staffBusiness)
        else if (!staff && ['userprofile/me','merchant/business'].includes(name))
          verifyD2Binding(name,await response.json(),view.identities)
      } else {
        const bytes = await response.body()
        must(sha(bytes) === (document?view.documentSha:view.static[u.href]))
        if (channel && (document || r.resourceType() === 'script')) names.add(bytes)
      }
      await route.fulfill({response})
    } catch {
      failed = true
      await deny()
    } finally {
      try { await response?.dispose().catch(()=>{}) }
      finally {
        inflight--
        if (reserved) {
          const next = waiting.shift()
          if (next) next()
          else available++
        }
      }
    }
  })
  const atTarget = () => {
    const u = new URL(page.url())
    if (u.href === site.href) return true
    return !!salon && view.path === '/staff/work-orders' && clean(u) && u.origin === site.origin &&
      u.pathname === site.pathname && /^\?date=\d{4}-\d{2}-\d{2}&status=(assigned|all|in-service|completed)$/.test(u.search)
  }
  const ready = async () => {
    for (let i=0; i<35 && inflight; i++) await page.waitForTimeout(65)
    const u = new URL(page.url())
    must(active() && !failed && !inflight && clean(u) && u.origin === site.origin && u.pathname === site.pathname &&
      !await page.locator('[aria-busy=true]:visible,[role=alertdialog]:visible,[role=alert]:visible,input[type=password]:visible').count())
  }
  const settle = async () => {
    await page.waitForTimeout(350)
    await page.waitForLoadState('networkidle',{timeout:9000})
    for (let i=0; i<30 && inflight; i++) await page.waitForTimeout(100)
    await ready()
  }
  const observe = async () => {
    await ready()
    const item = await target(page,{op:'read',label:action.check.label})
    const count = await item.count()
    must(count <= 1)
    return {ready:true,subject:count === 1}
  }
  const open = async () => {
    await page.goto(site.href,{waitUntil:'domcontentloaded',timeout:20000})
    await settle()
    must(atTarget() && await page.locator('body').evaluate(n=>!!n.innerText.trim()))
  }
  await open()
  if (channel) {
    const result = await interactive(page,action,channel,names,staff,ready,settle,()=>!incomplete)
    await ready()
    must(!spent)
    if (staff) {
      must(!incomplete && result.sample.after.subject && atTarget())
      if (salon) must(await membership() === salon)
      result.sample.role = 'staff'
    }
    return result
  }
  const writing = action.write !== 'none'
  const first = writing ? page.locator('body') : await target(page,action.steps[0])
  const before = await masked(page,first,false,observe)
  let record
  if (writing) {
    record = await prepare(view,request)
    await open()
  }
  let last
  for (const step of action.steps.slice(Number(writing))) {
    await ready()
    last = await target(page,step)
    await perform(page,step,last)
    await settle()
  }
  const expected = await observe()
  const anchor = expected.subject ? await target(page,{op:'read',label:action.check.label}) : last
  // A missing target only means absence when a separate, stable UI anchor
  // remains in view. A failed load or an unverified write never gets a verdict.
  must(anchor && await anchor.count() === 1 && await anchor.isVisible() && spent === writing)
  const after = await masked(page,anchor,true,observe)
  must(same(expected,after.state) && (expected.subject || !incomplete))
  await ready()
  if (staff) must(!incomplete && expected.subject && atTarget())
  const result = pair(action,before,after)
  if (staff) {
    if (salon) must(await membership() === salon)
    result.sample.role = 'staff'
  }
  if (writing) result.record_sha = record
  Object.assign(result.sample,{scenario_sha:view.scenario_sha,steps:action.steps.map(s=>s.op),write:action.write})
  return result
}

async function run() {
  const input = process.argv[2] === '--interactive' && createInterface({input:process.stdin,crlfDelay:Infinity})
  const lines = input && input[Symbol.asyncIterator]()
  const channel = input && {
    async next() {
      const {value,done} = await lines.next()
      must(!done && value.length <= 1048576)
      return JSON.parse(value)
    },
    send(packet) { process.stdout.write(JSON.stringify(packet)+'\n') }
  }
  const {deadline,view}=channel ? await channel.next() : JSON.parse(readFileSync(0,'utf8'))
  if (channel) must(view.captureMode === 'scenario')
  must(hostname()==='gw-01' && process.getuid()===966 && Object.keys(networkInterfaces()).every(k=>k==='lo'))
  const st=lstatSync('/nexora.json')
  must(st.isFile() && st.uid===966 && (st.mode&0o777)===0o600 && st.size<=1048576 && st.nlink===1)
  const site=new URL(web+view.path)
  must(clean(site) && site.origin===web && site.href===web+view.path && lstatSync('/nexora.sock').isSocket())
  if (view.captureMode !== 'scenario') must(site.pathname.startsWith('/dashboard/') && !site.search)
  const relay=createServer(c=>{const p=connect('/nexora.sock');c.on('error',()=>p.destroy());p.on('error',()=>c.destroy());c.pipe(p).pipe(c)})
  await new Promise((ok,no)=>relay.once('error',no).listen(17894,'127.0.0.1',ok))
  let browser
  try {
    browser=await chromium.launch({headless:true,proxy:{server:'http://127.0.0.1:17894'}})
    let storageState = '/nexora.json'
    if (view.slot === 'staff') {
      // initStorage removes all Nexora keys when the web storage version is missing.
      storageState = JSON.parse(readFileSync(storageState,'utf8'))
      const [origin] = storageState.origins
      must(storageState.origins.length === 1 && origin.origin === web && !storageState.cookies.length)
      const prefix = 'nexora_active_storage_prefix'
      must(!origin.localStorage.some(item=>item.name === prefix))
      origin.localStorage.push({name:prefix,value:'nexora_v3_'})
    }
    const ctx=await browser.newContext({viewport:{width:1440,height:view.captureMode === 'services-d2' ? 900 : 1080},deviceScaleFactor:1,
      acceptDownloads:false,serviceWorkers:'block',storageState,locale:'en-US'})
    const counters=new Map(), validated=new Set(), d2=view.captureMode==='services-d2'
    const page=await ctx.newPage()
    if(view.captureMode === 'scenario') {
      const result = await dynamicCapture(ctx,page,view,deadline,undefined,channel)
      if (channel) channel.send(result)
      else process.stdout.write(JSON.stringify(result))
      return
    }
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
    if (input) input.close()
    await browser?.close()
    relay.close()
  }
}
if (process.argv[1] === '/kit/capture.mjs') run().catch(() => {
  if (process.argv[2] === '--interactive') process.stdin.destroy()
  process.exitCode = 1
})
