// On-demand Agent price checker for Listener Admin (replaces Python urllib polling).
// Triggered by tg-model-prices.path whenever Admin writes /run/tg-triage-admin/prices-asked.
// Runs the configured Agent CLI inside microbig-sandbox.sh, validates the returned pricing JSON,
// and publishes bounded results to /run/tg-model-prices/prices.json.
import { appendFileSync, chmodSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, unlinkSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { randomBytes } from 'node:crypto'
import { isLoginError, isQuotaError, splitModel, vendorName } from './codex-agent.mjs'
import { helps, MODELS, PRICE_AGENT, priceAgentModels, SETTINGS } from './stage-settings.mjs'
import { holdsSecret, runAgent } from './vendor-agent.mjs'

export const DEFAULT_ASKED = '/run/tg-triage-admin/prices-asked'
export const DEFAULT_OUTPUT = '/run/tg-model-prices/prices.json'
export const DEFAULT_USAGE = '/var/lib/microbig-review/price-check-usage.jsonl'
export const DEFAULT_WORK_ROOT = '/data/agentfleet/microbig/work'

const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._:@~-]*(?:\/[A-Za-z0-9._:@~-]+)*$/
const PLATFORM_RE = /^[a-z][a-z0-9_-]{0,30}$/
const MAX_MODELS = 60
const MAX_AMOUNT = 100000
const MAX_URL = 512
const DEFAULT_TIMEOUT_MS = 240_000

export function validModel(name) {
  return typeof name === 'string' && name.length >= 1 && name.length <= 128
    && MODEL_RE.test(name) && !name.split('/').some(part => part === '.' || part === '..')
}

export function validAmount(value) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= MAX_AMOUNT
}

