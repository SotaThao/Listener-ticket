// The model never gets a browser handle, session file, URL, script or HTTP tool.
// Chromium has no network namespace route. Only the host can fulfill a permitted request.
import { spawn } from 'node:child_process'
import { existsSync, lstatSync, mkdirSync, readFileSync, realpathSync, rmSync } from 'node:fs'
import { request } from 'node:http'
import { createRequire } from 'node:module'
import { dirname, extname, join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { exact, need, read, REPOS, save, secret, sha } from './nexora.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const pages = {public:['/','/login','/forgot-password'],owner:['/dashboard'],staff:['/staff']}
const types = {'.js':'application/javascript','.css':'text/css','.png':'image/png','.jpg':'image/jpeg',
  '.jpeg':'image/jpeg','.svg':'image/svg+xml','.webp':'image/webp','.woff2':'font/woff2','.ico':'image/x-icon'}
const assets = /^\/assets\/(?:[a-zA-Z0-9_-]+\/)*[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:js|css|png|jpe?g|webp|svg|woff2|ico)$/
// Reviewed anonymous lookup. Both userprofile/me and verified-status can persist changes even on GET.
const lookup = '/api/v1/Countries/lookup'
const unsure = () => ({status:'unsure',note:'Thiếu bằng chứng kiểm tra an toàn.'})

export function sessionPath(env,role) {
  need(['staging','master'].includes(env) && Object.hasOwn(pages,role),'role')
  return role==='public' ? null : '/run/tg-gd2/'+(env==='master'?'native':'staging')+'-'+role+'.json'
}

export function allowedRequest({url,method,type},env,example) {
  if (method!=='GET' || !['master','staging'].includes(env) || !pages[example.role]?.includes(example.page)) return false
  const origin = REPOS.fe[env]
  if (type==='document') return url===origin+example.page
  if (type==='fetch' || type==='xhr') return url===REPOS.be[env]+lookup
  return ['script','stylesheet','image','font'].includes(type) && url.startsWith(origin) && assets.test(url.slice(origin.length))
}

function storage(env,role) {
  const file = sessionPath(env,role)
  if (!file) return undefined
  need(!(lstatSync(file).mode & 0o077),'role')
  const state = JSON.parse(read(file,1<<20))
  const records = state.origins.filter(r=>r.origin===REPOS.fe[env])
  need(records.length===1,'role')
  const entries = records[0].localStorage.filter(v=>v.name==='nexora_auth_tokens')
  need(entries.length===1,'role')
  const tokens = JSON.parse(entries[0].value)
  const claims = JSON.parse(Buffer.from(tokens.accessToken.split('.')[1],'base64url'))
  need(claims.exp>Date.now()/1000+600 && String(claims.activeRole || claims.role).toLowerCase()===role,'role')
  return {cookies:[],origins:[{origin:records[0].origin,localStorage:entries}]}
}

async function loadWeb(url,signal) {
  const response = await fetch(url,{method:'GET',redirect:'error',credentials:'omit',
    signal:AbortSignal.any([signal,AbortSignal.timeout(15000)])})
  need(response.status===200)
  const chunks = []
  let bytes = 0
  for await (const chunk of response.body) {
    bytes += chunk.length
    need(bytes<=16<<20)
    chunks.push(chunk)
  }
  return {body:Buffer.concat(chunks),contentType:response.headers.get('content-type')}
}

function launch() {
  const {chromium} = createRequire(import.meta.url)('/opt/agentfleet/gd2/node_modules/playwright')
  return chromium.launch({executablePath:join(HERE,'nexora-browser.sh'),args:[
    '--disable-background-networking','--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND',
    '--force-webrtc-ip-handling-policy=disable_non_proxied_udp']})
}

export async function inspect(env,example,plan,opts={}) {
  let browser, blocked = false, documents = 0, apiRead = false
  const signal = opts.signal || AbortSignal.timeout(60000)
  const close = ()=>browser?.close().catch(()=>{})
  try {
    const {role,page:path,selector,wrong,expected,scroll} = example
    need(exact(example,'role page selector wrong expected scroll') && pages[role].includes(path)
      && /^(?:h[1-6]|label|button|p|#[A-Za-z][a-zA-Z0-9_-]{0,63})$/.test(selector)
      && Number.isInteger(scroll) && scroll>=0 && scroll<=5000 && wrong!==expected
      && [expected,wrong].every(s=>typeof s==='string' && !!s.trim() && s.length<=120 && !secret(s)
        && !/[@<>]|https?:|[0-9]{5}|[\p{Cc}\p{Cf}]/u.test(s))
      && plan.checks.some(s=>s.includes(path) && s.includes(expected)),'case')
    const storageState = storage(env,role)
    signal.throwIfAborted()
    browser = await (opts.launch || launch)()
    signal.addEventListener('abort',close,{once:true})
    const context = await browser.newContext({storageState,serviceWorkers:'block',acceptDownloads:false,
      permissions:[],viewport:{width:1280,height:800},deviceScaleFactor:1})
    const page = await context.newPage()
    context.on('page',other=>{ blocked=true; void other.close() })
    page.on('download',download=>{ blocked=true; void download.cancel() })
    page.on('filechooser',()=>{blocked=true})
    await context.routeWebSocket('**/*',socket=>{ blocked=true; void socket.close() })
    await context.route('**/*',async route=>{
      try {
        const request = route.request()
        const type = request.resourceType(), url = request.url()
        need(allowedRequest({url,method:request.method(),type},env,example)
          && !request.redirectedFrom() && request.frame()===page.mainFrame() && !request.postData())
        if (type==='document') need(++documents===1)
        const response = await (opts.get || loadWeb)(url,signal)
        need(response.contentType && (type!=='document' || response.contentType.startsWith('text/html')))
        const headers = {'cache-control':'no-store','x-content-type-options':'nosniff'}
        if (url===REPOS.be[env]+lookup) {
          need(response.contentType.startsWith('application/json'))
          apiRead = true
          headers['access-control-allow-origin'] = REPOS.fe[env]
        }
        await route.fulfill({...response,headers,status:200})
      } catch { blocked=true; await route.abort().catch(()=>{}) }
    })
    const target = REPOS.fe[env]+path
    await page.goto(target,{waitUntil:'networkidle',timeout:30000})
    if (scroll) await page.mouse.wheel(0,scroll)
    const item = page.locator(selector)
    need(await item.count()===1 && await item.isVisible() && !await item.locator('*').count())
    const text = (await item.innerText({timeout:3000})).trim()
    need(text===wrong || text===expected)
    // Keep only the checked label. Never send the model an account, form or full dashboard.
    const png = await item.screenshot({animations:'disabled',timeout:5000,
      style:'*{background-image:none!important} *::before,*::after{content:none!important}'})
    need(!blocked && page.url()===target && documents===1 && (!opts.requireApi || apiRead)
      && (await item.innerText({timeout:3000})).trim()===text)
    return {status:text===wrong?'still':'fixed',png}
  } catch { return unsure() }
  finally { signal.removeEventListener('abort',close); await close() }
}

function localRead(socketPath,signal) {
  return new Promise((resolve,reject)=>{
    const req = request({socketPath,path:lookup,method:'GET',signal,timeout:5000},res=>{
      const chunks = []
      let size = 0
      res.on('data',buf=>{ if ((size+=buf.length)>1<<20) res.destroy(new Error()); else chunks.push(buf) })
      res.on('error',reject).on('end',()=>res.statusCode===200
        ? resolve({body:Buffer.concat(chunks),contentType:res.headers['content-type']}) : reject(new Error()))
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
        need(server.exitCode===null,'fixture','Không thể tái hiện tại máy')
        await delay(250,null,{signal})
      }
      need(read(join(api,'ready'))==='ok','fixture')
    }
    const get = async url=>{
      if (url===REPOS.be.staging+lookup) return server ? localRead(join(api,'read.sock'),signal) : loadWeb(url,signal)
      if (!job.scope.fe) return loadWeb(url,signal)
      const path = new URL(url).pathname
      const file = join(dir,'fe/dist',path===example.page?'index.html':path)
      need(realpathSync(file)===file && lstatSync(file).isFile() && lstatSync(file).size<=16<<20)
      return {body:readFileSync(file),contentType:path===example.page?'text/html':types[extname(file)]}
    }
    return await inspect('staging',example,job.plan,{get,signal,requireApi:!!job.scope.be})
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
  const example = ctx.example = JSON.parse(read(join(deps.jobs,report.job+'.case')))
  need(example.page===report.agent.page,'case')
  const observed = await probe(job.live.env,example,job.plan,{signal:ctx.signal,requireApi:!!job.scope.be})
  if (!observed.png || !['fixed','still'].includes(observed.status)) return {result:unsure()}
  const dir = join(work,'agent')
  mkdirSync(dir,{recursive:true})
  save(join(dir,'live.png'),observed.png)
  const result = await model(dir,'live',ctx)
  if (!exact(result,'status note') || result.status!==observed.status || typeof result.note!=='string'
      || !result.note.trim() || result.note.length>400 || secret(result.note)) return {result:unsure()}
  return {result,evidence:{'live.png':evidence(ctx,'live.png',observed,result.status)}}
}
