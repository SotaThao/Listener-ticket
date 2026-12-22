import { chromium, request } from 'playwright'
import { existsSync, lstatSync, readFileSync } from 'node:fs'
import { createServer, connect } from 'node:net'
import { hostname, networkInterfaces } from 'node:os'
import { serve, mimes } from './editor.mjs'
import { advance, submit, upload, git, s3, safe, hex, must } from './boundary.mjs'

process.umask(0o077)
const [role,kind,num,repo,id,actor,pinsJSON] = process.argv.slice(2)
const home=git+'/'+repo, base=home+'/issues/'
const cdn=new Set([s3,'https://objects.githubusercontent.com','https://private-user-images.githubusercontent.com','https://user-images.githubusercontent.com'])
const statics=new Set([...cdn,'https://github.githubassets.com','https://avatars.githubusercontent.com'])
const proxy={server:'http://127.0.0.1:17893'}, opts={maxRedirects:0,maxRetries:0,timeout:30000}
const reader=role==='reader', issue=kind==='issue'?null:Number(num)
const browsers=[], sessions=new Set(), mounts=()=>readFileSync('/proc/self/mountinfo','utf8').split('\n').map(x=>x.split(' '))
const ro=p=>{const m=mounts().filter(x=>x[4]===p);must(m.length===1 && m[0][5].split(',').includes('ro'))}
let relay, anonymous, writer, pins, plan, formURL, draft, active, failed=false

function state(role) {
  const path='/auth/'+role+'.json', st=lstatSync(path)
  ro(path)
  must(st.isFile() && st.nlink===1 && st.uid===process.getuid() && (st.mode&0o777)===0o600 && st.size<=2**20)
  const data=JSON.parse(readFileSync(path,'utf8'))
  const cookies=data.cookies.filter(c=>['github.com','.github.com'].includes(c.domain))
  const auth=cookies.filter(c=>c.name==='user_session')
  must(auth.length===1 && auth[0].value && !sessions.has(auth[0].value))
  sessions.add(auth[0].value)
  return {cookies,origins:[]}
}

// Share the proxy tunnel budget across both browsers during hydration.
const pending=[]
let inflight=0
async function intercept(route,writable) {
  if (inflight>=5) await new Promise(resolve=>pending.push(resolve))
  inflight++
  try { return await dispatchRoute(route,writable) }
  finally { inflight--;pending.shift()?.() }
}
async function dispatchRoute(route,writable) {
  const r=route.request()
  let res, mutating=false
  try {
    const u=new URL(r.url()), read=['GET','HEAD'].includes(r.method())
    must(safe(u) && !r.redirectedFrom())
    if(read) {
      const asset=u.origin===git && !u.search && /^\/user-attachments\/(?:assets\/[a-f0-9-]{36}|files\/[1-9]\d*\/[\w.-]+)$/.test(u.pathname)
      const detail=u.href.startsWith(base) && /^[1-9]\d*$/.test(u.href.slice(base.length)) && (!issue || u.href===base+issue)
      must(u.href===home || u.href===formURL || detail || (!r.isNavigationRequest() && (asset || statics.has(u.origin) ||
        (u.origin===git && ['/_ghui/issues','/_graphql'].includes(u.pathname)))))
      res=await route.fetch({...opts,headers:{...r.headers(),connection:'close'}})
      if(res.status()>=300 && res.status()<400) {
        must(asset && r.method()==='GET')
        let next=u
        for(let i=0;i<4 && [301,302,303,307,308].includes(res.status());i++) {
          const loc=res.headers().location
          must(loc)
          next=new URL(loc,next)
          must(safe(next) && cdn.has(next.origin))
          await res.dispose()
          res=await anonymous.get(next.href,opts)
        }
        must(res.status()===200)
        const body=await res.body()
        must(body.length && body.length<=10485760)
        return await route.fulfill({status:200,body,headers:{'content-type':res.headers()['content-type']||'application/octet-stream','x-content-type-options':'nosniff','cache-control':'no-store'}})
      }
      must(res.status()<300 || res.status()>=400)
    } else {
      const a=active
      must(writable && a && !failed && !['busy','done'].includes(a.step))
      must(u.origin===git || u.origin===s3)
      if(u.href===base+'semantically_similar' || u.href===git+'/_private/browser/stats') return await route.abort()
      mutating=true
      const step=a.step
      a.step='busy'
      must(!reader && r.frame()===writer.mainFrame() && writer.url()===formURL && r.headers().origin===git)
      must(!Object.keys(r.headers()).some(k=>/method-override|^authorization$/i.test(k)))
      if(step==='submit') {
        must(kind!=='upload')
        submit(r,u,{plan,draft,pins})
      }
      else await upload(r,u,a,step,id,mimes)
      must(active===a && !failed && Date.now()<plan.deadline*1000)
      res=await route.fetch(opts)
      must(active===a)
      advance(a,step,res.status(),step==='policy'?await res.json():null)
    }
    await route.fulfill({response:res})
  } catch {
    if(mutating) failed=true
    await route.abort('blockedbyclient').catch(()=>{})
  } finally {if(res)await res.dispose().catch(()=>{})}
}

