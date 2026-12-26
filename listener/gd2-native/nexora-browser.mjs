// The model writes a short list of steps. It never gets a browser handle, session file, script or HTTP tool.
// Chromium has no network namespace route. Only the host can fulfill a permitted request, and it only reads.
import { spawn } from 'node:child_process'
import { existsSync, lstatSync, mkdirSync, readFileSync, realpathSync, rmSync } from 'node:fs'
import { request } from 'node:http'
import { createRequire } from 'node:module'
import { dirname, extname, join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { exact, need, read, REPOS, save, secret, sha } from './nexora.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const types = {'.html':'text/html','.js':'application/javascript','.css':'text/css','.json':'application/json',
  '.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.svg':'image/svg+xml','.webp':'image/webp',
  '.woff2':'font/woff2','.ico':'image/x-icon'}
// Pictures and fonts the pages take from elsewhere. A fixed list: a changed page must not reach a host of its choice.
const elsewhere = new Set(['fonts.googleapis.com','fonts.gstatic.com','cdn-icons-png.flaticon.com','images.unsplash.com'])
const why = {session:'Chưa có phiên đăng nhập cho vai này.',expired:'Phiên đăng nhập đã hết hạn.',refused:'Máy chủ từ chối hoặc lỗi khi trang đọc dữ liệu.',page:'Không mở được trang.',
  write:'Phải ghi dữ liệu thật mới kiểm được.',element:'Không thấy phần tử cần kiểm.',case:'Cách kiểm không hợp lệ.',
  fixture:'Chưa có dữ liệu mẫu để chạy máy chủ tại máy.',answer:'Trang không cho kết quả rõ ràng.'}
const unsure = note => ({status:'unsure',note:note || why.answer})

