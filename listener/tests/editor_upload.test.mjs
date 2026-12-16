// Synthetic private issue. Every browser request terminates inside the route.
import assert from 'node:assert/strict'
import {createHash, randomUUID} from 'node:crypto'
import {createRequire} from 'node:module'
import {Readable} from 'node:stream'
import {after, before, test} from 'node:test'
import {serve} from '../editor/editor.mjs'

const {chromium} = createRequire(import.meta.url)('playwright')
const home = 'https://github.com/example/repo'
const open = {op:'open',kind:'upload',repo:'example/repo',repo_id:7,actor:'writer',
  visibility:'private',issue:42,labels:[],restored:[],deadline:Math.floor(Date.now()/1000)+120}
const html = '<meta name="user-login" content="writer">' +
  '<meta name="octolytics-dimension-repository_id" content="7">' +
  '<meta name="octolytics-dimension-repository_nwo" content="example/repo">' +
  '<header id="repository-container-header"><a href="/example/repo">repo</a><span>Private</span></header>' +
  '<main><h1>Bug #42</h1><span class="State">Open</span><form>' +
  '<textarea></textarea><input type="file"><button>Comment</button></form></main>' +
  '<script>document.querySelector("input").onchange = async e => {' +
  'const r = await fetch("/asset",{method:"POST",body:e.target.files[0]});' +
  'e.target.value="";document.querySelector("textarea").value="![png]("+await r.text()+")"};' +
  'document.querySelector("form").onsubmit=e=>{e.preventDefault();' +
  'document.querySelector("main").insertAdjacentHTML("beforeend","<article>comment</article>")}</script>'
let browser
before(async () => { browser = await chromium.launch({headless:true}) })
after(async () => { await browser?.close() })

async function run(packets, corrupt=false) {
  const files = new Map(), replies = [], unexpected = []
  const writer = await browser.newPage({serviceWorkers:'block'})
  const qa = await browser.newPage({serviceWorkers:'block'})
  try {
    for (const page of [writer,qa]) await page.route('**/*', route => {
      const r = route.request(), url = r.url()
      if (r.method() === 'GET' && [home,home+'/issues/42'].includes(url))
        return route.fulfill({contentType:'text/html',body:html})
      if (page === writer && r.method() === 'POST' && url === 'https://github.com/asset') {
        const link = 'https://github.com/user-attachments/assets/'+randomUUID()
        files.set(link,r.postDataBuffer())
        return route.fulfill({body:link})
      }
      if (r.method() === 'GET' && files.has(url))
        return route.fulfill({body:corrupt ? 'changed' : files.get(url)})
      unexpected.push(url)
      return route.abort()
    })
    await serve(writer,qa,{offline:true,stdin:Readable.from(packets.map(q=>JSON.stringify(q)+'\n')),
      stdout:{write:line=>replies.push(JSON.parse(line))}})
    assert.deepEqual(unexpected,[])
    assert.equal(await writer.locator('article').count(),0)
    if (replies[0].ok && !corrupt) assert.equal(await writer.locator('textarea').inputValue(),'')
    return {replies,files}
  } finally { await Promise.all([writer.close(),qa.close()]) }
}
const attach = request => ({op:'attach',request,ext:'png',data:Buffer.from('\x89PNG'+request,'latin1').toString('base64')})

test('finish returns only proved uploads in order, with an empty draft and no comment',async () => {
  const {replies,files} = await run([open,attach('a'),attach('b'),{op:'inspect'},{op:'finish'},{op:'attach'}])
  assert.deepEqual(replies.map(r=>r.ok),[true,true,true,true,true,false])
  assert.equal(files.size,2)
  assert.deepEqual(replies[4].files,Array.from(files,([url,bytes]) =>
    [url,createHash('sha256').update(bytes).digest('hex'),bytes.length]))
})
test('cannot fill, submit, read back or observe in upload mode',async () => {
  for (const op of ['fill','press','readback']) {
    const {replies}=await run([open,{op,title:'',body:'<!-- test -->',request:'x'}])
    assert.deepEqual(replies.map(r=>r.ok),[true,false])
  }
  for (const invalid of [{op:'observe',number:42},{visibility:'public'},{issue:0},{labels:['bug']}])
    assert.deepEqual((await run([{...open,...invalid}])).replies,[{ok:false}])
})
test('a changed asset fails proof and poisons finish',async () => {
  const {replies}=await run([open,attach('a'),{op:'finish'}],true)
  assert.deepEqual(replies.map(r=>r.ok),[true,false,false])
})

import {submit} from '../editor/boundary.mjs'
import {issueBinding} from '../editor/editor.mjs'

