// Historical fixtures only. No executable entry point or browser session bootstrap.
import {createHash} from 'node:crypto'
import {isDeepStrictEqual as same} from 'node:util'
import {pair as pack,openPage,prepare} from './browser.mjs'
export {verifyD2Binding,denyD2Locally,verifyStaff,allowedRead} from './browser.mjs'
const must=ok=>{if(!ok)throw Error()}
const sha=data=>createHash('sha256').update(data).digest('hex')
const web='https://nexoratouch.com', api='https://api.nexoratouch.com/api/v1/'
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
  return pack(action,before,after)
}

// Capture the live viewport. Suppress text, generated content, all media, values
// and backgrounds containing images. The outline marks the measured element.
// Redact both exposed edges of the crop, verified again by the image vault.
async function masked(page,anchor,after,observe,viewport=false) {
  if (!viewport) await anchor.scrollIntoViewIfNeeded({timeout:4000})
  await page.evaluate(() => document.fonts.ready)
  const inspect = async () => {
    const state = await observe()
    const region = await anchor.evaluate((el,viewport) => {
      const box = el.getBoundingClientRect()
      if (box.width < 1 || box.height < 1 || innerWidth !== 1440 || innerHeight < 380 ||
          document.querySelector('dialog[open],iframe,object,embed') ||
          [...document.querySelectorAll('*')].some(n => n.shadowRoot)) return null
      if (viewport) return {selector:'body',clip:{x:450,y:Math.round(innerHeight/2-180),width:540,height:360},imageBox:null}
      const path = []
      for (let p=el; p.parentElement; p=p.parentElement)
        path.unshift(':nth-child(' + ([...p.parentElement.children].indexOf(p)+1) + ')')
      const x = Math.round(Math.max(0,Math.min(900,box.x+Math.min(240,box.width/2)-270)))
      const y = Math.round(Math.max(0,Math.min(innerHeight-360,box.y+Math.min(150,box.height/2)-180)))
      if (box.bottom <= y+18 || box.y >= y+342 || box.right <= x || box.x >= x+540) return null
      const imageBox = el.localName === 'img' ? [box.x,box.y,box.width,box.height] : null
      return {selector:'html > '+path.join(' > '),clip:{x,y,width:540,height:360},imageBox}
    },viewport)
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
    viewport && after ? 'body::after {content:""!important;display:block!important;position:fixed!important;z-index:2147483646!important;left:455px!important;top:' + (clip.y+24) + 'px!important;width:530px!important;height:312px!important;outline:2px solid #007ca8!important;pointer-events:none!important}' : '',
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

const personalPages = new Map([
  ['staff-dashboard-home', ['/staff']],
  ['staff-earnings-payments', ['/staff/earnings','/staff/payments','/staff/tips','/staff/transactions']],
  ['staff-salons', ['/staff/salons']],
  ['staff-work-orders-calendar', ['/staff/calendar','/staff/work-orders']],
  ['taxiq-staff', ['/staff/taxiq',...['deductions','receipts','logs','income','payouts'].map(s=>'/staff/taxiq/'+s)]]
])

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

export async function dynamicCapture(ctx,page,view,deadline,fetchRoute) {
  const {action} = view
  must(action.steps.length > 0 && action.steps.length <= 8)
  if (view.slot === 'staff') must(personalPages.get(action.module)?.includes(view.path) &&
    action.check.state === 'visible' && action.steps.every(s=>s.op === 'read'))
  const {open,ready,settle,atTarget,staff,request,salon,membership,signals,wrote} =
    await openPage(ctx,page,view,deadline,fetchRoute)
  const observe = async () => {
    await ready()
    const item = await target(page,{op:'read',label:action.check.label})
    const count = await item.count()
    must(count <= 1)
    return {ready:true,subject:count === 1}
  }
  await open()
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
  must(anchor && await anchor.count() === 1 && await anchor.isVisible() && wrote() === writing)
  const after = await masked(page,anchor,true,observe)
  must(same(expected,after.state) && (expected.subject || !signals().incomplete))
  await ready()
  if (staff) must(!signals().incomplete && expected.subject && atTarget())
  const result = pair(action,before,after)
  if (staff) {
    if (salon) must(await membership() === salon)
    result.sample.role = 'staff'
  }
  if (writing) result.record_sha = record
  Object.assign(result.sample,{scenario_sha:view.scenario_sha,steps:action.steps.map(s=>s.op),write:action.write})
  return result
}
