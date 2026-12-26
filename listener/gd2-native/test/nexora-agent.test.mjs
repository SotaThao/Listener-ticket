import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { answered, available, execute, sweep, CHECKS, faults, relayHost } from '../nexora-agent.mjs'
import { save } from '../nexora.mjs'

const BE = 'backend/src/X.cs', FE = 'src/x.ts'
const scenario = {role:'public',steps:[{do:'open',path:'/login'}],expect:{what:'text',at:{role:'heading'},right:'Mới',wrong:'Cũ'}}
const first = 'const x = 1;\n', last = 'const x = 2;\n'
const png = x => Buffer.concat([Buffer.from('89504e470d0a1a0a0000000d494844520000050000000320','hex'),Buffer.alloc(2000,x)])
function put(path,data) {
  mkdirSync(dirname(path), {recursive:true})
  writeFileSync(path,data)
}
function setup(t) {
  const root = mkdtempSync(join(tmpdir(),'nx-'))
  t.after(() => rmSync(root,{recursive:true,force:true}))
  const jobs = join(root,'jobs')
  mkdirSync(jobs)
  const scope = {be:[BE],fe:[FE]}
  const bases = {}
  const mirror = repo => join(root,repo,'.git')
  for (const [repo,[path]] of Object.entries(scope)) {
    const cwd = join(root,repo)
    put(join(cwd,path),first)
    put(join(cwd,'private.txt'),'private')
    if (repo==='fe') put(join(cwd,'package.json'),'{}')
    const git = (...args) => execFileSync('/usr/bin/git',args,{cwd}).toString().trim()
    git('init','-q')
    git('add','.')
    git('-c','user.name=test','-c','user.email=test@localhost','commit','-qm','base')
    bases[repo] = git('rev-parse','HEAD')
    git('update-ref','refs/remotes/origin/master',bases[repo])
  }
  const id = '5-fix-'+'a'.repeat(16)
  const job = {schema:1,id,kind:'fix',number:5,model:'gpt-6.3-astra',effort:'high',scope,bases,
    report_revision:'b'.repeat(64),at:Math.floor(Date.now()/1000),plan:{status:'ready',summary:'x',questions:[],options:[],
      findings:Object.entries(scope).map(([repo,[path]])=>({repo,path,observation:'x'})),
      checks:['/login Cũ Mới'],proposed:['Sửa tiêu đề']}}
  save(join(jobs,id+'.json'),job)
  mkdirSync(join(root,'decisions'))
  save(join(root,'decisions/gd3-enabled.json'),{on:true,actor:'admin-ui.'+'b'.repeat(12),at:job.at})
  const calls = []
  const deps = {
    root,jobs,pause:1,work:join(root,'work'),mirror,permit:()=>true,ready:()=>true,
    models:join(root,'models.json'),
    packages:async (dir,repo) => { calls.push('packages '+repo); return {code:0,out:''} },
    build:async (dir,cmd) => {
      calls.push(cmd.join(' '))
      assert.equal(existsSync(join(dir,'.git')),dir.endsWith('fe'))
      assert.equal(readFileSync(join(dir,'private.txt'),'utf8'),'private')
      return {code:0,out:''}
    },
    observe:async (dir,example,stage) => {
      assert.deepEqual(example,scenario)
      calls.push(stage)
      for (const [repo,[path]] of Object.entries(scope)) {
        assert.equal(readFileSync(join(dir,repo,path),'utf8'),stage==='before' ? first : last)
      }
      return {status:stage==='before'?'still':'fixed',png:png(stage==='before'?1:2)}
    },
    ask:async (dir,phase) => {
      calls.push(phase)
      assert.equal(existsSync(join(dir,'repo/fe/private.txt')),false)
      if (phase==='case') return scenario
      for (const [repo,[path]] of Object.entries(scope)) put(join(dir,'repo',repo,path),last)
      return {status:'fixed',reason:'',paths:[],cause:'Sai nhãn',change:'Sửa nhãn',steps:['Mở trang'],reply:'Đã sửa nhãn'}
    },
  }
  const answer = () => JSON.parse(readFileSync(join(jobs,id+'.result')))
  return {root,jobs,deps,job,id,calls,answer}
}