const line = (value,max) => typeof value==='string' && !!value.trim() && value.length<=max && !/[\p{Cc}\p{Cf}]/u.test(value)
const whole = (value,max) => Number.isInteger(value) && value>=0 && value<=max
export const sitePath = path => line(path,300) && /^\/(?!\/)[^\s\\#]*$/.test(path)
  && !/(?:^|\/)\.\.?(?:[/?]|$)|%(?:2e|2f|5c)/i.test(path)

function target(value) {
  const {nth,...at} = value
  if (nth!==undefined && !whole(nth,50)) return false
  if (Object.hasOwn(at,'role')) return exact(at,at.name===undefined?'role':'role name') && /^[a-z]{2,20}$/.test(at.role)
    && (at.name===undefined || line(at.name,120))
  if (Object.hasOwn(at,'css')) return exact(at,'css') && /^[\w\s#.[\]="':()>+~*,-]{1,200}$/.test(at.css) && !at.css.includes('>>')
  return ['label','text','testid'].some(kind=>exact(at,kind) && line(at[kind],120))
}

const steps = {
  open:s=>exact(s,'do path') && sitePath(s.path),
  click:s=>exact(s,'do at') && target(s.at),
  wait:s=>exact(s,'do at') && target(s.at),
  fill:s=>exact(s,'do at text') && target(s.at) && line(s.text,200),
  select:s=>exact(s,'do at value') && target(s.at) && line(s.value,120),
  press:s=>exact(s,'do key') && /^(?:Enter|Tab|Escape|Space|Backspace|Arrow(?:Up|Down|Left|Right))$/.test(s.key),
  scroll:s=>exact(s,'do px') && Number.isInteger(s.px) && Math.abs(s.px)<=5000,
}
const values = {
  text:v=>line(v,200), visible:v=>typeof v==='boolean', count:v=>whole(v,1000), attribute:v=>typeof v==='string' && v.length<=200,
  json:v=>typeof v==='boolean' || Number.isFinite(v) || typeof v==='string' && v.length<=200,
}

/** right and wrong are the two results; null stands for anything else and then needs a sign that the page has loaded. */
export function validCase(example) {
  try {
    const {role,steps:list,expect} = example
    const {what,at,name,path,anchor,right,wrong} = expect
    const loose = right===null || wrong===null
    const keys = {text:at?'at ':'',visible:'at ',count:'at ',attribute:'at name ',json:'path name '}[what]
    const early = what==='visible' || what==='count' && (loose || right===0 || wrong===0) || what==='text' && loose && !at
    return exact(example,'role steps expect') && ['public','owner','staff'].includes(role) && !secret(JSON.stringify(example))
      && Array.isArray(list) && list.length>0 && list.length<=15 && list[0].do==='open'
      && list.every(s=>Object.hasOwn(steps,s.do) && steps[s.do](s))
      && Object.hasOwn(values,what) && exact(expect,keys+(anchor?'anchor ':'')+'what right wrong')
      && [right,wrong].every(v=>v===null || values[what](v)) && right!==wrong && (what!=='visible' || !loose)
      && (!at || target(at)) && (what!=='count' || at.nth===undefined) && (anchor ? target(anchor) : !early)
      && (what!=='attribute' || /^[a-z][a-z-]{0,40}$/.test(name))
      && (what!=='json' || sitePath(path) && !path.includes('?') && /^[\w-]{1,60}(?:\.[\w-]{1,60}){0,7}$/.test(name))
  } catch { return false }
}

export function sessionPath(env,role) {
  need(['staging','master'].includes(env) && ['public','owner','staff'].includes(role),'session')
  return role==='public' ? null : '/run/tg-gd2/'+(env==='master'?'native':'staging')+'-'+role+'.json'
}

/** Which side may answer a request: the site, its API or a fixed picture host. Nothing but reading. */
export function permitted({url,method,type},env) {
  let to
  try { to = new URL(url) } catch { return null }
  if (!['GET','HEAD'].includes(method) || !['master','staging'].includes(env) || to.protocol!=='https:' || to.username || to.password
      || to.port) return null
  if (to.origin===REPOS.fe[env]) return ['ping','websocket','eventsource'].includes(type) ? null : 'site'
  if (to.origin===REPOS.be[env]) return ['fetch','xhr','image','media'].includes(type) ? 'api' : null
  return elsewhere.has(to.hostname) && ['image','font','stylesheet'].includes(type) ? 'asset' : null
}
const passed = headers => Object.fromEntries(Object.entries(headers).filter(([name])=>
  ['authorization','accept','accept-language'].includes(name) || /^x-(?!forwarded|real|http-method|original)/.test(name)))

function storage(env,role) {
  const file = sessionPath(env,role)
  if (!file) return undefined
  need(existsSync(file),'session')
  need(!(lstatSync(file).mode & 0o077),'session')
  const state = JSON.parse(read(file,1<<20))
  const records = state.origins.filter(r=>r.origin===REPOS.fe[env])
  need(records.length===1,'session')
  const entries = records[0].localStorage.filter(v=>v.name==='nexora_auth_tokens')
  need(entries.length===1,'session')
  const tokens = JSON.parse(entries[0].value)
  const claims = JSON.parse(Buffer.from(tokens.accessToken.split('.')[1],'base64url'))
  need(String(claims.activeRole || claims.role).toLowerCase()===role,'session')
  need(claims.exp>Date.now()/1000+600,'expired')
  return {cookies:[],origins:[{origin:records[0].origin,localStorage:entries}]}
}

async function loadWeb(url,{signal,headers={},method='GET',kind='site'}) {
  const response = await fetch(url,{method,headers,redirect:'error',credentials:'omit',
    signal:AbortSignal.any([signal,AbortSignal.timeout(15000)])})
  const chunks = []
  let bytes = 0
  for await (const chunk of response.body || []) {
    bytes += chunk.length
    need(bytes<=16<<20)
    chunks.push(chunk)
  }
  const kept = kind==='api' ? [...response.headers].filter(([name])=>name.startsWith('x-') || name==='access-control-expose-headers') : []
  return {status:response.status,body:Buffer.concat(chunks),contentType:response.headers.get('content-type') || 'text/plain',
    headers:Object.fromEntries(kept)}
}

function launch() {
  const {chromium} = createRequire(import.meta.url)('/opt/agentfleet/gd2/node_modules/playwright')
  return chromium.launch({executablePath:join(HERE,'nexora-browser.sh'),args:[
    '--disable-background-networking','--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND',
    '--force-webrtc-ip-handling-policy=disable_non_proxied_udp']})
}

function find(page,{nth,role,name,label,text,testid,css}) {
  const item = role ? page.getByRole(role,name?{name}:{}) : label ? page.getByLabel(label) : text ? page.getByText(text)
    : testid ? page.getByTestId(testid) : page.locator('css='+css)
  return nth===undefined ? item : item.nth(nth)
}

/** What the page shows now: fixed, still, or null while it cannot be told. */
async function sample(page,{what,at,name,path,anchor,right,wrong},answers) {
  if (anchor && !await find(page,anchor).isVisible()) return null
  const item = at && find(page,at)
  let value
  if (what==='visible') value = await item.isVisible()
  else if (what==='count') value = await item.count()
  else if (what==='json') {
    value = answers.get(path)
    for (const key of name.split('.')) value = value !== null && typeof value==='object' && Object.hasOwn(value,key) ? value[key] : undefined
    if (value===undefined) return null
  } else {
    if (item && !await item.isVisible()) return null
    value = what==='text' ? await (item || page.locator('body')).innerText({timeout:3000})
      : name==='value' ? await item.inputValue({timeout:3000}) : await item.getAttribute(name,{timeout:3000}) ?? ''
  }
  const is = wanted => wanted!==null && (what==='text' ? value.includes(wanted) : value===wanted)
  if (is(wrong)) return 'still'
  return is(right) || right===null ? 'fixed' : wrong===null ? 'still' : null
}

export async function inspect(env,example,opts={}) {
  let browser, code = 'answer'
  // A write that also happens while a page loads says nothing about the step. One that only a step causes does.
  // `bad` holds the reads that failed last time: a page without its data also hides the fault.
  const seen = {acting:false,early:new Set(),wrote:false,api:false,bad:new Map(),open:new Set(),answers:new Map()}
  const bad = (...kinds) => [...seen.bad.values()].find(kind=>kinds.includes(kind))
  const signal = opts.signal ? AbortSignal.any([opts.signal,AbortSignal.timeout(150000)]) : AbortSignal.timeout(150000)
  const close = ()=>browser?.close().catch(()=>{})
  try {
    need(validCase(example),'case')
    const origin = REPOS.fe[env], storageState = (opts.storage || storage)(env,example.role)
    signal.throwIfAborted()
    browser = await (opts.launch || launch)()
    signal.addEventListener('abort',close,{once:true})
    const context = await browser.newContext({storageState,serviceWorkers:'block',acceptDownloads:false,
      permissions:[],viewport:{width:1280,height:800},deviceScaleFactor:1,locale:'vi-VN',timezoneId:'Asia/Ho_Chi_Minh'})
    const page = await context.newPage()
    context.on('page',other=>void other.close())
    page.on('download',download=>void download.cancel())
    await context.routeWebSocket('**/*',socket=>void socket.close())
    await context.route('**/*',async route=>{
      const read = {}
      try {
        const request = route.request(), url = request.url(), method = request.method(), type = request.resourceType()
        if (!['GET','HEAD'].includes(method) && url.startsWith(REPOS.be[env]+'/')) {
          const key = method+new URL(url).pathname
          if (!seen.acting) seen.early.add(key)
          else if (!seen.early.has(key)) seen.wrote = true
        }
        const kind = permitted({url,method,type},env)
        need(kind && (type!=='document' || kind==='site' && request.frame()===page.mainFrame()))
        const data = kind==='api' && ['fetch','xhr'].includes(type)
        if (data) seen.open.add(read)
        const response = await (opts.get || loadWeb)(url,{signal,method,kind,type,headers:kind==='api'?passed(request.headers()):{}})
          .catch(error=>{ if (data) seen.bad.set(url,'page'); throw error })
        const {status=200,body,contentType} = response
        const headers = {...response.headers,'content-type':contentType,'cache-control':'no-store','x-content-type-options':'nosniff'}
        if (kind==='api') {
          if (data) {
            if (status===401 && example.role!=='public') seen.bad.set(url,'expired')
            else if (status>=400) seen.bad.set(url,'refused')
            else seen.bad.delete(url)
            if (status>=200 && status<300) seen.api = true
          }
          Object.assign(headers,{'access-control-allow-origin':origin,'access-control-allow-credentials':'true'})
          if (contentType.includes('json') && body.length) {
            try { seen.answers.set(new URL(url).pathname,JSON.parse(body)) } catch { /* shown to the page as it is */ }
          }
        }
        await route.fulfill({status,headers,body})
      } catch { await route.abort().catch(()=>{}) } finally { seen.open.delete(read) }
    })
    const settle = ()=>page.waitForLoadState('networkidle',{timeout:8000}).catch(()=>{})
    const wait = {timeout:8000}
    for (const step of example.steps) {
      signal.throwIfAborted()
      code = step.do==='open' ? 'page' : 'element'
      seen.acting = !['open','wait','scroll'].includes(step.do)
      if (step.do==='open') {
        const response = await page.goto(origin+step.path,{waitUntil:'domcontentloaded',timeout:30000})
        need(response?.status()===200,'page')
      } else if (step.do==='press') await page.keyboard.press(step.key)
      else if (step.do==='scroll') await page.mouse.wheel(0,step.px)
      else {
        const item = find(page,step.at)
        if (step.do==='click') await item.click(wait)
        else if (step.do==='fill') await item.fill(step.text,wait)
        else if (step.do==='select') await item.selectOption({label:step.value},wait).catch(()=>item.selectOption(step.value,wait))
        else await item.waitFor(wait)
      }
      await settle()
    }
    // Right counts once it has held for a second. Wrong has to last, since the page may still be filling in.
    code = 'answer'
    let status = null, held = 0
    // While a read is under way the page may still change, so nothing counts yet.
    for (let i=0; i<(seen.open.size?36:18) && !(status==='fixed' && held>=3); i++) {
      const now = seen.open.size ? null : await sample(page,example.expect,seen.answers).catch(()=>null)
      held = now===status ? held+1 : 1
      status = now
      await delay(500,null,{signal})
    }
    need(!seen.wrote,'write')
    need(!bad('expired'),'expired')
    need(!bad('page') && !seen.open.size,'page')
    // The fault itself may be a refused read, so that one only speaks against a good result.
    need(status!=='fixed' || !bad('refused'),'refused')
    need(status && held>=3 && page.url().startsWith(origin+'/') && (!opts.requireApi || seen.api),'answer')
    if (example.expect.at) await find(page,example.expect.at).first().scrollIntoViewIfNeeded({timeout:2000}).catch(()=>{})
    return {status,png:await page.screenshot({animations:'disabled',timeout:10000})}
  } catch (error) {
    if (why[error.code]) code = error.code
    return unsure(why[seen.wrote ? 'write' : bad('expired') || code])
  } finally { signal.removeEventListener('abort',close); await close() }
}

function localRead(socketPath,url,{signal,headers,method}) {
  return new Promise((resolve,reject)=>{
    const {pathname,search} = new URL(url)
    const req = request({socketPath,path:pathname+search,method,headers,signal,timeout:10000},res=>{
      const chunks = []
      let size = 0
      res.on('data',buf=>{ if ((size+=buf.length)>16<<20) res.destroy(new Error()); else chunks.push(buf) })
      res.on('error',reject).on('end',()=>resolve({status:res.statusCode,body:Buffer.concat(chunks),
        contentType:res.headers['content-type'] || 'text/plain'}))
    })
    req.on('error',reject).on('timeout',()=>req.destroy(new Error())).end()
  })
}

export async function observe(dir,example,stage,ctx) {
  const {job,work,signal} = ctx
  const api = join(work,'api')
  let server
  try {
    if (job.scope.be) {
      mkdirSync(api,{mode:0o700})
      server = spawn(join(HERE,'nexora-agent.sh'),['--serve',join(dir,'be')],{stdio:'ignore',env:{PATH:'/usr/bin:/bin'},signal})
      server.on('error',()=>{})
      for (let i=0;i<120 && !existsSync(join(api,'ready'));i++) {
        if (server.exitCode!==null) return unsure(why.fixture)
        await delay(250,null,{signal})
      }
      if (!existsSync(join(api,'ready'))) return unsure(why.fixture)
    }
    const get = async (url,options)=>{
      if (options.kind==='api' && server) return localRead(join(api,'read.sock'),url,options)
      if (options.kind!=='site' || !job.scope.fe) return loadWeb(url,options)
      const file = join(dir,'fe/dist',options.type==='document'?'index.html':new URL(url).pathname)
      if (!existsSync(file)) return {status:404,body:Buffer.alloc(0),contentType:'text/plain'}
      need(realpathSync(file)===file && lstatSync(file).isFile() && lstatSync(file).size<=16<<20)
      return {body:readFileSync(file),contentType:types[extname(file)] || 'application/octet-stream'}
    }
    return await inspect('staging',example,{get,signal,requireApi:!!job.scope.be})
  } finally {
    server?.kill('SIGKILL')
    rmSync(api,{recursive:true,force:true})
  }
}

export async function live(ctx,model,evidence,probe=inspect) {
  const {deps,job,work} = ctx
  const raw = read(join(deps.root,'issue-'+job.number+'.json'),131072)
  const report = JSON.parse(raw)
  need(sha(raw)===job.report_revision && report.number===job.number && report.state==='review-ready'
    && new RegExp('^'+job.number+'-fix-[a-f0-9]{16}$').test(report.job),'revision')
  const file = join(deps.jobs,report.job+'.case')
  if (!existsSync(file)) return {result:unsure('Lỗi này không kiểm được trên trang, bạn cần tự kiểm.')}
  const example = ctx.example = JSON.parse(read(file))
  need(validCase(example),'case')
  const observed = await probe(job.live.env,example,{signal:ctx.signal,requireApi:!!job.scope.be})
  if (!observed.png || !['fixed','still'].includes(observed.status)) return {result:unsure(observed.note)}
  const dir = join(work,'agent')
  mkdirSync(dir,{recursive:true})
  save(join(dir,'live.png'),observed.png)
  const result = await model(dir,'live',ctx)
  if (!exact(result,'status note') || result.status!==observed.status || !line(result.note,400) || secret(result.note)) {
    return {result:unsure('Ảnh chụp và phép kiểm không khớp nhau.')}
  }
  return {result,evidence:{'live.png':evidence(ctx,'live.png',observed,result.status)}}
}
