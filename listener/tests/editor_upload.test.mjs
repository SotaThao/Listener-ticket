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