test('exact snapshots, trusted reproduction before editing, clean independent build per repo', async t => {
  const {deps,job,calls,root} = setup(t)
  const out = await execute(job,deps)
  assert.equal(out.state,'done',JSON.stringify(out))
  assert.deepEqual(out.files,{be:{[BE]:last},fe:{[FE]:last}})
  assert.ok(calls.indexOf('before') < calls.indexOf('fix') && calls.indexOf('fix') < calls.indexOf('after'))
  assert.deepEqual(calls.slice(-8),['dotnet restore backend/Nexora.sln','dotnet build backend/Nexora.sln --no-restore',
    'pnpm install --frozen-lockfile','pnpm typecheck','pnpm test','pnpm lint:tokens','pnpm build:staging','after'])
  assert.equal(out.checks.fe.length,5)
  assert.equal(out.checks.be.length,2)
  assert.equal(readFileSync(join(root,'fe',FE),'utf8'),first)
  assert.equal(existsSync(join(deps.work,job.id)),false)
})

test('a fault that does not show here is fixed all the same, with the reason and without pictures', async t => {
  for (const [observe,reason] of [[async ()=>({status:'unsure',note:'Chưa có phiên đăng nhập cho vai này.'}),/phiên/],
    [async ()=>({status:'fixed',png:png(1)}),/không hiện lỗi/],[async ()=>{ throw new Error('x') },/Không chạy được/],[async ()=>null,/Không chạy được/]]) {
    const {job,deps,calls,jobs} = setup(t)
    deps.observe = observe
    const out = await execute(job,deps)
    assert.equal(out.state,'done',JSON.stringify(out))
    assert.match(out.unproved,reason)
    assert.deepEqual(out.evidence,{})
    assert.equal(out.checks.fe.length,5)
    assert.ok(calls.includes('fix'))
    assert.deepEqual(JSON.parse(readFileSync(join(jobs,job.id+'.case'))),scenario)
  }
})

test('a case in the wrong form is asked for once more', async t => {
  for (const bad of [1,2]) {
    const {job,deps,jobs,calls} = setup(t)
    const ask = deps.ask
    let asked = 0
    deps.ask = async (dir,phase,ctx) => {
      if (phase!=='case') return ask(dir,phase,ctx)
      if (asked++) assert.match(ctx.hint,/sai mẫu/)
      return asked<=bad ? {...scenario,steps:[]} : scenario
    }
    const out = await execute(job,deps)
    assert.equal(out.state,'done',JSON.stringify(out))
    assert.equal(asked,2)
    if (bad===1) continue
    assert.match(out.unproved,/chưa viết được/)
    assert.equal(existsSync(join(jobs,job.id+'.case')),false)
    assert.ok(!calls.includes('before') && !calls.includes('after'))
  }
})

test('a fault that no page shows goes on to staging with the reason of the Agent', async t => {
  const {job,deps,jobs} = setup(t)
  const ask = deps.ask
  let asked = 0
  deps.ask = async (dir,phase,ctx) => phase==='case' ? (asked++,{none:'Lỗi tính lương chạy nền'}) : ask(dir,phase,ctx)
  const out = await execute(job,deps)
  assert.equal(out.state,'done',JSON.stringify(out))
  assert.equal(asked,1)
  assert.match(out.unproved,/Không kiểm được trên trang: Lỗi tính lương/)
  assert.deepEqual([out.evidence,out.result.page],[{},'/'])
  assert.equal(existsSync(join(jobs,job.id+'.case')),false)
})

test('a fix that could not be seen afterwards goes on without proof', async t => {
  const {job,deps} = setup(t)
  const observe = deps.observe
  let looks = 0
  deps.observe = async (dir,example,stage) => stage==='before' ? observe(dir,example,stage) : (looks++,{status:'unsure',note:'Không mở được trang.'})
  const out = await execute(job,deps)
  assert.equal(out.state,'done',JSON.stringify(out))
  assert.equal(looks,2)
  assert.match(out.unproved,/Đã thấy lỗi trên bản cũ.*Không mở được/)
  assert.deepEqual(out.evidence,{})
})

test('only a clear no takes the right away', () => {
  assert.deepEqual([0,1,75,null].map(status=>answered({status})),[true,false,null,null])
})