export function validHttpsUrl(value) {
  if (typeof value !== 'string' || !value || value.length > MAX_URL) return false
  if (/[\s\\<>"\x00-\x1f\x7f]/.test(value)) return false
  let parsed
  try { parsed = new URL(value) } catch { return false }
  if (parsed.protocol !== 'https:' || !parsed.hostname || parsed.username || parsed.password) return false
  if (parsed.port === '0') return false
  if (!/^[A-Za-z0-9.-]+$/.test(parsed.hostname)) return false
  return parsed.hostname.split('.').every(part => part && !part.startsWith('-') && !part.endsWith('-'))
}

export function formatAgentLabel(choice) {
  const { provider, model } = splitModel(choice?.model || '')
  const effort = choice?.effort ? ` · ${choice.effort}` : ''
  return `${provider === 'codex' ? 'Codex' : vendorName(provider)} · ${model}${effort}`
}

export function parseRequest(raw) {
  let data
  try { data = JSON.parse(raw) } catch { return null }
  if (!data || typeof data !== 'object' || Array.isArray(data)) return null
  const id = typeof data.id === 'string' && /^[a-f0-9]{8,64}$/.test(data.id) ? data.id : null
  const askedAt = typeof data.asked_at === 'number' && Number.isFinite(data.asked_at) ? Math.floor(data.asked_at) : Math.floor(Date.now() / 1000)
  if (!id || !Array.isArray(data.models) || !data.models.length || data.models.length > MAX_MODELS) return null
  const seen = new Set()
  const models = []
  for (const entry of data.models) {
    if (!entry || typeof entry !== 'object' || !validModel(entry.model) || seen.has(entry.model)) continue
    seen.add(entry.model)
    const platform = typeof entry.platform === 'string' && PLATFORM_RE.test(entry.platform) && entry.platform !== 'ollama' ? entry.platform : null
    const current = Array.isArray(entry.current) && entry.current.length === 3 && entry.current.every(v => v === null || validAmount(v)) ? entry.current : null
    models.push({ model: entry.model, platform, missing: Boolean(entry.missing), current })
  }
  return models.length ? { id, asked_at: askedAt, models } : null
}

export function buildPrompt(models) {
  const lines = models.map(m => {
    const cur = m.current ? `giá hiện tại [${m.current.join(', ')}]` : 'CHƯA CÓ GIÁ'
    const plat = m.platform ? `platform gợi ý: ${m.platform}` : 'tự xác định platform (vd: openai, anthropic, google, deepseek)'
    return `- ${m.model} (${cur}; ${plat})`
  }).join('\n')
  return [
    'Bạn là Agent kiểm tra giá API công khai cho bảng chi phí Listener Admin.',
    'Nhiệm vụ: tra cứu giá API chính thức MỚI NHẤT (tính bằng USD cho 1 triệu token: [input, cache_read, output]) cho CHÍNH XÁC danh sách model dưới đây:',
    lines,
    '',
    'Quy tắc bắt buộc:',
    '1. Bạn được dùng shell (`curl -fsSL`) để kiểm tra nguồn công khai thật: trang giá chính thức của hãng (openai.com, anthropic.com, ai.google.dev, api-docs.deepseek.com...) hoặc danh mục công khai https://models.dev/api.json và https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json.',
    '2. Giá tính theo USD / 1.000.000 token (standard/peak pricing). Lưu ý LiteLLM lưu giá theo 1 token nên phải nhân 1.000.000. Với DeepSeek hãy ghi giá giờ cao điểm (standard).',
    '3. Nếu một model không có thông tin giá đáng tin cậy từ nguồn công khai, TUYỆT ĐỐI KHÔNG đoán bừa — đưa tên model vào mảng `not_found`.',
    '4. `platform` chỉ dùng chữ thường `[a-z][a-z0-9_-]{0,30}` (ưu tiên: `openai`, `anthropic`, `google`, `deepseek`, `openrouter`, `moonshotai`). `source` phải là URL `https://` hợp lệ dẫn tới nơi tra cứu.',
    '5. Lưu kết quả JSON vào tệp `prices-result.json` trong thư mục làm việc hiện tại VÀ in lại cùng khối JSON giữa hai dòng đánh dấu sau (không thêm văn bản bên trong khối):',
    'PRICE_JSON_START',
    '{"results":{"<ten-model>":{"platform":"anthropic","prices":[3.0,0.3,15.0],"source":"https://www.anthropic.com/pricing"}},"not_found":[]}',
    'PRICE_JSON_END',
  ].join('\n')
}

export function collectReplyText(ticketDir, outcome) {
  const candidates = []
  const file = join(ticketDir, 'prices-result.json')
  if (existsSync(file)) {
    try { candidates.push(readFileSync(file, 'utf8')) } catch { /* fall back to trace/stdout */ }
  }
  if (Array.isArray(outcome?.trace_steps)) {
    for (let i = outcome.trace_steps.length - 1; i >= 0; i--) {
      const step = outcome.trace_steps[i]
      if (!step) continue
      if (step.kind === 'message' || step.subtype === 'agent_message') {
        const text = step.text || step.result || step.summary || ''
        if (text) candidates.push(String(text))
      }
    }
  }
  for (const field of [outcome?.finalMessage, outcome?.text, outcome?.output, outcome?.stdout]) {
    if (typeof field === 'string' && field.trim()) candidates.push(field)
  }
  return candidates
}

export function extractPriceJson(text) {
  if (typeof text !== 'string' || !text.trim()) return null
  const marked = /PRICE_JSON_START\s*([\s\S]*?)\s*PRICE_JSON_END/.exec(text)
  const candidates = []
  if (marked) candidates.push(marked[1].trim())
  const fenced = [...text.matchAll(/```(?:json)?\s*([\s\S]*?)\s*```/gi)].map(m => m[1].trim())
  candidates.push(...fenced.reverse())
  const trimmed = text.trim()
  if (trimmed.startsWith('{') && trimmed.endsWith('}')) candidates.push(trimmed)
  for (const raw of candidates) {
    try {
      const parsed = JSON.parse(raw)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed) && (parsed.results || parsed.not_found)) {
        return parsed
      }
    } catch { /* try next */ }
  }
  return null
}

