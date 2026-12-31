import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const START_MARKER = '<!-- gd2-native-result:start -->'
const END_MARKER = '<!-- gd2-native-result:end -->'
const LEGACY_GD2_RE = /\n*<!--\s*tg-gd2:start\s*-->[\s\S]*?<!--\s*tg-gd2:end\s*-->\n*/g
const NATIVE_GD2_RE = /\n*<!--\s*gd2-native-result:start\s*-->[\s\S]*?<!--\s*gd2-native-result:end\s*-->\n*/g
const ASSET_RE = /https:\/\/github\.com\/user-attachments\/assets\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/
const EXACT_ASSET_RE = /^https:\/\/github\.com\/user-attachments\/assets\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/
const DEFAULT_GH_SESSION = process.env.GD2_GITHUB_SESSION || '/run/tg-gd2/writer.json'
const DEFAULT_PW_MODULE = process.env.GD2_PLAYWRIGHT_MODULE || '/opt/agentfleet/gd2/node_modules/playwright'

export function isTrustedEvidenceUrl(url) {
  return typeof url === 'string' && EXACT_ASSET_RE.test(url)
}

function writeJsonAtomic(filePath, data) {
  const tmp = `${filePath}.tmp.${process.pid}`
  writeFileSync(tmp, JSON.stringify(data, null, 2) + '\n', { mode: 0o600 })
  renameSync(tmp, filePath)
}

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

function loadPlaywright() {
  const req = createRequire(import.meta.url)
  for (const candidate of [DEFAULT_PW_MODULE, 'playwright']) {
    try { return req(candidate) } catch {}
  }
  return null
}

function describeUploadError(code) {
  if (code === 'missing_github_session') return 'Thiếu phiên GitHub writer.json (/run/tg-gd2/writer.json)'
  if (code === 'github_session_expired' || code === 'github_page_404' || code === 'github_page_401' || code === 'github_page_403') {
    return `Phiên GitHub writer.json đã hết hạn hoặc không vào được ticket (${code}) — cần gia hạn writer.json`
  }
  if (code === 'missing_playwright') return 'Không tìm thấy Playwright để mở trình duyệt tải ảnh'
  return String(code || 'upload_failed')
}

export async function uploadEvidenceImages({
  ticketDir,
  task,
  pngs,
  githubSession = DEFAULT_GH_SESSION,
  requireUpload = false,
  signal,
  guard,
}) {
  if (!pngs.length) return []

  const evDir = join(ticketDir, 'evidence')
  const logsDir = join(ticketDir, 'logs')
  mkdirSync(logsDir, { recursive: true })
  const cachePath = join(logsDir, 'uploaded-images.json')
  let cache = {}
  if (existsSync(cachePath)) {
    try { cache = JSON.parse(readFileSync(cachePath, 'utf8')) || {} } catch {}
  }

  const items = pngs.map(name => {
    const filePath = join(evDir, name)
    const buf = readFileSync(filePath)
    const digest = createHash('sha256').update(buf).digest('hex')
    const cachedUrl = isTrustedEvidenceUrl(cache[digest]) ? cache[digest] : null
    return { name, filePath, buf, digest, url: cachedUrl, method: cachedUrl ? 'cache' : null }
  })

  const pending = items.filter(it => !it.url)
  if (!pending.length) return items.map(({ name, url, method }) => ({ name, url, method }))

  if (!githubSession || !existsSync(githubSession)) {
    if (requireUpload) throw new Error(describeUploadError('missing_github_session'))
    return items.filter(it => it.url).map(({ name, url, method }) => ({ name, url, method }))
  }
  const pw = loadPlaywright()
  if (!pw?.chromium) {
    if (requireUpload) throw new Error(describeUploadError('missing_playwright'))
    return items.filter(it => it.url).map(({ name, url, method }) => ({ name, url, method }))
  }

  const browser = await pw.chromium.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  })
  const stop = () => browser.close().catch(() => {})
  signal?.addEventListener('abort', stop, { once: true })
  let cacheDirty = false
  try {
    guard?.()
    const context = await browser.newContext({ storageState: githubSession })
    const page = await context.newPage()
    const issueUrl = `https://github.com/${task.repo}/issues/${task.issueNumber}`
    const resp = await page.goto(issueUrl, { waitUntil: 'domcontentloaded', timeout: 30000 })
    if (!resp || resp.status() !== 200) throw new Error(describeUploadError(`github_page_${resp?.status() || 'none'}`))
    if (/\/login(?:\?|$)/i.test(page.url())) throw new Error(describeUploadError('github_session_expired'))

    const textarea = page.locator('main textarea:visible:not([placeholder="Add a title" i])').last()
    await textarea.waitFor({ state: 'visible', timeout: 20000 })
    const scope = textarea.locator('xpath=ancestor::*[self::form or self::main][1]')

    for (const item of pending) {
      await textarea.fill('')
      const fileInput = scope.locator('input[type=file]').last()
      if (await fileInput.count()) {
        guard?.()
        await fileInput.setInputFiles({ name: item.name, mimeType: 'image/png', buffer: item.buf })
      } else {
        const btn = scope.getByRole('button', { name: /Paste, drop, or click to add files/i }).last()
        const [chooser] = await Promise.all([page.waitForEvent('filechooser'), btn.click()])
        guard?.()
        await chooser.setFiles({ name: item.name, mimeType: 'image/png', buffer: item.buf })
      }
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('main textarea')).some(el => el.value.includes('/user-attachments/assets/')),
        null,
        { timeout: 60000 },
      )
      const val = await textarea.inputValue()
      const m = val.match(ASSET_RE)
      if (!m) throw new Error(`upload_missing_url:${item.name}`)
      item.url = m[0]
      item.method = 'user-attachments'
      cache[item.digest] = item.url
      cacheDirty = true
      await textarea.fill('')
    }
  } finally {
    if (cacheDirty) writeJsonAtomic(cachePath, cache)
    signal?.removeEventListener('abort', stop)
    await browser.close()
  }

  return items.filter(it => it.url).map(({ name, url, method }) => ({ name, url, method }))
}