test('a busy lock delays a job, but does not start, stop or lose it', async t => {
  const {job,jobs,deps,id,calls,answer} = setup(t)
  deps.permit = () => null
  await sweep(deps)
  assert.deepEqual([existsSync(join(jobs,id+'.started')),existsSync(join(jobs,id+'.result')),calls.length],[false,false,0])
  let busy = 0
  deps.permit = () => calls.includes('after') && busy++<6 ? null : true
  await sweep(deps)
  assert.equal(answer().state,'done')
  assert.ok(busy>6)
  assert.equal(job.id,id)
})

test('a failed read of the mirror or GitHub is repeated, a changed source is not', async t => {
  const {job,deps,calls} = setup(t)
  const mirror = deps.mirror
  let bad = 0
  deps.mirror = repo => calls.includes('after') && bad++<3 ? '/nowhere' : mirror(repo)
  const out = await execute(job,deps)
  assert.equal(out.state,'done',JSON.stringify(out))
  assert.ok(bad>3)
  const other = setup(t)
  const git = other.deps.mirror('fe')
  const tree = execFileSync('git',['--git-dir',git,'rev-parse',other.job.bases.fe+'^{tree}']).toString().trim()
  Object.assign(other.job,{kind:'check',id:other.id.replace('-fix-','-check-'),
    live:{repo:'fe',tree_sha:tree,base_sha:other.job.bases.fe,head_sha:other.job.bases.fe,target:'staging'}})
  let reads = 0
  other.deps.merge = async () => { if (reads++<2) throw new Error('GitHub 503'); return {mirror:git,tree} }
  assert.equal((await execute(other.job,other.deps)).state,'done')
  assert.equal(reads,3)
})

test('a fix that leaves the fault on the page is tried once more, with a true reason', async t => {
  for (const [left,state] of [[1,'done'],[2,'failed']]) {
    const {job,deps} = setup(t)
    const {observe,ask} = deps
    const hints = []
    let seen = 0
    deps.observe = async (dir,example,stage) => {
      const page = await observe(dir,example,stage)
      return stage==='after' && seen++<left ? {...page,status:'still'} : page
    }
    deps.ask = async (dir,phase,ctx) => { if (phase==='fix') hints.push(ctx.hint); return ask(dir,phase,ctx) }
    const out = await execute(job,deps)
    assert.equal(out.state,state,JSON.stringify(out))
    assert.equal(hints.length,2)
    assert.match(hints[1],/vẫn hiện đúng lỗi/)
    if (state==='failed') assert.match(out.reason,/lỗi vẫn hiện/)
  }
})

test('waiting behind a repair does not use up the time of a job', async t => {
  const {job,deps} = setup(t)
  job.at -= 6900
  assert.equal((await execute(job,deps)).state,'done')
})

test('wrong base, failed command, a fix that shows no change, identical evidence and mutation are closed',async t => {
  for (const failure of ['base','build','mutate','same','cancel','timeout']) {
    const {job,deps,calls,jobs} = setup(t)
    if (failure==='base') job.bases.be = '0'.repeat(40)
    if (failure==='build') deps.build = async () => ({code:2,out:''})
    if (failure==='mutate') deps.build = async dir => { put(join(dir,'private.txt'),'change'); return {code:0,out:''} }
    if (failure==='same') deps.observe = async (_,__,stage) => ({status:stage==='before'?'still':'fixed',png:png(1)})
    if (failure==='cancel') deps.build = async () => { put(join(jobs,job.id+'.cancel'),''); return {code:0,out:''} }
    if (failure==='timeout') job.at -= 7300
    const out = await execute(job,deps)
    assert.notEqual(out.state,'done',failure)
    assert.equal(out.files,undefined)
    if (failure!=='same') assert.equal(calls.includes('fix'),false,failure)
  }
})

test('refuse unapproved paths, missing files, links, modes, secrets and EF changes after editing', async t => {
  for (const [key,change] of Object.entries({
    extra:dir=>put(join(dir,'be/backend/extra.cs'),last),
    missing:dir=>rmSync(join(dir,'fe',FE)),
    mode:dir=>chmodSync(join(dir,'be',BE),0o755),
    link:dir=>{rmSync(join(dir,'be',BE));symlinkSync('/etc/passwd',join(dir,'be',BE))},
    secret:dir=>put(join(dir,'fe',FE),'ghp_'+'x'.repeat(25)),
    ef:dir=>put(join(dir,'be',BE),'context.Database.MigrateAsync();'),
    schema:dir=>put(join(dir,'be',BE),'var query = "ALTER TABLE x";'),
    oversize:dir=>put(join(dir,'fe',FE),'a'.repeat(120001)),
    hidden:dir=>put(join(dir,'fe',FE),'value\u200b'),
  })) {
    const {job,deps} = setup(t)
    const ask = deps.ask
    deps.ask = async (dir,phase) => {
      const result = await ask(dir,phase)
      if (phase==='fix') change(join(dir,'repo'))
      return result
    }
    const out = await execute(job,deps)
    assert.notEqual(out.state,'done',key)
    assert.equal(out.files,undefined)
  }
})