export function validateAgentOutput(parsed, requestedModels) {
  const allowed = new Set(requestedModels.map(m => m.model))
  const results = {}
  const rawResults = parsed?.results && typeof parsed.results === 'object' && !Array.isArray(parsed.results) ? parsed.results : {}
  for (const [model, entry] of Object.entries(rawResults)) {
    if (!allowed.has(model) || !validModel(model) || !entry || typeof entry !== 'object') continue
    const platform = typeof entry.platform === 'string' ? entry.platform.trim().toLowerCase() : ''
    if (!PLATFORM_RE.test(platform) || platform === 'ollama') continue
    const prices = entry.prices
    if (!Array.isArray(prices) || prices.length !== 3) continue
    if (!validAmount(prices[0]) || !(prices[1] === null || validAmount(prices[1])) || !validAmount(prices[2])) continue
    const source = typeof entry.source === 'string' ? entry.source.trim() : ''
    if (!validHttpsUrl(source) || holdsSecret(source)) continue
    results[model] = {
      platform,
      prices: [Number(prices[0]), prices[1] === null ? null : Number(prices[1]), Number(prices[2])],
      source,
    }
  }
  const notFound = []
  const rawMissing = Array.isArray(parsed?.not_found) ? parsed.not_found : []
  for (const name of rawMissing) {
    if (allowed.has(name) && !(name in results) && !notFound.includes(name)) notFound.push(name)
  }
  for (const name of allowed) {
    if (!(name in results) && !notFound.includes(name)) notFound.push(name)
  }
  return { results, not_found: notFound }
}

export function classifyError(error) {
  const text = String(error?.reason || error?.message || '')
  if (isQuotaError(text)) return 'quota'
  if (isLoginError(text)) return 'login'
  if (/timeout|timed out|abort/i.test(text)) return 'timeout'
  return 'failed'
}

export function atomicWriteJson(target, value, mode = 0o644) {
  mkdirSync(dirname(target), { recursive: true })
  const tmp = join(dirname(target), `.prices-${randomBytes(8).toString('hex')}.tmp`)
  try {
    writeFileSync(tmp, JSON.stringify(value), { encoding: 'utf8', mode })
    chmodSync(tmp, mode)
    renameSync(tmp, target)
  } finally {
    try { unlinkSync(tmp) } catch { /* already moved */ }
  }
}

function readExisting(path) {
  try { return JSON.parse(readFileSync(path, 'utf8')) } catch { return null }
}

function recordUsage(usageFile, choice, usage, nowSec) {
  if (!usageFile || !usage) return
  try {
    const { provider, model } = splitModel(choice.model)
    const entry = {
      ts: nowSec,
      stage: 'pricing',
      provider,
      model,
      effort: choice.effort,
      tokens_in: Number(usage.input_tokens || 0),
      cache_hit_tokens: Number(usage.cached_input_tokens || 0),
      tokens_out: Number(usage.output_tokens || 0),
      reasoning_tokens: Number(usage.reasoning_output_tokens || 0),
      auth: usage.auth || null,
    }
    mkdirSync(dirname(usageFile), { recursive: true })
    appendFileSync(usageFile, JSON.stringify(entry) + '\n', { encoding: 'utf8', mode: 0o600 })
  } catch { /* usage accounting must never fail a price check */ }
}

