import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { REPOS, save, sha } from '../nexora.mjs'
import { inspect, live, permitted, sessionPath, validCase } from '../nexora-browser.mjs'

const open = {do:'open',path:'/dashboard'}
const heading = {what:'text',at:{role:'heading'},right:'Mới',wrong:'Cũ'}
const example = {role:'public',steps:[open],expect:heading}
const web = REPOS.fe.master, api = REPOS.be.master

test('only reading reaches the site, its API and fixed picture hosts of one environment',()=>{
  const may = (url,type='fetch',method='GET') => permitted({url,method,type},'master')
  assert.equal(may(web+'/staff/calendar?day=1','document'),'site')
  assert.equal(may(web+'/assets/Login-48shP.js','script'),'site')
  assert.equal(may(api+'/api/v1/userprofile/me'),'api')
  assert.equal(may(api+'/files/1.png','image','HEAD'),'api')
  assert.equal(may('https://fonts.gstatic.com/x.woff2','font'),'asset')
  for (const method of ['POST','PUT','DELETE','PATCH','OPTIONS','CONNECT']) assert.equal(may(api+'/x','fetch',method),null)
  for (const [url,type] of [[REPOS.fe.staging+'/login','document'],[REPOS.be.staging+'/x','fetch'],['https://other.invalid/','image'],
    ['http://nexoratouch.com/','document'],['https://x@nexoratouch.com/','document'],['https://nexoratouch.com:444/','document'],
    ['https://fonts.gstatic.com/x','fetch'],['https://fonts.gstatic.com/x','script'],[api+'/x','document'],[web+'/x','ping'],['no','image']]) {
    assert.equal(may(url,type),null,url)
  }
})

test('credentials belong to exactly one role and environment',()=>{
  assert.equal(sessionPath('master','owner'),'/run/tg-gd2/native-owner.json')
  assert.equal(sessionPath('staging','staff'),'/run/tg-gd2/staging-staff.json')
  assert.equal(sessionPath('staging','public'),null)
  assert.throws(()=>sessionPath('dev','owner'))
  assert.throws(()=>sessionPath('master','../owner'))
})

test('a case is a short list of known steps and one result that can be told from the wrong one',()=>{
  const at = {css:'.item > [data-id="1"]'}, anchor = {testid:'list'}
  const good = [heading,{...heading,at:{role:'button',name:'Lưu',nth:2}},{what:'text',anchor,right:null,wrong:'Lỗi'},
    {what:'text',at:{label:'Tên'},right:'A',wrong:null},{what:'visible',at,anchor,right:false,wrong:true},
    {what:'count',at,right:3,wrong:2},{what:'count',at,anchor,right:0,wrong:null},
    {what:'attribute',at,name:'aria-label',right:'A',wrong:''},{what:'json',path:'/api/v1/x',name:'data.items.0.price',right:5,wrong:null}]
  for (const expect of good) assert.equal(validCase({...example,expect}),true,JSON.stringify(expect))
  for (const expect of [{...heading,right:'Cũ'},{...heading,right:null,wrong:null},{...heading,extra:1},{...heading,at:undefined,wrong:null},
    {what:'visible',at,right:false,wrong:true},{what:'visible',at,anchor,right:true,wrong:null},{what:'count',at,right:0,wrong:1},
    {what:'count',at:{...at,nth:1},right:3,wrong:2},{what:'json',path:'//x',name:'a',right:1,wrong:2},
    {what:'json',path:'/x',name:'a.b()',right:1,wrong:2},{what:'script',right:1,wrong:2},null]) {
    assert.equal(validCase({...example,expect}),false,JSON.stringify(expect))
  }
  const all = [open,{do:'click',at},{do:'fill',at,text:'a'},{do:'select',at,value:'1'},{do:'press',key:'Enter'},{do:'scroll',px:-50},{do:'wait',at}]
  assert.equal(validCase({...example,steps:all}),true)
  for (const list of [[],[all[1]],[...Array(16)].map(()=>open),[open,{do:'eval',text:'1'}],[open,{do:'press',key:'Control+S'}],
    [open,{do:'click',at:{css:'a >> xpath=//b'}}],[open,{do:'click',at:{css:'a',text:'b'}}],[open,{do:'click',at,force:true}]]) {
    assert.equal(validCase({...example,steps:list}),false,JSON.stringify(list).slice(0,90))
  }
  for (const path of ['//evil.invalid','https://evil.invalid','/a/../b','/%2e%2e/b','/a\\b','/a#b','a','/a b','/..']) {
    assert.equal(validCase({...example,steps:[{do:'open',path}]}),false,path)
  }
  assert.equal(validCase({...example,role:'admin'}),false)
  assert.equal(validCase({...example,steps:[open,{do:'fill',at,text:'ghp_'+'x'.repeat(30)}]}),false)
})