test('one shot queue waits on resources and does not rerun interrupted jobs',async t => {
  const {jobs,id,deps,answer,calls} = setup(t)
  deps.ready = () => false
  await sweep(deps)
  assert.equal(existsSync(join(jobs,id+'.started')),false)
  deps.ready = () => true
  put(join(jobs,id+'.started'),'')
  await sweep(deps)
  assert.equal(answer().code,'interrupted')
  assert.deepEqual(calls,[])
  const gb = 2**30
  assert.equal(available(6*gb,40*gb,false),true)
  for (const args of [[5*gb,40*gb,false],[6*gb,39*gb,false],[6*gb,40*gb,true]]) assert.equal(available(...args),false)
})

test('permission checked on entry and return and all models restricted to allowlisted TLS',async t => {
  const {deps,answer,calls} = setup(t)
  deps.permit = () => !calls.includes('after')
  await sweep(deps)
  assert.equal(answer().state,'failed')
  assert.equal(answer().files,undefined)
  assert.ok(relayHost('chatgpt.com:443','codex'))
  for (const h of ['chatgpt.com:80','evil.chatgpt.com:443','chatgpt.com@localhost:443','127.0.0.1:443','github.com:443'])
    assert.equal(relayHost(h,'codex'),false)
  assert.ok(relayHost('api.nuget.org:443','be'))
  assert.equal(relayHost('api.nuget.org:443','fe'),false)
})

test('check verifies the requested merge tree and never calls a model',async t => {
  const {deps,job,calls} = setup(t)
  const git = deps.mirror('fe')
  const tree = execFileSync('git',['--git-dir',git,'rev-parse',job.bases.fe+'^{tree}']).toString().trim()
  job.kind = 'check'
  job.id = job.id.replace('-fix-','-check-')
  job.live = {repo:'fe',tree_sha:tree,base_sha:job.bases.fe,head_sha:job.bases.fe,target:'staging'}
  deps.merge = async () => ({mirror:git,tree})
  assert.equal((await execute(job,deps)).state,'done')
  // Both parents get packages, install, typecheck and test. The merge gets all five.
  assert.equal(calls.length,2*4+1+CHECKS.fe.length)
  job.live.tree_sha = 'a'.repeat(40)
  assert.notEqual((await execute(job,deps)).state,'done')
  assert.equal(calls.length,2*4+1+CHECKS.fe.length)
})

test('a merge may carry the faults of both parents, but none of its own',async t => {
  const line = name => { const [file,at=3] = name.split(':'); return `src/${file}(${at},7): error TS2322: Type x.\n` }
  const run = async (repo,...names) => {
    const {deps,job,calls} = setup(t)
    const git = deps.mirror(repo)
    const tree = execFileSync('git',['--git-dir',git,'rev-parse',job.bases[repo]+'^{tree}']).toString().trim()
    Object.assign(job,{kind:'check',id:job.id.replace('-fix-','-check-'),
      live:{repo,tree_sha:tree,base_sha:job.bases[repo],head_sha:job.bases[repo],target:'staging'}})
    deps.merge = async () => ({mirror:git,tree})
    deps.build = async (_,cmd) => {
      calls.push(cmd[1])
      const out = cmd[1]==='typecheck' ? names.shift().map(line).join('') : ''
      return {code:out?2:0,out}
    }
    return [await execute(job,deps),calls]
  }
  const [good] = await run('fe',['a.ts','c.ts'],['b.ts','c.ts'],['a.ts','b.ts','c.ts'])
  assert.equal(good.state,'done',JSON.stringify(good))
  assert.equal(good.checks.fe.find(c=>c.name==='typecheck').known,3)
  assert.match((await run('fe',['a.ts','c.ts'],['b.ts','c.ts'],['a.ts','c.ts','c.ts']))[0].reason,/thêm lỗi: src\/c.ts/)
  // The same words on two lines of one file, one from each parent, are two faults.
  assert.equal((await run('fe',['a.ts:10'],['a.ts:42'],['a.ts:11','a.ts:43']))[0].state,'done')
  assert.equal((await run('fe',['a.ts:10'],['a.ts:10'],['a.ts:10','a.ts:42']))[0].state,'failed')
  const [be,calls] = await run('be')
  assert.equal(be.state,'done',JSON.stringify(be))
  assert.deepEqual(calls,['packages be','restore','build'])
})

