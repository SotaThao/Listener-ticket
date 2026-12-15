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
export async function measure(page,view,idle) {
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
  must(!before.data.equals(after.data))
  return {sample:{role:'owner',action:action.action,safe:true,before:before.state,after:after.state},
          files:{'01-before.png':before.meta,'02-after.png':after.meta},
          frames:{'01-before.png':before.data.toString('base64'),'02-after.png':after.data.toString('base64')}}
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
    const ctx=await browser.newContext({viewport:{width:1440,height:1080},deviceScaleFactor:1,
      acceptDownloads:false,serviceWorkers:'block',storageState:'/nexora.json',locale:'en-US'})
    const counters=new Map(), validated=new Set()
    let inflight=0, failed=false
    await ctx.routeWebSocket(/.*/,ws=>ws.close())
    await ctx.route('**/*',async route=>{
      const r=route.request(), u=new URL(r.url()), name=r.url().slice(api.length)
      let response
      inflight++
      try {
        must(clean(u) && Number.isSafeInteger(deadline) && Date.now()<deadline*1000 &&
             r.method()==='GET' && !r.redirectedFrom() && !failed)
        const read=r.url().startsWith(api) && endpoints.includes(name) && view.reads.includes(name)
        const asset=u.origin===web && Object.hasOwn(view.static,r.url())
        must(read || asset || (u.href===site.href && r.isNavigationRequest()))
        const n=1+(counters.get(u.href)||0)
        counters.set(u.href,n)
        must(n<=(read?4:1))
        response=await route.fetch({maxRedirects:0,maxRetries:0,timeout:12000})
        must(response.status()===200)
        if(asset)must(sha(await response.body())===view.static[r.url()])
        if(read && ['userprofile/me','merchant/business'].includes(name)) {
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
    const page=await ctx.newPage()
    await page.goto(site.href,{waitUntil:'domcontentloaded',timeout:20000})
    const active=()=>validated.size===2 && !failed && !inflight && Date.now()<deadline*1000 && ctx.pages().length===1
    const pair=await measure(page,view,active)
    must(active())
    process.stdout.write(JSON.stringify(pair))
  } finally {
    await browser?.close()
    relay.close()
  }
}
if(process.argv[1]==='/kit/capture.mjs')run().catch(()=>{process.exitCode=1})
