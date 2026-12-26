import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { REPOS, save, sha } from '../nexora.mjs'
import { allowedRequest, sessionPath, inspect, live } from '../nexora-browser.mjs'

const example = {page:'/login',role:'public',selector:'h1',scroll:0,wrong:'Old title',expected:'Correct public heading'}
const web = REPOS.fe.master
const api = REPOS.be.master
const script = '/assets/Login-48shP.js'
const plan = {checks:['/login Correct public heading']}
test('the trusted network boundary rejects side-effect reads, forms, unknown assets and cross-env requests',()=>{
  const allow = (url,method='GET',type='document') => allowedRequest({url,method,type},'master',example)
  assert.equal(allow(web+'/login'),true)
  assert.equal(allow(web+script,'GET','script'),true)
  assert.equal(allow(api+'/api/v1/Countries/lookup','GET','fetch'),true)
  for (const method of ['POST','PUT','DELETE','PATCH','OPTIONS','CONNECT']) assert.equal(allow(web+'/login',method),false)
  for (const url of [web+'/pay',web+'/login?x',web+'/login#x',web+'/logout','https://other.invalid/login',
    REPOS.fe.staging+'/login',web+'/assets/../login',web+'/assets/%2e%2e/login','https://x@nexoratouch.com/login',
    api+'/api/v1/userprofile/me',api+'/api/v1/userprofile/verified-status',api+'/transfer',api+'/send']) {
    assert.equal(allow(url),false,url)
    assert.equal(allow(url,'GET','fetch'),false,url)
  }
  assert.equal(allow(web+script,'GET','document'),false)
  assert.equal(allow(web+'/login','GET','ping'),false)
  assert.equal(allow(web+script+'?id=1','GET','script'),false)
})

test('credentials belong to exactly one role and environment',()=>{
  assert.equal(sessionPath('master','owner'),'/run/tg-gd2/native-owner.json')
  assert.equal(sessionPath('master','staff'),'/run/tg-gd2/native-staff.json')
  assert.equal(sessionPath('staging','owner'),'/run/tg-gd2/staging-owner.json')
  assert.equal(sessionPath('staging','public'),null)
  assert.throws(()=>sessionPath('dev','owner'))
  assert.throws(()=>sessionPath('master','../owner'))
})

test('Chromium receives only supplied public bytes and cannot POST, upload, follow redirects or fetch profile', {
  skip: !process.env.TG_TRIAGE_TEST_HEADLESS,
},async ()=>{
  const {chromium} = createRequire(import.meta.url)('/opt/agentfleet/gd2/node_modules/playwright')
  const launch = ()=>chromium.launch({executablePath:process.env.TG_TRIAGE_TEST_HEADLESS})
  const reads = []
  const check = async (extra='',changes={}) => inspect('master',{...example,...changes},plan,{launch,
    get:async url=>{
      reads.push(url)
      return {body:'<html><body><h1 style="font-size:42px">Correct public heading</h1>'+extra+'</body></html>',contentType:'text/html'}
    }})
  const clean = await check()
  assert.equal(clean.status,'fixed')
  assert.ok(clean.png.length>1000)
  for (const attack of [
    '<script>fetch("/login",{method:"POST",body:"data"})</script>',
    '<script>fetch("https://api.nexoratouch.com/api/v1/userprofile/me")</script>',
    '<form action="/pay" method="post"></form><script>document.forms[0].submit()</script>',
    '<script>location.replace("https://other.invalid/")</script>',
    '<script>new WebSocket("wss://other.invalid/")</script>',
  ]) assert.equal((await check(attack)).status,'unsure',attack)
  assert.equal((await check('',{role:'staff'})).status,'unsure')
  assert.equal((await check('',{page:'/pay'})).status,'unsure')
  assert.equal((await check('',{selector:'h1, body'})).status,'unsure')
  assert.equal((await check('',{expected:'arbitrary'})).status,'unsure')
  assert.equal((await check('<h1>Other</h1>')).status,'unsure')
  assert.ok(reads.every(url=>url===web+'/login'))
})

test('a live verdict needs the exact approved case, a fresh capture and agreement with the model',async t=>{
  const root = mkdtempSync(join(tmpdir(),'nx-browser-'))
  t.after(()=>rmSync(root,{recursive:true,force:true}))
  const job = '5-fix-'+'c'.repeat(16)
  const doc = {job,number:5,state:'review-ready',agent:{page:'/login'}}
  save(join(root,'issue-5.json'),doc)
  save(join(root,job+'.case'),example)
  const ctx = {deps:{root,jobs:root},work:root,guard(){},job:{number:5,plan,scope:{fe:['src/x.ts']},
    report_revision:sha(JSON.stringify(doc)+'\n'),live:{env:'master'}}}
  const model = async ()=>({status:'fixed',note:'Đã thấy tiêu đề'})
  const picture = {status:'fixed',png:Buffer.alloc(1800)}
  const verify = async (obs,ask=model)=> live(ctx,ask,()=> 'a'.repeat(64),async ()=>obs)
  assert.equal((await verify(picture)).result.status,'fixed')
  assert.equal((await verify({status:'unsure'})).result.status,'unsure')
  assert.equal((await verify({...picture,status:'still'})).result.status,'unsure')
  assert.equal((await verify(picture,async()=>({status:'fixed',note:''}))).result.status,'unsure')
  ctx.job.report_revision = '0'.repeat(64)
  await assert.rejects(()=>verify(picture))
})