test('fallback starts from the original and has to reproduce again', async t => {
  const {job,deps,calls} = setup(t)
  const ask = deps.ask
  save(deps.models,{selected:{execution: {model:job.model,effort:job.effort},execution_fallback:{model:'claude:spare',effort:'high'}}})
  let failures = 0
  deps.ask = async (dir,phase,ctx) => {
    if (phase==='fix' && !failures++) {
      put(join(dir,'repo',FE),'tainted')
      throw new Error('quota')
    }
    if (phase==='case') assert.equal(readFileSync(join(dir,'repo','fe',FE),'utf8'),first)
    return ask(dir,phase,ctx)
  }
  assert.equal((await execute(job,deps)).state,'done')
  assert.equal(calls.filter(x=>x==='before').length,2)
})

test('off switch, mismatched job and cancel never reach a model',async t => {
  for (const reason of ['off','invalid','cancel']) {
    const {deps,job,calls,jobs,root} = setup(t)
    if (reason==='off') rmSync(join(root,'decisions/gd3-enabled.json'))
    if (reason==='invalid') save(join(jobs,job.id+'.json'),{...job,number:8})
    if (reason==='cancel') put(join(jobs,job.id+'.cancel'),'')
    await sweep(deps)
    assert.deepEqual(calls,[])
  }
})

test('sandbox refuses foreign roots and never gives a build a model login or host networking', () => {
  const script = new URL('../nexora-agent.sh',import.meta.url)
  const body = readFileSync(script,'utf8')
  assert.match(body,/--unshare-all/)
  assert.match(body,/--clearenv/)
  assert.doesNotMatch(body,/--share-net|--bind \/run |--ro-bind \/etc /)
  assert.ok(body.indexOf('--build') < body.indexOf('auth.json'))
  assert.match(body,/SKIP_DB_INITIALIZATION true/)
  assert.match(body,/DOTNET_STARTUP_HOOKS/)
  assert.match(body,/npm_config_offline true/)
  assert.match(body,/--ro-bind "\$work\/repo"/)
  assert.throws(()=>execFileSync('bash',[script.pathname,'--build','/tmp','node','--version'],{stdio:'ignore'}))
  const unit = readFileSync(new URL('../../../systemd/nexora-gd3.service',import.meta.url),'utf8')
  for (const s of ['MemoryMax=6G','CPUQuota=400%','ReadWritePaths=/var/lib/nexora-review /data/agentfleet/nexora','/usr/bin/flock','ConditionPathIsDirectory=/var/lib/nexora-review/jobs'])
    assert.ok(unit.includes(s),s)
  assert.doesNotMatch(unit,/github-token|GH_TOKEN/)
})

test('installer stages pinned tools, rolls back on errors and never activates a project',()=>{
  const script = new URL('../install-nexora.sh',import.meta.url)
  const source = readFileSync(script,'utf8')
  execFileSync('bash',['-n',script.pathname])
  assert.match(source,/trap rollback EXIT/)
  assert.match(source,/sha512sum --check/)
  assert.match(source,/sha256sum --check/)
  assert.match(source,/^dotnet=8\.0\.\d+$/m)
  assert.match(source,/^pnpm=10\.\d+\.\d+$/m)
  assert.match(source,/^node=24\.\d+\.\d+$/m)
  assert.doesNotMatch(source,/systemctl (enable|start|restart)|mkdir.*\/jobs|\sNEXORA_PLAN=1/)
  assert.equal((source.match(/^(\w+)_hash=[a-f0-9]{128}$/gm)||[]).length,2)
  for (const name of ['nexora-review.service','nexora-review.timer','tg-gd2-native.service.d/nexora.conf']) {
    const unit = readFileSync(new URL('../../../systemd/'+name,import.meta.url),'utf8')
    assert.doesNotMatch(unit,/NEXORA_PLAN=1|github-token|GH_TOKEN/)
    if (name==='nexora-review.service') {
      assert.match(unit,/ConditionPathExists=\/var\/lib\/nexora-review\/start.json/)
      assert.match(unit,/LoadCredential=github-read:/)
    }
  }
})