const node='I_1234567890'
const marker='<!-- tg:-1:42 -->'
const original=marker+'\nOriginal'
const hash=b=>createHash('sha256').update(b).digest('hex')
const version=hash(original)
const saveURL=home+'/issues/42/body?queryId=b411bace27cdbc90397fc8a7d2ee07d421fc94f234bb2650d28cf10a28f53523'
const managed={...open,kind:'gd2',mode:'save',rehearsal:false,marker}
const issueScript=body=>'id:"'+node+'",bodyVersion:"'+hash(body)+'"'
test('Save is confined to GitHub web, one issue, the exact revision and draft',()=>{
  const plan={...managed,node,version}
  const draft={body:original+'\nextra'}
  const request=(input={},url=saveURL,method='PATCH')=>submit({
    method:()=>method, headers:()=>({'content-type':'application/json'}),
    postDataBuffer:()=>Buffer.from(JSON.stringify({input:{id:node,body:draft.body,bodyVersion:version,...input}})),
  },new URL(url),{plan,draft})
  assert.deepEqual(issueBinding(issueScript(original)),{node,version})
  assert.throws(()=>issueBinding(issueScript(original)+issueScript(original)))
  request()
  for(const input of [{id:'I_0000000000'},{body:'other'},{bodyVersion:hash('new')},{title:'bad'}])
    assert.throws(()=>request(input))
  for(const url of [saveURL+'1',saveURL.replace('/42/','/43/'),saveURL.replace('github','api.github')])
    assert.throws(()=>request({},url))
  assert.throws(()=>request({},saveURL,'POST'))
})

test('isolated browsers attach in Edit, then Save once and read back exact body and bytes',async()=>{
  const writer=await browser.newPage(), qa=await browser.newPage()
  const uploads=new Map(), reads=[], commits=[]
  let body=original
  const render=()=>html.split('<form>')[0]+'<div data-testid="issue-labels"><a>bug</a></div>'+
    '<script type="application/json">'+issueScript(body)+'</script>'+
    '<div data-testid="issue-body"><a href="/example" data-testid="issue-body-header-author">example</a>'+
    '<textarea class="js-comment-field" readonly hidden>'+body.replaceAll('<','&lt;')+'</textarea>'+
    '<button id="menu" aria-haspopup="menu"><svg class="octicon-kebab-horizontal"></svg></button>'+
    '<div role="menu" hidden><button id="edit">Edit</button></div>'+
    '<section hidden><textarea id="field"></textarea><input type="file"><button id="save">Save</button></section>'+
    '</div><form><textarea></textarea></form></main><script>'+
    'const box=document.querySelector("section"),items=document.querySelector("[role=menu]");'+
    'menu.onclick=()=>{items.hidden=false;menu.setAttribute("aria-expanded","true")};'+
    'edit.onclick=()=>{items.hidden=true;box.hidden=false;field.value=document.querySelector(".js-comment-field").value};'+
    'document.querySelector("input").onchange=async e=>{const r=await fetch("/asset",{method:"POST",body:e.target.files[0]});'+
    'e.target.value="";field.value="![png]("+await r.text()+")"};'+
    'save.onclick=async()=>{const r=await fetch("/mock-save",{method:"PATCH",body:field.value});if(r.ok)box.hidden=true}</script>'
  const dispatch=async packets=>{
    const result=[]
    await serve(writer,qa,{offline:true,stdin:Readable.from(packets.map(q=>JSON.stringify(q)+'\n')),
      stdout:{write:line=>result.push(JSON.parse(line))}})
    return result
  }
  try {
    for(const page of [writer,qa]) await page.route('**/*',route=>{
      const r=route.request(), url=r.url()
      if(url===home+'/issues/42' && r.method()==='GET')
        return route.fulfill({contentType:'text/html',body:render()})
      if(page===writer && r.method()==='PATCH' && url==='https://github.com/mock-save'){
        body=r.postData()
        commits.push(body)
        return route.fulfill({body:'ok'})
      }
      if(page===writer && r.method()==='POST' && url==='https://github.com/asset'){
        const link='https://github.com/user-attachments/assets/'+randomUUID()
        uploads.set(link,r.postDataBuffer())
        return route.fulfill({body:link})
      }
      if(r.method()==='GET' && uploads.has(url)){
        if(page===qa) reads.push(url)
        return route.fulfill({body:uploads.get(url)})
      }
      return route.abort()
    })
    const attached=await dispatch([{...managed,mode:'attach'},attach('a'.repeat(32)),attach('b'.repeat(32)),{op:'finish'}])
    assert.deepEqual(attached.map(r=>r.ok),[true,true,true,true])
    assert.deepEqual(commits,[])
    const files=attached[3].files
    const updated=original+'\n'+files.map(([url])=>'![image]('+url+')').join('\n')
    const saved=await dispatch([{...managed,files},{op:'fill',body:updated},{op:'press'},{op:'press'}])
    assert.deepEqual(saved.map(r=>r.ok),[true,true,true,false])
    assert.equal(saved[2].current.body,updated)
    assert.deepEqual(commits,[updated])
    assert.deepEqual(reads,[...uploads.keys()])
    uploads.set(files[0][0],Buffer.from('changed'))
    assert.deepEqual(await dispatch([{...managed,mode:'read',files}]),[{ok:false}])
  } finally { await Promise.all([writer.close(),qa.close()]) }
})
