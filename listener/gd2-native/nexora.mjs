// The native runner imports this module only when its Nexora plan switch is on.
import { execFileSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { lstatSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { inOrder, Refused, ticketCancelled } from './microbig-workspace.mjs'
import { readPlan } from './read-plan.mjs'
import { holdsSecret } from './vendor-agent.mjs'

export const STATE = '/var/lib/nexora-review'
export const WORK = '/data/agentfleet/nexora'
export const REPOS = {
  be: { id: 1251871588, name: 'vlink-group/vlink-nexora', staging:'https://staging-api.nexoratouch.com', master:'https://api.nexoratouch.com' },
  fe: { id: 1256728928, name: 'vlink-group/vlink-nexora-fe', staging:'https://staging-web.nexoratouch.com', master:'https://nexoratouch.com' },
}
export const sha = data => createHash('sha256').update(data).digest('hex')
export const exact = (obj, names) => obj && Object.keys(obj).sort().join(' ') === names.split(' ').sort().join(' ')
export const secret = text => holdsSecret(text) || /-----BEGIN .*PRIVATE KEY-----|(?:password|api[_-]?key|secret|token)\s*[:=]\s*["']?[\w+/.-]{12,}|Bearer\s+[\w.-]{12,}/i.test(text)
export function need(ok, code = 'invalid', detail = 'Thiếu hoặc sai dữ liệu') {
  if (!ok) throw new Refused(code, detail)
}

export function read(file, max = 65536) {
  const stat = lstatSync(file)
  need(stat.isFile() && stat.nlink === 1 && stat.size <= max && stat.uid === process.getuid()
    && !(stat.mode & 0o022) && lstatSync(dirname(file)).isDirectory(), 'file')
  return new TextDecoder('utf-8', { fatal:true, ignoreBOM:true }).decode(readFileSync(file))
}
export function save(file, value) {
  const tmp = file + '.' + randomUUID()
  writeFileSync(tmp, Buffer.isBuffer(value) ? value : JSON.stringify(value) + '\n', { mode:0o600, flag:'wx' })
  renameSync(tmp, file)
}

// Check each segment before allowing an extension, including double extensions like x.sql.cs.
const forbidden = /^(?:migrations?|.*ModelSnapshot|sql|docker\w*|deploy(?:ment)?s?|infra(?:structure)?|ci|workflows?|appsettings\w*|settings|env|dependencies|lock|node_modules|package(?:s|-lock)?|pnpm-lock|yarn|obj|bin|tests?)(?:[.-]|$)|\.(?:lock|sql|env|tests?)(?:\.|$)/i
export function allowed(repo, path) {
  return typeof path === 'string' && path.length <= 250
    && (repo === 'be' ? /^backend\/.+\.cs$/.test(path) : repo === 'fe' && /^src\/.+\.(?:[jt]sx?|s?css)$/.test(path))
    && path.split('/').every(x => /^[a-zA-Z0-9_()[\]-][a-zA-Z0-9_.()[\]-]*$/.test(x) && !forbidden.test(x))
}

export const mirror = repo => '/data/repos/' + REPOS[repo].name.split('/')[1] + '/.git'
const git = (repo, ...args) => execFileSync('/usr/bin/git', ['--git-dir', mirror(repo), ...args],
  { env: { GIT_CONFIG_GLOBAL:'/dev/null', GIT_CONFIG_NOSYSTEM:'1' }, stdio:['ignore','pipe','ignore'], timeout:10000 })
export function master(repo) {
  const value = git(repo, 'rev-parse', '--verify', 'refs/remotes/origin/master^{commit}').toString().trim()
  need(/^[0-9a-f]{40}$/.test(value), 'base')
  return value
}
export function original(repo, base, path) {
  need(allowed(repo,path) && /^[a-f0-9]{40}$/.test(base))
  const entry = git(repo, '--literal-pathspecs','ls-tree','-l',base,'--',path).toString()
  const match = /^100644 blob ([a-f0-9]{40})\s+(\d+)\t/.exec(entry)
  need(match && Number(match[2]) <= 120000, 'scope')
  const text = new TextDecoder('utf-8', { fatal:true, ignoreBOM:true }).decode(git(repo,'cat-file','blob',match[1]))
  need(!text.includes('\0') && !secret(text),'secret')
  return text
}

export function validate(plan, exists = () => true) {
  need(exact(plan, 'status summary findings proposed checks questions options')
    && plan.status === 'ready' && plan.findings.length && !plan.questions.length
    && Array.isArray(plan.options) && plan.options.length <= 4
    && plan.options.every(x => typeof x === 'string' && x.trim() && x.length <= 1200), 'plan')
  const seen = new Set()
  for (const f of plan.findings) {
    need(exact(f,'repo path observation') && allowed(f.repo,f.path) && !seen.has(f.path) && exists(f),'scope')
    seen.add(f.path)
  }
}

const instructions = '\nNgoài RESULT.md, ghi PLAN.json riêng, không đăng, không chứa bí mật. Đọc bằng git show tại đúng mã master bên dưới, bản trên đĩa có thể cũ. '
  + 'Mẫu {"status":"ready","summary":"Nguyên nhân","findings":[{"repo":"fe","path":"src/x.ts","observation":"Lý do"}],"proposed":["Cách sửa"],"checks":["Cách kiểm"],"questions":[],"options":[]}. '
  + 'Chỉ chọn tối đa 6 tệp có thật trong fe/src hoặc be/backend, không sửa cấu trúc dữ liệu. Trong checks nêu đường dẫn trang, vai, chữ sai và chữ đúng cần đối chiếu. Tối đa 12 câu mỗi mục, 1200 ký tự mỗi câu, 4 lựa chọn. Còn câu hỏi thì dùng unclear.\n'

export function planHooks(state = STATE, tips = () => ({ be:master('be'), fe:master('fe') }),
  exists = (bases,f) => original(f.repo,bases[f.repo],f.path) !== undefined) {
  function eligible({task}) {
    try {
      const mark = JSON.parse(read(join(state,'start.json')))
      return exact(mark,'project_id repo generation groups floor enabled_at') && mark.project_id === 'legacy'
        && mark.repo === REPOS.be.id && Number.isSafeInteger(mark.floor) && mark.floor > 0
        && Number.isSafeInteger(mark.enabled_at) && mark.enabled_at>0 && mark.enabled_at*1000<=Date.now()
        && /^[a-f0-9]{32}$/.test(mark.generation) && Array.isArray(mark.groups) && mark.groups.length>0
        && mark.groups.every(g=>Number.isSafeInteger(g) && g<0)
        && task.repo === REPOS.be.name && task.issueNumber > mark.floor
    } catch { return false }
  }
  return {
    order: items => inOrder(state, items, x => x.task.issueNumber),
    cancelled: item => eligible(item) && ticketCancelled(state,item.task.issueNumber),
    revise(item) {
      if (!eligible(item)) return
      const { task } = item
      let answer
      try { answer = JSON.parse(read(join(state,'answers',task.issueNumber+'.json'))) }
      catch (err) { if (err.code === 'ENOENT') return; throw err }
      need(answer.number === task.issueNumber && Array.isArray(answer.items) && !secret(JSON.stringify(answer)))
      task.answers = answer.items
      task.revSha = sha(task.revSha + JSON.stringify([answer.refresh || '', answer.items]))
    },
    beforeTicket(item) {
      if (!eligible(item)) return
      const {ticketDir,task} = item
      item.taskSha = sha(read(join(ticketDir,'TASK.md'),4096))
      for (const file of ['PLAN.json','RESULT.md','plan-meta.json']) rmSync(join(ticketDir,file), { force:true })
      try { item.bases = tips() } catch { item.bases = null }
      item.extraPrompt = instructions + JSON.stringify(item.bases) + '\nTrả lời từ trang quản trị: ' + JSON.stringify(task.answers || [])
    },
    checkResult(item) {
      if (!item.extraPrompt) return
      const {ticketDir,task,bases} = item
      const result = read(join(ticketDir,'RESULT.md'), 1 << 20)
      need(!secret(result),'secret','Báo cáo chứa thông tin bí mật')
      const file = join(ticketDir,'PLAN.json')
      const meta = join(ticketDir,'plan-meta.json')
      rmSync(meta,{force:true})
      try {
        need(item.taskSha===sha(read(join(ticketDir,'TASK.md'),4096)),'task')
        const raw = read(file)
        if (secret(raw)) { rmSync(file); return }
        readPlan(ticketDir,{raw, validate: plan => validate(plan, f => exists(bases,f))})
        const after = tips()
        need(bases && ['be','fe'].every(repo => bases[repo] === after[repo]),'base')
        save(meta,{rev_sha:task.revSha,result_sha:sha(result),plan_sha:sha(raw),bases})
      } catch { /* A plan is optional for publication. Only a fresh receipt opens approval. */ }
    },
  }
}