test('Chromium follows the steps, reads with the session and never writes', {skip: !process.env.TG_TRIAGE_TEST_HEADLESS,concurrency:true},async t=>{
  const {chromium} = createRequire(import.meta.url)('/opt/agentfleet/gd2/node_modules/playwright')
  // One Chromium, one context for each look: an unclear page is watched for nine seconds, so six run side by side.
  const chrome = await chromium.launch({executablePath:process.env.TG_TRIAGE_TEST_HEADLESS})
  t.after(()=>chrome.close())
  const launch = async ()=>{
    let context
    return {newContext:async options=>context=await chrome.newContext(options),close:async ()=>context?.close()}
  }
  const each = (items,check) => Promise.all(items.map(check))
  let free = 6
  const waiting = []
  const run = async (...args) => {
    if (free) free--; else await new Promise(go=>waiting.push(go))
    try { return await look(...args) } finally { if (waiting.length) waiting.shift()(); else free++ }
  }
  const look = async (body,changes={},{status=200,role='owner',requireApi,wait}={}) => {
    const reads = []
    const codes = [status].flat()
    const answer = await inspect('master',{...example,role,...changes},{launch,requireApi,
      storage:()=>({cookies:[],origins:[{origin:web,localStorage:[{name:'nexora_auth_tokens',value:'"t"'}]}]}),
      get:async (url,{method,kind,headers})=>{
        reads.push([method,kind,url,headers])
        const status = kind==='api' && codes.length>1 ? codes.shift() : codes[0]
        if (kind==='api' && !status) throw new Error('lost')
        if (kind==='api' && wait) await new Promise(go=>setTimeout(go,wait))
        return kind==='api' ? {status,contentType:'application/json',body:Buffer.from('{"data":{"items":[{"name":"Mới","price":5}]}}')}
          : {contentType:'text/html; charset=utf-8',body:'<html><body>'+body+'</body></html>'}
      }})
    return {...answer,reads}
  }
  const call = (method='GET',path='/api/v1/x') => `fetch("${api}${path}",{method:"${method}",headers:{authorization:"Bearer "+localStorage.nexora_auth_tokens,"x-business-location":"7","x-http-method-override":"DELETE"}})`
  const fill = call()+'.then(r=>r.json()).then(d=>{document.querySelector("h1").textContent=d.data.items[0].name})'
  const button = [open,{do:'click',at:{role:'button'}}]
  const cases = {
    'reads from the API with the session':async ()=>{
      const seen = await run('<h1>…</h1><script>'+fill+'</script>')
      assert.equal(seen.status,'fixed')
      assert.ok(seen.png.length>1000)
      const [,,url,headers] = seen.reads.find(([,kind])=>kind==='api')
      assert.equal(url,api+'/api/v1/x')
      assert.equal(headers.authorization,'Bearer "t"')
      assert.equal(headers['x-business-location'],'7')
      assert.equal(headers['x-http-method-override'],undefined)
    },
    'a wrong result has to last':async ()=>{
      await each([['','still'],['<script>setTimeout(()=>{document.querySelector("h1").textContent="Mới"},3000)</script>','fixed']],
        async ([script,status])=>assert.equal((await run('<h1>Cũ</h1>'+script)).status,status))
    },
    'neither result, no element or two of them is not a verdict':async ()=>{
      await each(['<h1>Khác</h1>','<p>Mới</p>','<h1>Mới</h1><h1>Mới</h1>'],async page=>assert.equal((await run(page)).status,'unsure',page))
    },
    'steps lead to the place of the fault':async ()=>{
      const page = '<input aria-label="Tên"><select aria-label="Ngày"><option>Một</option><option>Hai</option></select><button onclick="'
        +'document.querySelector(\'h1\').textContent=document.querySelector(\'input\').value+document.querySelector(\'select\').value">Xem</button><h1></h1>'
      const steps = [open,{do:'fill',at:{label:'Tên'},text:'Mới '},{do:'select',at:{label:'Ngày'},value:'Hai'},{do:'click',at:{role:'button',name:'Xem'}}]
      assert.equal((await run(page,{steps,expect:{...heading,right:'Mới Hai'}})).status,'fixed')
      const lost = await run(page,{steps:[open,{do:'click',at:{text:'Không có'}}]})
      assert.deepEqual([lost.status,lost.note],['unsure','Không thấy phần tử cần kiểm.'])
    },
    'counts, attributes, hidden parts and API values':async ()=>{
      const page = '<h1 title="A">x</h1><ul><li>1</li><li>2</li></ul><p hidden>Lỗi</p><script>'+call()+'.then(r=>r.text())</script>'
      const anchor = {css:'ul'}
      await each([[{what:'count',at:{css:'li'},right:3,wrong:2},'still'],[{what:'attribute',at:{css:'h1'},name:'title',right:'A',wrong:null},'fixed'],
        [{what:'visible',at:{css:'p'},anchor,right:false,wrong:true},'fixed'],[{what:'visible',at:{css:'p'},anchor:{css:'ol'},right:false,wrong:true},'unsure'],
        [{what:'text',anchor,right:null,wrong:'Lỗi'},'fixed'],[{what:'json',path:'/api/v1/x',name:'data.items.0.price',right:6,wrong:5},'still'],
        [{what:'json',path:'/api/v1/y',name:'data',right:1,wrong:2},'unsure']],
      async ([expect,status])=>assert.equal((await run(page,{expect})).status,status,JSON.stringify(expect)))
    },
    'a write while the page loads is stopped and tells nothing':async ()=>{
      const seen = await run('<h1>Mới</h1><script>'+call('POST','/api/v1/seen')+'.catch(()=>{})</script>')
      assert.equal(seen.status,'fixed')
      assert.ok(seen.reads.every(([method])=>method==='GET'))
    },
    'a step that needs a write gives no verdict':async ()=>{
      const act = write => `<h1>Mới</h1><button onclick='${write}'>Lưu</button>`
      const seen = await run(act(call('POST')+'.catch(()=>{})'),{steps:button})
      assert.deepEqual([seen.status,seen.note],['unsure','Phải ghi dữ liệu thật mới kiểm được.'])
      assert.ok(seen.reads.every(([,kind])=>kind==='site'))
      assert.equal((await run(act('fetch("https://stats.invalid/",{method:"POST"}).catch(()=>{})'),{steps:button})).status,'fixed')
    },
    'an expired session is said so':async ()=>{
      const seen = await run('<h1>Cũ</h1><script>'+call()+'.then(r=>r.text())</script>',{},{status:401})
      assert.deepEqual([seen.status,seen.note],['unsure','Phiên đăng nhập đã hết hạn.'])
    },
    'a page that did not get its data proves nothing, even when it shows no fault':async ()=>{
      const page = '<main>Đơn hàng</main><script>'+call()+'.then(r=>r.text()).catch(()=>{})</script>'
      const none = {expect:{what:'count',at:{css:'li'},anchor:{css:'main'},right:0,wrong:2}}
      await each([[401,'unsure',/hết hạn/],[0,'unsure',/Không mở được/],[500,'unsure',/từ chối hoặc lỗi/],[403,'unsure',/từ chối hoặc lỗi/],[200,'fixed']],
        async ([status,verdict,note])=>{
          const seen = await run(page,none,{status,requireApi:true})
          assert.equal(seen.status,verdict,String(status))
          if (note) assert.match(seen.note,note)
        })
      assert.equal((await run('<h1>Mới</h1>',{},{requireApi:true})).status,'unsure')
      assert.equal((await run(page,none,{status:404,requireApi:true})).status,'unsure')
    },
    'one good read does not cover another that failed or is still under way':async ()=>{
      const page = '<main>Đơn hàng</main><script>'+call()+'.then(()=>'+call('GET','/api/v1/orders')+').then(r=>{if(r.ok)document.body.append(document.createElement("li"))})</script>'
      const none = {expect:{what:'count',at:{css:'li'},anchor:{css:'main'},right:0,wrong:1}}
      await each([429,404,500],async code=>assert.equal((await run(page,none,{status:[200,code],requireApi:true})).status,'unsure',String(code)))
      assert.equal((await run(page,none,{requireApi:true,wait:5500})).status,'still')
    },
    'a read that works the second time counts, and a refused read may be the fault':async ()=>{
      const twice = '<h1>Mới</h1><script>'+call()+'.then(()=>'+call()+')</script>'
      assert.equal((await run(twice,{},{status:[500,200],requireApi:true})).status,'fixed')
      assert.equal((await run('<h1>Cũ</h1><script>'+call()+'</script>',{},{status:500})).status,'still')
    },
    'leaving the site, frames, sockets and new windows go nowhere':async ()=>{
      await each(['location.replace("https://other.invalid/")','new WebSocket("wss://other.invalid/")','window.open("https://other.invalid/")',
        'document.body.append(Object.assign(document.createElement("iframe"),{src:"https://nexoratouch.com/pay"}))',
        'new Image().src="https://other.invalid/?"+localStorage.nexora_auth_tokens'],async attack=>{
        const seen = await run('<h1>Mới</h1><script>'+attack+'</script>')
        assert.deepEqual(seen.reads.map(r=>r[2]),[web+'/dashboard'],attack)
      })
    },
  }
  await Promise.all(Object.entries(cases).map(([name,body])=>t.test(name,body)))
})