function renderEvidenceSection(rawEvBody, uploaded, pngs, ticketDir) {
  const urlMap = new Map()
  for (const { name, url } of uploaded) {
    urlMap.set(name, url)
    urlMap.set(name.toLowerCase(), url)
  }
  const embedded = new Set()
  const lines = []

  if (rawEvBody) {
    for (const rawLine of rawEvBody.split('\n')) {
      let line = rawLine
      const lineMatched = []

      // Replace local markdown image references directly: ![alt](evidence/01-foo.png) -> ![alt](url)
      line = line.replace(/!\[([^\]]*)\]\((?:\.?\/?evidence\/)?([^)\s/]+\.png)\)/gi, (full, alt, file) => {
        const url = urlMap.get(file) || urlMap.get(file.toLowerCase())
        if (!url) return full
        embedded.add(file.toLowerCase())
        return `![${alt || file}](${url})`
      })

      // Match all backticked `evidence/01-foo.png` or `01-foo.png` references on the line
      line = line.replace(/`(?:\.?\/?evidence\/)?([^`\s/]+\.png)`/gi, (full, file) => {
        const url = urlMap.get(file) || urlMap.get(file.toLowerCase())
        if (!url) return full
        lineMatched.push({ file, url })
        return `\`${file}\``
      })

      // Match bare evidence/01-foo.png (outside URLs and backticks)
      line = line.replace(/(?<![A-Za-z0-9/:.`-])(?:\.?\/?evidence\/)([A-Za-z0-9._-]+\.png)\b/gi, (full, file) => {
        const url = urlMap.get(file) || urlMap.get(file.toLowerCase())
        if (!url) return full
        lineMatched.push({ file, url })
        return `\`${file}\``
      })

      lines.push(line)
      for (const { file, url } of lineMatched) {
        if (!embedded.has(file.toLowerCase())) {
          lines.push(`  ![${file}](${url})`)
          embedded.add(file.toLowerCase())
        }
      }
    }
  }

  for (const { name, url } of uploaded) {
    if (!embedded.has(name.toLowerCase())) {
      lines.push(`- \`${name}\`\n  ![${name}](${url})`)
      embedded.add(name.toLowerCase())
    }
  }

  if (!lines.length && pngs.length) {
    return `_Ảnh bằng chứng trên gateway (\`${ticketDir}/evidence/\`): ${pngs.map(f => `\`${f}\``).join(', ')}_`
  }
  return lines.join('\n').trim() || '(chưa có ảnh bằng chứng)'
}

export function formatUnifiedResult({ resultMd, intent = 'bug', uploaded = [], pngs = [], ticketDir = '' }) {
  const text = resultMd.replace(/\r\n/g, '\n').trim()
  const sec2Title = intent === 'task' ? '### 2. Việc cần làm' : intent === 'feedback' ? '### 2. Phản hồi / Đề xuất' : '### 2. Lỗi'

  // Case A: RESULT.md already follows unified 1-2-3-4 template (starts with ### 1. Tóm tắt)
  if (/^###\s*1\.\s*Tóm tắt/m.test(text)) {
    const evRe = /(###\s*3\.\s*Minh họa\s*\/\s*Evidence\s*\n)([\s\S]*?)(?=\n###\s*4\.|$)/
    if (evRe.test(text)) {
      return text.replace(evRe, (_, head, body) => `${head}${renderEvidenceSection(body.trim(), uploaded, pngs, ticketDir)}\n`)
    }
    const extra = renderEvidenceSection('', uploaded, pngs, ticketDir)
    return `${text}\n\n### 3. Minh họa / Evidence\n${extra}`
  }

  // Case B: Legacy RESULT.md (# Kết quả kiểm chứng GĐ2 + ## sections) -> normalize cleanly into 1-2-3-4
  const sections = []
  let current = { heading: '_intro', body: [] }
  for (const line of text.split('\n')) {
    const m = line.match(/^##\s+(.+)$/)
    if (m) {
      sections.push({ heading: current.heading, body: current.body.join('\n').trim() })
      current = { heading: m[1].trim(), body: [] }
    } else if (!/^#\s+Kết quả kiểm chứng GĐ2/i.test(line)) {
      current.body.push(line)
    }
  }
  sections.push({ heading: current.heading, body: current.body.join('\n').trim() })

  const pick = re => sections.filter(s => re.test(s.heading)).map(s => s.body).filter(Boolean).join('\n\n')
  const intro = pick(/^_intro$/)
  const summary = pick(/tóm tắt/i)
  const steps = pick(/các bước|quan sát/i)
  const code = pick(/đối chiếu|mã nguồn|docs/i)
  const evidence = pick(/bằng chứng|minh họa|evidence/i)
  const clarify = pick(/chưa xác minh|cần làm rõ|đề xuất/i)

  const usedRe = /^(_intro)$|tóm tắt|các bước|quan sát|đối chiếu|mã nguồn|docs|bằng chứng|minh họa|evidence|chưa xác minh|cần làm rõ|đề xuất/i
  const other = sections.filter(s => !usedRe.test(s.heading) && s.body).map(s => `#### ${s.heading}\n${s.body}`).join('\n\n')

  const sec1 = [intro, summary].filter(Boolean).join('\n\n') || text
  const sec2Parts = []
  if (steps) sec2Parts.push(`#### Các bước thực hiện & Quan sát thực tế\n${steps}`)
  if (code) sec2Parts.push(`#### Đối chiếu mã nguồn & Business DOCS\n${code}`)
  if (other) sec2Parts.push(other)
  const sec2 = sec2Parts.join('\n\n') || '(xem mục Tóm tắt)'
  const sec3 = renderEvidenceSection(evidence, uploaded, pngs, ticketDir)
  const sec4 = clarify || 'Không còn điểm cần làm rõ.'

  return [
    '### 1. Tóm tắt',
    sec1,
    '',
    sec2Title,
    sec2,
    '',
    '### 3. Minh họa / Evidence',
    sec3,
    '',
    '### 4. Cần làm rõ',
    sec4,
  ].join('\n').trim()
}

