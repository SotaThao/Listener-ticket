// Offline, source-pinned fixture adapter. All data labels are resolved by accessibility role.
'use strict';
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require(process.env.M3_SMOKE === '1' ? 'playwright' : '/case/node_modules/playwright');
const {view:v, action, fault, viewport} = JSON.parse(fs.readFileSync(0,'utf8'));
const opts = {
  desktop:[1440,900,1], mobile:[375,812,2], portrait:[768,1024,2], landscape:[1024,768,2]
};
const [width,height,dpr] = opts[viewport];
const start='http://127.0.0.1:18381'+v.route;
assert.match(v.route,/^\/[a-z0-9-]{1,64}$/);
for(const text of [v.title,v.tab,v.search,v.id,v.role,v.query,...v.items])
  assert.match(text,/^[\p{L}\p{M}\p{N}_ -]{1,60}$/u);
assert(['select_tab','filter_local'].includes(action));
assert(['stale','clean','missing','autosave','redirect','role'].includes(fault));
const html = [
  '<!doctype html><html lang="vi"><meta charset=utf-8><meta name="viewport" content="width=device-width,initial-scale=1">',
  '<style>*{box-sizing:border-box}body{margin:0;background:#edf1f5;color:#112e45;font:15px Arial,sans-serif}',
  'main{width:360px;padding:18px}header{background:#fff;padding:16px;border-radius:12px}h1{font-size:21px;margin:5px 0 14px}',
  'small{color:#466783}div{display:flex;gap:16px;margin:9px 0}span{display:block;width:122px;line-height:20px;font-size:13px}',
  'button,input{font:inherit;border-radius:8px;padding:10px;border:1px solid #7990a5;background:white;color:#142f49}',
  'input{width:100%;margin-top:8px}button[aria-selected=true]{background:#095e61;color:white}ul{padding:0}',
  'li{list-style:none;padding:16px;border-radius:10px;background:white;border-left:5px solid #0c8473;margin:8px 0;font-weight:bold}',
  'footer{font:13px Arial;color:#3e5976}</style><main><header><small>GD2 · OFFLINE QA</small><h1>',v.title,'</h1>',
  '<output aria-label="Actor">',v.role,'</output><div><span>Test operator</span><span>Test identity</span></div>',
  '<button role="tab" aria-selected="false">',v.tab,'</button><label><input type="search" aria-label="',v.search,'" placeholder="',v.search,'"></label></header>',
  '<ul>',...v.items.map(t=>'<li aria-label="'+t+'">'+t+'</li>'),'</ul><footer>Read-only rehearsal</footer></main>',
  '<script>const rows=document.querySelectorAll("li"),box=document.querySelector("input"),tab=document.querySelector("button");',
  'const mode='+JSON.stringify(fault)+';function filter(){',
  'if(mode==="autosave"){fetch("/save",{method:"POST"}).catch(()=>{});return}',
  'if(mode==="redirect"){location.assign("/outside");return}',
  'if(mode==="role"){document.querySelector("output").textContent="changed";return}',
  'for(let i=0;i<rows.length;i++){let ok=box.value?rows[i].textContent.toLowerCase().includes(box.value.toLowerCase()):i===1;',
  'rows[i].hidden=mode==="missing"||(!ok&&mode!=="stale")}}',
  'tab.onclick=()=>{tab.setAttribute("aria-selected","true");filter()};box.oninput=filter;</script></html>'
].join('');
async function run(){
  const browser=await chromium.launch({headless:true, args:['--disable-background-networking']});
  try {
    const context=await browser.newContext({viewport:{width,height},deviceScaleFactor:dpr,
      isMobile:dpr===2,hasTouch:dpr===2,serviceWorkers:'block',acceptDownloads:false});
    const page=await context.newPage();
    page.setDefaultTimeout(3000);
    let initial=0,blocked=[],files={},errors=[];
    page.on('pageerror',()=>errors.push('page'));
    page.on('popup',p=>{errors.push('popup');p.close()});
    page.on('download',d=>{errors.push('download');d.cancel()});
    await context.routeWebSocket(/.*/,ws=>{blocked.push('socket');ws.close()});
    await context.route('**/*',async route=>{
      const req=route.request();
      if(!initial && req.url()===start && req.method()==='GET' && req.isNavigationRequest()
          && req.frame()===page.mainFrame() && !req.redirectedFrom()){
        initial++;
        return route.fulfill({contentType:'text/html; charset=utf-8',body:html});
      }
      blocked.push(req.method()+' '+req.resourceType());
      return route.abort('blockedbyclient');
    });
    const get=(role,name)=>page.getByRole(role,{name,exact:true});
    const tab=get('tab',v.tab), box=get('searchbox',v.search), actor=get('status','Actor');
    const audit={viewport,width,height,dpr,blocked,errors,external:0,action,networkidle:false};
    const state=async()=>{
      assert.equal(page.url(),start);
      assert.equal(page.frames().length,1);
      assert.equal(await actor.textContent(),v.role);
      assert.equal(await get('heading',v.title).count(),1);
      assert.equal(await tab.count(),1);assert.equal(await box.count(),1);
      assert.equal(await page.locator('[aria-busy=true],progress,.animate-spin,.skeleton').count(),0);
      assert(await page.evaluate(()=>document.fonts.status==='loaded' && [...document.images].every(i=>i.complete)));
      const match=async name=>{
        const row=get('listitem',name);
        const n=await row.count();assert(n<=1);
        if(n===0) return false;
        const b=await row.boundingBox();
        assert(await row.isVisible() && b && b.x>=0 && b.y>=0 && b.x+b.width<=360 && b.y+b.height<=510);
        return true;
      };
      const active=action==='select_tab'?await tab.getAttribute('aria-selected')==='true':await box.inputValue()===v.query;
      return {active,subject:await match(v.items[0]),control:await match(v.items[1]),ready:true};
    };
    async function capture(name){
      const a=await state();await page.waitForTimeout(100);assert.deepEqual(await state(),a);
      const privateFields=page.locator('header span');
      assert.equal(await privateFields.count(),2);
      let masks=[];
      for(const node of await privateFields.all()){
        const {x,y,width:w,height:h}=await node.boundingBox();
        masks.push([Math.ceil(x)+1,Math.ceil(y)+1,Math.floor(x+w)-1,Math.floor(y+h)-1]);
      }
      const clip={x:0,y:0,width:360,height:510};
      const data=await page.screenshot({clip,scale:'css',mask:[privateFields],maskColor:'#1b2a41'});
      assert.deepEqual(await state(),a);
      assert(!errors.length && !blocked.length && initial===1);
      files[name]={clip,masks,mask:masks[0],size:data.length,sha256:require('node:crypto').createHash('sha256').update(data).digest('hex')};
      fs.writeFileSync(name,data,{flag:'wx',mode:0o600});
      return a;
    }
    await page.goto(start);
    await page.waitForLoadState('networkidle');
    audit.networkidle=true;
    const before=await capture('01-before.png');
    assert(!before.active && before.control && before.subject);
    if(action==='select_tab') await tab.click();
    else await box.fill(v.query);
    if(fault==='autosave'||fault==='redirect'){
      for(let n=0;n<25&&!blocked.length;n++)await page.waitForTimeout(40);
      assert.equal(blocked.length,1);
      assert.equal(blocked[0],fault==='autosave'?'POST fetch':'GET document');
      return {status:'BLOCKED',audit};
    }
    if(await actor.textContent()!==v.role) return {status:'ROLE_CHANGED',audit};
    const after=await capture('02-after.png');
    assert(after.active);
    return {status:'CAPTURED',audit,files,sample:{before,after,action,role:v.role,safe:true}};
  } finally {await browser.close()}
}
run().then(r=>console.log(JSON.stringify(r))).catch(e=>{console.error(e);process.exitCode=1});
