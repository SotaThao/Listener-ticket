// Local synthetic page only. Run with node --test tests/editor_capture.test.mjs.
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {test} from 'node:test'
import {chromium} from 'playwright'
import {measure, verifyD2Binding, denyD2Locally, verifyStaff, allowedRead} from '../editor/capture.mjs'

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

test('D2 checks both directions even when the last UI role differs',()=>{
  const id='00000000-0000-0000-0000-000000000001', shop=id.slice(0,-1)+'2'
  const me='userprofile/me', business='merchant/business'
  const pins={[me]:{digest:hash(JSON.stringify(id))},[business]:{digest:hash(JSON.stringify(shop))}}
  const profile={id,hasBusiness:true,business:{id:shop},lastActiveRole:'Customer'}
  const row={id:shop,isPublic:true,onboardingStep:5,ownerUserProfileId:id}
  verifyD2Binding(me,profile,pins)
  verifyD2Binding(business,row,pins)
  for(const patch of [{hasBusiness:false},{business:{id}},{business:{id:shop,businessId:id}},
      {businessId:id},{id:shop}]) {
    assert.throws(()=>verifyD2Binding(me,{...profile,...patch,lastActiveRole:'Owner'},pins))
  }
  for(const patch of [{ownerUserProfileId:shop},{businessId:id},{id},{isPublic:false},{onboardingStep:4}])
    assert.throws(()=>verifyD2Binding(business,{...row,...patch},pins))
})

test('D2 tolerates only locally aborted bootstrap traffic',()=>{
  const api='https://api.nexoratouch.com/'
  const check=(path,method='GET',body=null)=>denyD2Locally({url:()=>api+path,method:()=>method,
    resourceType:()=>'fetch',postData:()=>body,isNavigationRequest:()=>false,redirectedFrom:()=>null})
  const chat='hubs/community-chat/negotiate?negotiateVersion=1'
  assert.equal(check(chat,'POST'),true)
  assert.equal(check(chat,'POST','payload'),false)
  assert.equal(check('api/v1/community/features'),true)
  assert.equal(check('api/v1/community/features','POST'),false)
  for(const p of ['merchant/services','merchant/staff','merchant/business','community/features/other',
      'authentication/refresh-token','community/delete']) assert.equal(check('api/v1/'+p),false)
})

test('Staff requires exactly the approved salon, active membership and Staff role', () => {
  const businessId = '40000000-0000-4000-8000-000000000001'
  const digest = createHash('sha256').update(JSON.stringify(businessId)).digest('hex')
  const row = {businessId, role:0, linkStatus:1}
  const verify = items => verifyStaff('staff/businesses',{items,totalCount:items.length},{},digest)
  assert.equal(verify([row]), businessId)
  for (const rows of [[],[row,row],[{...row,role:1}],[{...row,linkStatus:0}],
    [{...row,businessId:businessId.replace(/1$/, '2')}]]) assert.throws(()=>verify(rows))
  assert.throws(()=>verifyStaff('staff/businesses',{items:[row],totalCount:2},{},digest))
  assert.throws(()=>verifyStaff('staff/businesses',{items:[row],totalCount:1},{}))
  verifyStaff('staff/businesses',{items:[],totalCount:0},{})
  const request = {status:'Active',businessRole:'Staff',businessId}
  verifyStaff('staff/link-requests',{items:[request],totalCount:1},{},digest)
  assert.throws(()=>verifyStaff('staff/link-requests',{items:[{...request,status:'Pending'}],totalCount:1},{},digest))
})

test('Staff calendar and work orders never accept another tenant or a ticket detail', () => {
  const id = '50000000-0000-4000-8000-000000000001'
  const view = {action:{module:'staff-work-orders-calendar'},slot:'staff',path:'/staff/calendar',
    staffBusiness:createHash('sha256').update(JSON.stringify(id)).digest('hex'),
    reads:['/api/v1/staff/pos/work-orders','/api/v1/staff/pos/work-orders/calendar']}
  const base = 'https://api.nexoratouch.com/api/v1/staff/pos/'
  const read = path => allowedRead(new URL(path,base),view)
  const q = '?businessId='+id+'&date=2026-12-17'
  assert.ok(read('work-orders/calendar'+q))
  assert.ok(read('work-orders'+q+'&status=Waiting'))
  assert.ok(read(id+'/schedule/today'))
  assert.ok(read(id+'/schedule/calendar?from=2026-12-14&to=2026-12-20'))
  for (const path of ['work-orders', 'work-orders/calendar?date=2026-12-17',
    'work-orders'+q+'&businessId='+id, 'work-orders'+q+'&ticketId=99', 'work-orders/'+id,
    'work-orders'+q.replace(id,id.replace(/1$/, '2')),id.replace(/1$/, '2')+'/schedule/today',
    id+'/schedule/requests?staff=2','https://other.invalid/api/v1/staff/pos/work-orders'+q]) {
    assert.equal(read(path),false)
  }
  delete view.staffBusiness
  assert.equal(read('work-orders'+q),false)
  assert.equal(read(id+'/schedule/today'),false)
})