test('without a session the note says so',async ()=>{
  const seen = await inspect('staging',{...example,role:'owner'},{launch:()=>assert.fail('opened')})
  assert.deepEqual(seen,{status:'unsure',note:'Chưa có phiên đăng nhập cho vai này.'})
})

test('a live verdict needs the exact approved case, a fresh capture and agreement with the model',async t=>{
  const root = mkdtempSync(join(tmpdir(),'nx-browser-'))
  t.after(()=>rmSync(root,{recursive:true,force:true}))
  const job = '5-fix-'+'c'.repeat(16)
  const doc = {job,number:5,state:'review-ready',agent:{page:'/login'}}
  save(join(root,'issue-5.json'),doc)
  save(join(root,job+'.case'),example)
  const ctx = {deps:{root,jobs:root},work:root,guard(){},job:{number:5,scope:{fe:['src/x.ts']},
    report_revision:sha(JSON.stringify(doc)+'\n'),live:{env:'master'}}}
  const model = async ()=>({status:'fixed',note:'Đã thấy tiêu đề'})
  const picture = {status:'fixed',png:Buffer.alloc(1800)}
  const verify = async (obs,ask=model)=> live(ctx,ask,()=> 'a'.repeat(64),async ()=>obs)
  assert.equal((await verify(picture)).result.status,'fixed')
  assert.deepEqual((await verify({status:'unsure',note:'Hết hạn'})).result,{status:'unsure',note:'Hết hạn'})
  assert.equal((await verify({...picture,status:'still'})).result.status,'unsure')
  assert.equal((await verify(picture,async()=>({status:'fixed',note:''}))).result.status,'unsure')
  rmSync(join(root,job+'.case'))
  const blind = await live(ctx,()=>assert.fail('asked'),()=>assert.fail('evidence'),()=>assert.fail('opened'))
  assert.equal(blind.result.status,'unsure')
  assert.match(blind.result.note,/tự kiểm/)
  save(join(root,job+'.case'),{...example,steps:[]})
  await assert.rejects(()=>verify(picture))
  save(join(root,job+'.case'),example)
  ctx.job.report_revision = '0'.repeat(64)
  await assert.rejects(()=>verify(picture))
})