export function composeIssueBody({ existingBody = '', formattedMd, revTag, provider, admin = false }) {
  const normalized = existingBody.replace(/\r\n/g, '\n')
  // Preserve leading GĐ1 Telegram tracking comment (e.g. <!-- tg:-1003936738808:64 -->)
  const tgMatch = normalized.match(/^(<!--\s*tg:[^>]+-->)\s*\n?/)
  const tgTag = tgMatch ? tgMatch[1] : ''

  // Strip legacy Python GĐ2 and previous native GĐ2 blocks before extracting preserved footer/original
  const cleaned = normalized.replace(LEGACY_GD2_RE, '\n').replace(NATIVE_GD2_RE, '\n')

  // Preserve original Telegram message archive (<details>...</details>) and GĐ1 footer (--- \n <sub>...</sub>)
  let tail = ''
  const detailsIdx = cleaned.indexOf('<details>')
  if (detailsIdx !== -1) {
    tail = cleaned.slice(detailsIdx).trim()
  } else {
    const subIdx = cleaned.search(/\n---\s*\n<sub>/)
    if (subIdx !== -1) tail = cleaned.slice(subIdx).trim()
  }

  const gd2Block = [
    START_MARKER,
    revTag,
    `<!-- gd2-native-provider:${provider} -->`,
    formattedMd,
    END_MARKER,
  ].join('\n')

  if (admin) {
    // The primary body (including the Admin source marker) is bound to the Listener receipt.
    const primary = normalized.split(START_MARKER)[0].trimEnd()
    return primary + '\n\n' + gd2Block + '\n'
  }
  return [tgTag, gd2Block, tail].filter(Boolean).join('\n\n') + '\n'
}