export async function runPriceCheck(options = {}) {
  const askedPath = options.askedPath || process.env.TG_PRICES_ASKED || DEFAULT_ASKED
  const outputPath = options.outputPath || process.env.TG_PRICES_FILE || DEFAULT_OUTPUT
  const settingsDir = options.settingsDir || process.env.TG_SETTINGS_DIR || SETTINGS
  const workRoot = options.workRoot || process.env.TG_PRICES_WORK_ROOT || DEFAULT_WORK_ROOT
  const usageFile = options.usageFile !== undefined ? options.usageFile : (process.env.TG_PRICES_USAGE || DEFAULT_USAGE)
  const runner = options.runAgent || runAgent
  const now = options.now || (() => Math.floor(Date.now() / 1000))
  const timeoutMs = options.timeoutMs || DEFAULT_TIMEOUT_MS

  if (!existsSync(askedPath)) return { skipped: 'no_request' }
  const req = parseRequest(readFileSync(askedPath, 'utf8'))
  if (!req) return { skipped: 'invalid_request' }

  const prior = readExisting(outputPath)
  if (prior?.version === 2 && prior.id === req.id && (prior.status === 'done' || prior.status === 'failed')) {
    return { skipped: 'already_processed', id: req.id }
  }

  const chosen = options.agentModels || priceAgentModels(join(settingsDir, PRICE_AGENT), join(settingsDir, MODELS))
  const attempts = [chosen.primary]
  if (chosen.fallback && helps(chosen.fallback, chosen.primary.model)) attempts.push(chosen.fallback)

  const startedAt = now()
  const requestedNames = req.models.map(m => m.model)
  const makeAgentMeta = choice => ({
    model: choice.model,
    effort: choice.effort,
    provider: splitModel(choice.model).provider,
    label: formatAgentLabel(choice),
  })

  const writeState = payload => atomicWriteJson(outputPath, payload, 0o644)
  writeState({
    version: 2,
    id: req.id,
    status: 'running',
    started_at: startedAt,
    checked: prior?.checked ?? null,
    agent: makeAgentMeta(attempts[0]),
    requested: requestedNames,
    sources: prior?.sources && typeof prior.sources === 'object' ? prior.sources : {},
    results: prior?.results && typeof prior.results === 'object' ? prior.results : {},
    not_found: [],
    error: null,
  })

  const prompt = buildPrompt(req.models)
  let lastError = 'failed'
  let usedChoice = attempts[0]

  for (const choice of attempts) {
    usedChoice = choice
    const ticketDir = join(workRoot, `price-check-${req.id}-${randomBytes(4).toString('hex')}`)
    mkdirSync(ticketDir, { recursive: true })
    if (choice !== attempts[0]) {
      writeState({
        version: 2,
        id: req.id,
        status: 'running',
        started_at: startedAt,
        checked: prior?.checked ?? null,
        agent: makeAgentMeta(choice),
        requested: requestedNames,
        sources: prior?.sources && typeof prior.sources === 'object' ? prior.sources : {},
        results: prior?.results && typeof prior.results === 'object' ? prior.results : {},
        not_found: [],
        error: null,
      })
    }
    try {
      const outcome = await runner({
        model: choice.model,
        effort: choice.effort,
        ticketDir,
        codexBin: options.codexBin || process.env.GD2_CODEX_BIN || '/opt/agentfleet/gd2/microbig/microbig-sandbox.sh',
        prompt,
        timeoutMs,
      })
      recordUsage(usageFile, choice, outcome?.usage, now())
      if (outcome?.failed || outcome?.error) {
        lastError = classifyError({ message: outcome.error || outcome.failed })
        continue
      }
      const replies = collectReplyText(ticketDir, outcome)
      if (replies.some(text => holdsSecret(text))) {
        lastError = 'secret_redacted'
        continue
      }
      let parsed = null
      for (const text of replies) {
        parsed = extractPriceJson(text)
        if (parsed) break
      }
      if (!parsed) {
        lastError = 'invalid_output'
        continue
      }
      const validated = validateAgentOutput(parsed, req.models)
      const finishedAt = now()
      const payload = {
        version: 2,
        id: req.id,
        status: 'done',
        started_at: startedAt,
        checked: finishedAt,
        agent: makeAgentMeta(choice),
        requested: requestedNames,
        sources: {},
        results: validated.results,
        not_found: validated.not_found,
        error: null,
      }
      writeState(payload)
      return payload
    } catch (error) {
      lastError = classifyError(error)
    } finally {
      try { rmSync(ticketDir, { recursive: true, force: true }) } catch { /* ignore cleanup errors */ }
    }
  }

  const failedPayload = {
    version: 2,
    id: req.id,
    status: 'failed',
    started_at: startedAt,
    checked: prior?.checked ?? null,
    agent: makeAgentMeta(usedChoice),
    requested: requestedNames,
    sources: prior?.sources && typeof prior.sources === 'object' ? prior.sources : {},
    results: prior?.results && typeof prior.results === 'object' ? prior.results : {},
    not_found: [],
    error: lastError,
  }
  writeState(failedPayload)
  return failedPayload
}

if (import.meta.url === `file://${process.argv[1]}`) {
  runPriceCheck().then(res => {
    if (res?.status === 'failed') {
      console.error(`price-check failed: ${res.error}`)
      process.exitCode = 1
    }
  }).catch(err => {
    console.error(err?.message || String(err))
    process.exitCode = 1
  })
}