test('waiting for the exact master tip does not burn the one start mark',async t=>{
  const {deps,job,jobs} = setup(t)
  save(join(jobs,job.id+'.json'),{...job,bases:{...job.bases,fe:'0'.repeat(40)}})
  await sweep(deps)
  assert.equal(existsSync(join(jobs,job.id+'.started')),false)
  assert.equal(existsSync(join(jobs,job.id+'.result')),false)
})

test('packages are loaded for the clean source only, builds see them read-only and the base of the style check is the source',async t=>{
  const {deps,job,calls} = setup(t)
  const build = deps.build
  const changed = []
  deps.build = async (dir,cmd)=>{
    if (cmd[1]==='lint:tokens') changed.push(execFileSync('/usr/bin/git',['diff','--name-only','HEAD'],{cwd:dir}).toString().trim())
    return build(dir,cmd)
  }
  assert.equal((await execute(job,deps)).state,'done')
  assert.deepEqual(calls.filter(x=>x.startsWith('packages')),['packages be','packages fe'])
  assert.ok(calls.indexOf('packages fe')<calls.indexOf('fix'))
  assert.deepEqual(changed,[FE])
  const body = readFileSync(new URL('../nexora-agent.sh',import.meta.url),'utf8')
  assert.match(body,/--overlay-src "\$cache\/\$store" --tmp-overlay/)
  assert.equal(body.match(/--bind "\$cache/g).length,1)
  deps.packages = async ()=>({code:1,out:''})
  const failed = setup(t)
  failed.deps.packages = deps.packages
  assert.match((await execute(failed.job,failed.deps)).reason,/thư viện/)
})

test('faults the source already had do not stop a fix, new ones go back to the Agent once', async t=>{
  const tsc = (...names) => ({code:names.length?2:0,out:'> tsc --noEmit\n'+names.map((n,i)=>`src/${n}(${i+3},7): error TS2322: Type x.\n  detail\n`).join('')})
  assert.deepEqual(faults('typecheck',tsc('a.tsx','b.ts').out),['src/a.tsx TS2322: Type x.','src/b.ts TS2322: Type x.'])
  assert.deepEqual(faults('test','\x1b[31m FAIL \x1b[39m src/a.test.ts > sum > adds\n⎯⎯ Unhandled Rejection ⎯⎯\n'),['src/a.test.ts > sum > adds','Unhandled Rejection'])
  const stray = text => faults('test',`⎯⎯⎯ Unhandled Errors ⎯⎯⎯\n\nVitest caught 1 unhandled error.\n\n⎯⎯⎯ Unhandled Rejection ⎯⎯⎯\n${text}\n ❯ src/a.ts:3:1\n`)
  assert.deepEqual(stray('Error: mất kết nối'),['Unhandled Rejection Error: mất kết nối'])
  assert.notDeepEqual(stray('TypeError: x'),stray('Error: mất kết nối'))
  assert.deepEqual(faults('build:staging','x(1,2): error TS1: y'),[])
  assert.deepEqual(faults('typecheck',"error TS2688: Cannot find type definition file for 'x'.\nsrc/a b.ts(1,2): error TS1: y\n"),
    ["TS2688: Cannot find type definition file for 'x'.",'src/a b.ts TS1: y'])
  assert.deepEqual(faults('typecheck',tsc('a.tsx').out+'  src/b.ts:1:2 - error TS1: y\n'),[])
  for (const [runs,state,known] of [[[tsc('a.tsx'),tsc('a.tsx')],'done',1],[[tsc('a.tsx'),tsc()],'done'],[[tsc('a.tsx'),tsc('a.tsx','a.tsx'),tsc('a.tsx')],'done',1],
    [[tsc(),tsc('n.ts'),tsc('n.ts')],'failed'],[[tsc('a.tsx'),{...tsc('a.tsx'),code:134}],'failed'],[[tsc('a.tsx'),{code:2,out:tsc('a.tsx').out+'?? error TS9'}],'failed'],[[{code:1,out:'crash'}],'failed']]) {
    const {job,deps,calls} = setup(t)
    const {build,ask} = deps
    let n = 0
    const hints = []
    deps.build = async (dir,cmd) => { await build(dir,cmd); return cmd[1]==='typecheck' ? runs[n++] : {code:0,out:''} }
    deps.ask = async (dir,phase,ctx) => { if (phase==='fix') hints.push(ctx.hint); return ask(dir,phase,ctx) }
    const out = await execute(job,deps)
    assert.equal(out.state,state,JSON.stringify(out))
    assert.equal(n,runs.length)
    if (state==='done') assert.equal(out.checks.fe.find(c=>c.name==='typecheck').known,known)
    if (runs.length===3) assert.match(hints[1],/src\/(a.tsx|n.ts) TS2322/)
    if (runs[2]?.code && state==='failed') assert.match(out.reason,/thêm lỗi: src\/n.ts/)
    if (runs.length===1) assert.match(out.reason,/mã gốc/)
  }
})

function advance(f, path, text, detached = false) {
  const cwd = join(f.root,'fe')
  const git = (...args)=>execFileSync('/usr/bin/git',args,{cwd}).toString().trim()
  put(join(cwd,path),text)
  git('add','.')
  const parent = detached ? [] : ['-p',f.job.bases.fe]
  const tip = git('-c','user.name=test','-c','user.email=test@localhost','commit-tree',git('write-tree'),...parent,'-m','next')
  git('update-ref','refs/remotes/origin/master',tip)
  return tip
}

test('R1: GĐ2 keeps the analysis parent only across descendant tips preserving every approved blob', async t=>{
  const {planHooks,REPOS} = await import('../nexora.mjs')
  for (const variant of ['unrelated','edited','rewritten']) {
    const f = setup(t)
    const {root,job,deps} = f
    const tips = {...job.bases}
    const hooks = planHooks(root,()=>({...tips}),()=>true,deps.mirror)
    save(join(root,'start.json'),{repo:REPOS.be.id,project_id:'legacy',generation:'a'.repeat(32),groups:[-10],floor:4,enabled_at:1})
    const ticketDir = join(root,'ticket')
    put(join(ticketDir,'TASK.md'),'x')
    const item = {ticketDir,task:{repo:REPOS.be.name,issueNumber:5,revSha:'9'.repeat(64)}}
    await hooks.beforeTicket(item)
    tips.fe = advance(f,variant==='edited'?FE:'private.txt','new',variant==='rewritten')
    put(join(ticketDir,'RESULT.md'),'report')
    save(join(ticketDir,'PLAN.json'),job.plan)
    await hooks.checkResult(item)
    const meta = join(ticketDir,'plan-meta.json')
    assert.equal(existsSync(meta),variant==='unrelated',variant)
    if (variant==='edited') assert.equal(item.planProblem,'Tệp đã duyệt vừa đổi trên master, cần phân tích lại')
    if (existsSync(meta)) assert.deepEqual(JSON.parse(readFileSync(meta)).bases,job.bases)
  }
})

test('R1: a busy master does not change the parent or the clean check tree', async t=>{
  const f = setup(t)
  advance(f,'private.txt','new')
  await sweep(f.deps)
  assert.ok(existsSync(join(f.jobs,f.id+'.result')))
  assert.equal(f.answer().state,'done')
  assert.notEqual(f.job.bases.fe,execFileSync('git',['--git-dir',f.deps.mirror('fe'),'rev-parse','origin/master']).toString().trim())
})

test('R1: edits to an approved file before or during the run prevent release',async t=>{
  for (const when of ['before','during','rewrite']) {
    const f = setup(t)
    if (when==='before') advance(f,FE,'changed')
    if (when==='rewrite') advance(f,'private.txt','another root',true)
    const observe = f.deps.observe
    f.deps.observe = async (...args)=>{
      if (when==='during' && args[2]==='after') advance(f,FE,'changed')
      return observe(...args)
    }
    const out = await execute(f.job,f.deps)
    assert.equal(out.state,'failed',when)
    if (when!=='rewrite') assert.equal(out.reason,'Tệp đã duyệt vừa đổi trên master, cần phân tích lại')
    assert.equal(out.files,undefined)
  }
})