function authorizeGd2(q) {
  must(/^[1-9][0-9]*$/.test(String(q.issue)))
  if(q.repo_id===1411467012 || q.repo.toLowerCase()==='personalprojectjob/telegram-agent') {
    must(q.repo==='PersonalProjectJob/telegram-agent' && q.repo_id===1411467012 && q.actor==='SotaThao')
    return
  }
  // Only a separately provisioned, read-only project kit can authorize text.
  // The request and the model cannot choose this file or its contents.
  const path='/kit/project-gd2.json', st=lstatSync(path)
  // Both files are pinned to root on the host. In the bwrap user namespace
  // host root can be unmapped, so compare their sandbox identities.
  must(st.isFile() && st.uid===lstatSync('/kit/live.mjs').uid && st.uid!==process.getuid() &&
    st.nlink===1 && !(st.mode & 0o022) && st.size>0 && st.size<=4096)
  const grant=JSON.parse(readFileSync(path,'utf8'))
  must(Object.keys(grant).sort().join(',')==='actor,repo,repo_id' &&
    grant.repo===q.repo && grant.repo_id===q.repo_id && grant.actor===q.actor)
  must(['read','save'].includes(q.mode) && ['bug','task','feedback'].includes(q.text_intent) &&
    !Object.hasOwn(q,'observation_intent') && Array.isArray(q.files) && q.files.length===0)
}

async function guard(q,run) {
  try {
    must(!failed && (!reader || q.op==='observe'))
    if(kind==='gd2'){
      must(['open','attach','finish','fill','press'].includes(q.op))
      if(q.op==='attach') must(plan?.mode==='attach' && q.ext==='png')
      if(q.op==='press') must(plan?.mode==='save' && draft?.body)
      if(q.op==='open') authorizeGd2(q)
    }
    if(kind==='upload') must(['open','inspect','attach','finish'].includes(q.op))
    if(['open','observe'].includes(q.op)) {
      must(!plan && q.op===(reader?'observe':'open') && q.rehearsal===false && q.visibility==='private')
      must(q.kind===kind && q.issue===issue && q.repo===repo && q.repo_id===Number(id) && q.actor===actor)
      must(typeof q.marker==='string' && /^<!-- *[A-Za-z0-9_][A-Za-z0-9_.:/= -]{0,255}-->$/.test(q.marker))
      plan=q
      formURL=base+(issue??'new?labels='+encodeURIComponent(q.labels.join(',')))
    }
    if(q.op==='attach') active={step:'policy',ext:q.ext,bytes:Buffer.from(q.data,'base64')}
    if(q.op==='press') active={step:'submit'}
    const result=await run()
    must(!failed && (!active || active.step==='done'))
    if(q.op==='fill') draft={title:q.title,body:q.body}
    return result
  } catch {failed=true;throw Error()} finally {active=null}
}
async function page(write) {
  const browser=await chromium.launch({headless:true,proxy})
  browsers.push(browser)
  const storageState=write && reader?undefined:state(write?'writer':'qa')
  const ctx=await browser.newContext({storageState,acceptDownloads:false,serviceWorkers:'block',locale:'en-US'})
  if(!write) await ctx.grantPermissions(['clipboard-read','clipboard-write'],{origin:git})
  await ctx.routeWebSocket(/.*/,ws=>ws.close())
  await ctx.route('**/*',route=>intercept(route,write && !reader))
  return ctx.newPage()
}
try {
  must(hostname()==='gw-01' && process.getuid()>0 && Object.keys(networkInterfaces()).every(x=>x==='lo'))
  must(process.argv.length===9 && ['writer','reader'].includes(role) && ['issue','append','upload','gd2'].includes(kind))
  must(!['gd2','upload'].includes(kind) || !reader)
  must(/^[\w-]+\/[\w.-]+$/.test(repo) && !['.','..'].includes(repo.split('/')[1]) && /^[a-zA-Z0-9-]{1,39}$/.test(actor))
  must(/^[1-9]\d*$/.test(id) && Number.isSafeInteger(Number(id)) && (issue===null?num==='0':/^[1-9]\d*$/.test(num) && Number.isSafeInteger(issue)))
  pins=JSON.parse(pinsJSON)
  must(reader?!existsSync('/auth/writer.json'):['gd2','upload'].includes(kind)?JSON.stringify(pins)==='{}':hex(pins[kind]))
  ro('/kit')
  must(lstatSync('/proxy.sock').isSocket())
  relay=createServer(c=>{const p=connect('/proxy.sock');c.on('error',()=>p.destroy());p.on('error',()=>c.destroy());c.pipe(p).pipe(c)})
  await new Promise((ok,no)=>relay.once('error',no).listen(17893,'127.0.0.1',ok))
  anonymous=await request.newContext({proxy})
  writer=await page(true)
  await serve(writer,await page(false),{guard})
} catch {process.exitCode=1} finally {
  active=null
  await Promise.allSettled(browsers.map(b=>b.close()))
  await anonymous?.dispose().catch(()=>{})
  relay?.close()
}
