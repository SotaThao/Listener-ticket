// Local synthetic page only. Run with node --test tests/editor_capture.test.mjs.
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {test} from 'node:test'
import {chromium} from 'playwright'
import {measure} from '../editor/capture.mjs'

const path = '/dashboard/pos/settings/services'
const url = 'https://nexoratouch.com' + path
const view = {path, captureMode:'services-d2', query:'gel',
  action:{action:'filter_local',target_ref:'service-search',control_ref:'gel',subject_ref:'other'}}
const hash = bytes => createHash('sha256').update(bytes).digest('hex')
const html = '<!doctype html><style>body{margin:0}section{height:145px}h2{margin:0}'+
  'article{width:290px}input{width:448px;display:block}button{width:106px}</style>'+
  '<div role="tabpanel"><input type="search" aria-label="Search services...">'+
  '<button aria-pressed="false" onclick="this.setAttribute(\'aria-pressed\',\'true\')">Card view</button>'+
  '<div role="group"><button aria-pressed="true">All</button>'+
  '<button>Private</button>'.repeat(10)+'</div>'+
  Array.from({length:10},(_,i)=>'<section aria-labelledby="pos-card-category-'+i+'"><h2>Masked</h2>'+
    (i===0?'<article aria-label="Gel Demo">Gel Demo</article>':
      i===1?'<article aria-label="Wax Demo">Wax Demo</article>':'')+'</section>').join('')+
  '</div><script>document.querySelector("input").oninput = () => document.querySelectorAll("article")[1].remove()</script>'

test('D2 checks the whole masked strip, including content below the viewport',async t=>{
  const browser=await chromium.launch()
  t.after(()=>browser.close())
  const page=await browser.newPage({viewport:{width:1440,height:900}})
  await page.route('**/*',r=>r.request().url()===url ? r.fulfill({contentType:'text/html',body:html}) : r.abort())
  const reset=()=>page.goto(url,{waitUntil:'networkidle'})
  await reset()
  // Independent reference for this test only, never learn a reference on the live path.
  const expected=async()=>{
    const panel=await page.getByRole('tabpanel').boundingBox()
    return hash(await page.screenshot({fullPage:true,type:'png',scale:'css',
      clip:{x:0,y:0,width:446,height:Math.floor(panel.height)-1},
      mask:[page.locator('[role=group] button:not(:first-child)'),page.locator('h2')],
      maskColor:'#1b2a41'}))
  }
  await page.getByRole('button',{name:'Card view'}).click()
  const before=await expected()
  await page.getByRole('searchbox').fill('gel')
  const after=await expected()
  const policy={...view,reference:[before,after]}
  await reset()
  const pair=await measure(page,policy,()=>true)
  assert.equal(pair.sample.before.subject,true)
  assert.equal(pair.sample.after.subject,false)
  assert.equal(pair.sample.after.control,true)
  for(const [name,ref] of [['01-before.png',before],['02-after.png',after]]){
    assert.equal(hash(Buffer.from(pair.frames[name],'base64')),ref)
    assert.equal(pair.files[name].sha256,ref)
    assert.ok(pair.files[name].clip.height>1080)
    assert.ok(pair.files[name].masks.length>=10)
  }
  await reset()
  for(const bad of [{captureMode:'unknown'},{query:'another'},{reference:[before,before]},
    {path:'/dashboard/unapproved'},{action:{...view.action,subject_ref:'unknown'}}]){
    await assert.rejects(measure(page,{...policy,...bad},()=>true))
  }
  assert.equal(await page.getByRole('button',{name:'Card view'}).getAttribute('aria-pressed'),'false')
  await assert.rejects(measure(page,{...policy,reference:[before,'a'.repeat(64)]},()=>true))
  assert.equal(await page.getByRole('searchbox').inputValue(),'gel')
  await reset()
  await assert.rejects(measure(page,policy,()=>false))
  assert.equal(await page.getByRole('button',{name:'Card view'}).getAttribute('aria-pressed'),'false')
})
