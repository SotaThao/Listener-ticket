import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

const START_MARKER = '<!-- gd2-native-result:start -->'
const END_MARKER = '<!-- gd2-native-result:end -->'

export function parseTaskMd(content) {
  const header = content.match(/^#\s+([^\s·]+)\s*·\s*(\w+)\s*·\s*#(\d+)\s*·\s*v(\d+)/m)
  if (!header) return null
  const sha = content.match(/<!--\s*([a-f0-9]{16,64})\s*-->/)
  return {
    repo: header[1],
    intent: header[2],
    issueNumber: Number(header[3]),
    revision: Number(header[4]),
    revSha: sha ? sha[1] : `v${header[4]}`,
  }
}

export async function publishTicketResult({
  ticketDir,
  task,
  ghToken,
  githubApiBase = 'https://api.github.com',
  provider = 'unknown',
}) {
  const resultPath = join(ticketDir, 'RESULT.md')
  if (!existsSync(resultPath)) throw new Error('missing_RESULT.md')
  const resultMd = readFileSync(resultPath, 'utf8').trim()
  if (!resultMd) throw new Error('empty_RESULT.md')
  if (!ghToken) throw new Error('missing_gh_token')

  const evDir = join(ticketDir, 'evidence')
  const pngs = existsSync(evDir) ? readdirSync(evDir).filter(f => /\.png$/i.test(f)).sort() : []
  const url = `${githubApiBase.replace(/\/$/, '')}/repos/${task.repo}/issues/${task.issueNumber}`
  const headers = {
    accept: 'application/vnd.github+json',
    authorization: `Bearer ${ghToken.trim()}`,
    'user-agent': 'gd2-native-runner/1.0',
    'content-type': 'application/json',
  }

  const getResp = await fetch(url, { headers, signal: AbortSignal.timeout(30000) })
  if (!getResp.ok) throw new Error(`github_get_${getResp.status}`)
  const issue = await getResp.json()
  const existingBody = issue.body || ''
  const revTag = `<!-- gd2-native-rev:${task.revSha} -->`
  if (existingBody.includes(revTag)) {
    return { skipped: true, reason: 'already_published', issueNumber: task.issueNumber }
  }

  const evNote = pngs.length
    ? `\n\n_Ảnh bằng chứng trên gateway (\`${ticketDir}/evidence/\`): ${pngs.map(f => `\`${f}\``).join(', ')}_`
    : ''
  const block = [START_MARKER, revTag, `<!-- gd2-native-provider:${provider} -->`, '---', resultMd + evNote, END_MARKER].join('\n')

  const re = new RegExp(`${START_MARKER}[\\s\\S]*?${END_MARKER}`)
  const nextBody = re.test(existingBody)
    ? existingBody.replace(re, block)
    : (existingBody.trimEnd() ? existingBody.trimEnd() + '\n\n' : '') + block + '\n'

  const patchResp = await fetch(url, {
    method: 'PATCH',
    headers,
    body: JSON.stringify({ body: nextBody }),
    signal: AbortSignal.timeout(30000),
  })
  if (!patchResp.ok) {
    const errText = await patchResp.text().catch(() => '')
    throw new Error(`github_patch_${patchResp.status}: ${errText.slice(0, 200)}`)
  }
  return { published: true, issueNumber: task.issueNumber, revSha: task.revSha, screenshots: pngs.length }
}