export async function publishTicketResult({
  ticketDir,
  task,
  ghToken,
  githubApiBase = 'https://api.github.com',
  githubSession = DEFAULT_GH_SESSION,
  requireUpload = false,
  upload = uploadEvidenceImages,
  provider = 'unknown',
  force = false,
  receipt = false,
  evidenceNote = ticketDir,
  signal, guard,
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

  const timeout = () => signal ? AbortSignal.any([signal, AbortSignal.timeout(30000)]) : AbortSignal.timeout(30000)
  guard?.()
  const getResp = await fetch(url, { headers, signal: timeout() })
  if (!getResp.ok) throw new Error(`github_get_${getResp.status}`)
  const issue = await getResp.json()
  guard?.()
  task.verifyAdmin?.(issue)
  const existingBody = issue.body || ''
  if (!task.verifyAdmin && existingBody.startsWith('<!-- admin:')) throw new Error('unverified_admin_source')
  const revTag = `<!-- gd2-native-rev:${task.revSha} -->`
  if (!force && existingBody.includes(revTag)) {
    return { skipped: true, reason: 'already_published', issueNumber: task.issueNumber }
  }

  let uploaded = []
  let uploadError = null
  if (pngs.length) {
    try {
      uploaded = await upload({
        ticketDir,
        task,
        pngs,
        githubSession,
        requireUpload,
        signal,
        guard,
      })
    } catch (err) {
      if (requireUpload) {
        throw new Error(`Không thể tải ảnh minh chứng lên GitHub: ${err.message}`)
      }
      uploadError = err.message
      console.error(`[gd2-native] Image upload fallback for #${task.issueNumber}: ${err.message}`)
    }
    if (requireUpload && uploaded.length < pngs.length) {
      throw new Error(`Không thể tải đủ ảnh minh chứng lên GitHub (${uploaded.length}/${pngs.length})`)
    }
  }

  const methods = [...new Set(uploaded.map(item => item.method).filter(Boolean))]
  const uploadMethod = !methods.length ? null : methods.length === 1 ? methods[0] : 'mixed'

  const formattedMd = formatUnifiedResult({ resultMd, intent: task.intent, uploaded, pngs, ticketDir: evidenceNote })
  const nextBody = composeIssueBody({ existingBody, formattedMd, revTag, provider, admin: Boolean(task.verifyAdmin) })

  guard?.()
  const patchResp = await fetch(url, {
    method: 'PATCH',
    headers,
    body: JSON.stringify({ body: nextBody }),
    signal: timeout(),
  })
  if (!patchResp.ok) {
    const errText = await patchResp.text().catch(() => '')
    throw new Error(`github_patch_${patchResp.status}: ${errText.slice(0, 200)}`)
  }
  return {
    published: true,
    ...(receipt ? { task_sha: receipt, body_sha: createHash('sha256').update(nextBody).digest('hex') } : {}),
    issueNumber: task.issueNumber,
    revSha: task.revSha,
    screenshots: pngs.length,
    uploadedImages: uploaded.length,
    ...(uploadMethod ? { uploadMethod } : {}),
    ...(uploadError ? { uploadError } : {}),
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const idx = process.argv.indexOf('--republish')
  if (idx !== -1 && process.argv[idx + 1]) {
    const ticketDir = process.argv[idx + 1]
    const task = parseTaskMd(readFileSync(join(ticketDir, 'TASK.md'), 'utf8'))
    if (!task) throw new Error('invalid_TASK.md')
    let ghToken = process.env.GH_TOKEN || ''
    if (!ghToken && task.repo === 'PersonalProjectJob/microbig') {
      const routesPath = process.env.MICROBIG_ROUTES || '/var/lib/agentfleet/tg/project-routes.json'
      if (existsSync(routesPath)) {
        const item = JSON.parse(readFileSync(routesPath, 'utf8')).projects?.find(p => p.repo === task.repo && p.mode === 'live')
        if (item?.token) ghToken = item.token
      }
    }
    if (!ghToken) {
      const secretsDir = process.env.GD2_SECRETS_DIR || '/etc/tg-triage/secrets'
      ghToken = readFileSync(join(secretsDir, 'gh-token'), 'utf8').trim()
    }
    const isMicrobig = task.repo === 'PersonalProjectJob/microbig'
    const requireUpload = isMicrobig || process.argv.includes('--require-upload')
    let provider = 'republish'
    const progFile = join(ticketDir, 'logs', 'progress.json')
    if (existsSync(progFile)) {
      try {
        const p = JSON.parse(readFileSync(progFile, 'utf8'))
        if (p?.provider && p?.model) provider = `${p.provider}:${p.model}`
      } catch {}
    }
    const res = await publishTicketResult({
      ticketDir,
      task,
      ghToken,
      provider,
      force: true,
      requireUpload,
    })
    console.log(JSON.stringify(res))
  }
}
