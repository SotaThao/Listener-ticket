// Pin the same request shapes observed by the T2.G issue and reply runs.
import { createHash } from 'node:crypto'

export const git='https://github.com'
export const s3='https://github-production-user-asset-6210df.s3.amazonaws.com'
export const must=x=>{if(!x)throw Error()}
export const safe=u=>u.protocol==='https:' && !u.port && !u.hash && !u.username && !u.password
export const hex=x=>typeof x==='string' && /^[a-f0-9]{64}$/.test(x)
const exact=(x,keys)=>x && Object.getPrototypeOf(x)===Object.prototype &&
  Object.keys(x).length===keys.length && keys.every(k=>Object.hasOwn(x,k))
const hash=x=>createHash('sha256').update(JSON.stringify(x)).digest('hex')
const node=x=>typeof x==='string' && /^[A-Za-z0-9_=-]{5,180}$/.test(x)

export function submit(r,u,{plan,draft,pins}) {
  if(plan.kind==='gd2'){
    must(plan.mode==='save' && safe(u) && u.origin===git && r.method()==='PATCH' &&
      u.pathname==='/'+plan.repo+'/issues/'+plan.issue+'/body' &&
      u.search==='?queryId=b411bace27cdbc90397fc8a7d2ee07d421fc94f234bb2650d28cf10a28f53523' &&
      /^application\/json(?:;\s*charset=utf-8)?$/i.test(r.headers()['content-type']))
    const bytes=r.postDataBuffer()
    must(bytes && bytes.length<=524288)
    const body=JSON.parse(bytes.toString('utf8'))
    must(bytes.equals(Buffer.from(JSON.stringify(body))) && exact(body,['input']) &&
      exact(body.input,['id','body','bodyVersion']) && node(plan.node) && hex(plan.version) &&
      body.input.id===plan.node && body.input.bodyVersion===plan.version &&
      body.input.body===draft.body && draft.body.startsWith(plan.marker+'\n'))
    return
  }
  must(safe(u) && u.origin===git && r.method()==='POST' &&
    /^application\/json(?:;\s*charset=utf-8)?$/i.test(r.headers()['content-type']))
  const b=r.postDataBuffer()
  must(b && b.length<=524288 && /^\?queryId=[a-f0-9]{64}$/.test(u.search))
  const q=JSON.parse(b.toString('utf8')), query=u.search.slice(9), x=q.input
  must(b.equals(Buffer.from(JSON.stringify(q))) && x?.body===draft.body && draft.body.includes(plan.marker))
  if(plan.kind==='issue') {
    must(u.pathname==='/_ghui/issues' && exact(q,['input','fetchParent']) && q.fetchParent===false)
    must(exact(x,['repositoryId','title','body','labelIds','issueFields','isDuplicated','parentIssueId','clientMutationId']))
    must(x.title===draft.title && node(x.repositoryId) && Array.isArray(x.labelIds) && x.labelIds.every(node))
    must(x.labelIds.length===plan.labels.length && x.issueFields===null && x.isDuplicated===false && x.parentIssueId===null)
    must(typeof x.clientMutationId==='string' && /^[a-zA-Z0-9._:-]{36}$/.test(x.clientMutationId))
    must(hash([u.pathname,query,x.repositoryId,x.labelIds])===pins.issue)
  } else {
    must(plan.kind==='append' && u.pathname==='/'+plan.repo+'/issues/'+plan.issue+'/comments.json')
    must(exact(q,['input']) && exact(x,['body']) && query===pins.append)
  }
}

export async function upload(r,u,a,step,id,mimes) {
  const bytes=r.postDataBuffer(), type=r.headers()['content-type']
  must(bytes && bytes.length<12*1024*1024 && /^multipart\/form-data\s*;/i.test(type))
  const f=await new Response(bytes,{headers:{'content-type':type}}).formData()
  const scalar=k=>{const v=f.getAll(k);must(v.length===1 && typeof v[0]==='string');return v[0]}
  must(!f.has('_method') && r.method()===(step==='confirm'?'PUT':'POST'))
  if(step==='policy') {
    must(u.href===git+'/upload/policies/assets' && scalar('repository_id')===id)
    must(scalar('name')==='sample.'+a.ext && scalar('size')===String(a.bytes.length) && scalar('content_type')===mimes[a.ext])
    must([...f.values()].every(v=>typeof v==='string'))
  } else if(step==='asset') {
    must(u.href===a.dest && f.getAll('file').length===1 && typeof f.get('file')!=='string')
    must([...f.keys()].length===Object.keys(a.fields).length+1)
    for(const [k,v] of Object.entries(a.fields)) must(k!=='file' && scalar(k)===v)
    must(Buffer.from(await f.get('file').arrayBuffer()).equals(a.bytes))
  } else must(step==='confirm' && u.href===a.confirm && [...f.keys()].length===1 && scalar('authenticity_token'))
}

export function advance(a,step,status,p) {
  must(a.step==='busy' && status>=200 && status<300)
  if(step==='policy') {
    must([200,201].includes(status))
    const dest=new URL(p.upload_url), confirm=new URL(p.asset_upload_url,git)
    must(safe(dest) && dest.origin===s3 && safe(confirm) && confirm.origin===git &&
      !confirm.search && /^\/upload\/assets\/[1-9]\d*$/.test(confirm.pathname))
    must(p.form && Object.getPrototypeOf(p.form)===Object.prototype && Object.keys(p.form).length)
    Object.assign(a,{dest:dest.href,confirm:confirm.href,fields:p.form,step:'asset'})
  } else if(step==='asset') {must(status===204);a.step='confirm'}
  else {must(['confirm','submit'].includes(step));a.step='done'}
}
