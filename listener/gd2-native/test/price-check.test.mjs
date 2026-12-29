import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import {
  extractPriceJson,
  parseRequest,
  runPriceCheck,
  validateAgentOutput,
  validHttpsUrl,
  validModel,
} from '../price-check.mjs'
import { MODELS, PRICE_AGENT, priceAgentModels } from '../stage-settings.mjs'

test('price-check validators enforce bounded model names, https urls and strict output filtering', () => {
  assert.equal(validModel('claude-sonnet-5-5'), true)
  assert.equal(validModel('openrouter/qwen-3'), true)
  assert.equal(validModel('../etc/passwd'), false)
  assert.equal(validModel('bad model'), false)

  assert.equal(validHttpsUrl('https://www.anthropic.com/pricing'), true)
  assert.equal(validHttpsUrl('http://www.anthropic.com/pricing'), false)
  assert.equal(validHttpsUrl('javascript:alert(1)'), false)
  assert.equal(validHttpsUrl('https://user:pass@example.com/p'), false)

  const req = parseRequest(JSON.stringify({
    id: 'abcdef0123456789',
    asked_at: 1798515000,
    models: [
      { model: 'claude-sonnet-5-5', platform: null, missing: true, current: null },
      { model: 'gpt-5.4', platform: 'openai', missing: false, current: [2.5, 0.25, 10] },
    ],
  }))
  assert.equal(req.models.length, 2)

  const extracted = extractPriceJson('Done!\nPRICE_JSON_START\n{"results":{"claude-sonnet-5-5":{"platform":"anthropic","prices":[3,0.3,15],"source":"https://www.anthropic.com/pricing"},"unrequested-model":{"platform":"openai","prices":[1,0.1,2],"source":"https://openai.com/pricing"},"gpt-5.4":{"platform":"ollama","prices":[0,0,0],"source":"https://openai.com/pricing"}},"not_found":[]}\nPRICE_JSON_END')
  const validated = validateAgentOutput(extracted, req.models)
  assert.deepEqual(validated.results, {
    'claude-sonnet-5-5': { platform: 'anthropic', prices: [3, 0.3, 15], source: 'https://www.anthropic.com/pricing' },
  })
  assert.deepEqual(validated.not_found, ['gpt-5.4'])
})

test('priceAgentModels reads price-agent.json and falls back to analysis stage when absent', () => {
  const dir = mkdtempSync(join(tmpdir(), 'price-agent-cfg-'))
  try {
    const modelsFile = join(dir, MODELS)
    const priceFile = join(dir, PRICE_AGENT)
    writeFileSync(modelsFile, JSON.stringify({
      selected: {
        analysis: { model: 'claude:claude-sonnet-5-5', effort: 'high' },
        analysis_fallback: { model: 'gpt-6.3-astra', effort: 'medium' },
      },
    }))
    assert.deepEqual(priceAgentModels(priceFile, modelsFile), {
      primary: { model: 'claude:claude-sonnet-5-5', effort: 'high' },
      fallback: { model: 'gpt-6.3-astra', effort: 'medium' },
    })
    writeFileSync(priceFile, JSON.stringify({
      selected: {
        primary: { model: 'deepseek:deepseek-flash', effort: 'medium' },
        fallback: { model: 'gpt-6.3-astra', effort: 'low' },
      },
    }))
    assert.deepEqual(priceAgentModels(priceFile, modelsFile), {
      primary: { model: 'deepseek:deepseek-flash', effort: 'medium' },
      fallback: { model: 'gpt-6.3-astra', effort: 'low' },
    })
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('runPriceCheck runs primary agent, falls back across vendors on quota, reads prices-result.json and cleans workdir', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'price-check-run-'))
  try {
    const askedPath = join(dir, 'prices-asked')
    const outputPath = join(dir, 'prices.json')
    const usageFile = join(dir, 'usage.jsonl')
    const workRoot = join(dir, 'work')
    const seenWorkdirs = []

    writeFileSync(askedPath, JSON.stringify({
      id: '1122334455667788',
      asked_at: 1798515000,
      models: [
        { model: 'claude-sonnet-5-5', platform: null, missing: true, current: null },
        { model: 'gpt-5.4', platform: 'openai', missing: false, current: [2.5, 0.25, 10] },
      ],
    }))

    let calls = 0
    const outcome = await runPriceCheck({
      askedPath,
      outputPath,
      workRoot,
      usageFile,
      agentModels: {
        primary: { model: 'claude:claude-sonnet-5-5', effort: 'medium' },
        fallback: { model: 'gpt-6.3-astra', effort: 'medium' },
      },
      now: () => 1798515060,
      runAgent: async opts => {
        calls += 1
        seenWorkdirs.push(opts.ticketDir)
        if (calls === 1) throw Object.assign(new Error('rate_limited'), { reason: 'usage limit exceeded' })
        writeFileSync(join(opts.ticketDir, 'prices-result.json'), JSON.stringify({
          results: {
            'claude-sonnet-5-5': { platform: 'anthropic', prices: [3.0, 0.3, 15.0], source: 'https://www.anthropic.com/pricing' },
            'gpt-5.4': { platform: 'openai', prices: [2.0, 0.2, 8.0], source: 'https://openai.com/api/pricing/' },
          },
          not_found: [],
        }))
        return {
          provider: 'codex',
          model: 'gpt-6.3-astra',
          stdout: '',
          stderr: '',
          usage: { input_tokens: 1200, cached_input_tokens: 200, output_tokens: 150, reasoning_output_tokens: 0, auth: 'login' },
          trace_steps: [],
        }
      },
    })

    assert.equal(calls, 2)
    assert.equal(outcome.status, 'done')
    assert.equal(outcome.agent.model, 'gpt-6.3-astra')
    assert.deepEqual(outcome.results['claude-sonnet-5-5'].prices, [3, 0.3, 15])
    assert.deepEqual(outcome.not_found, [])
    const published = JSON.parse(readFileSync(outputPath, 'utf8'))
    assert.equal(published.id, '1122334455667788')
    assert.equal(published.status, 'done')
    const usageLine = JSON.parse(readFileSync(usageFile, 'utf8').trim())
    assert.equal(usageLine.stage, 'pricing')
    assert.equal(usageLine.tokens_in, 1200)

    // Idempotent skip for already-processed request id
    const second = await runPriceCheck({
      askedPath,
      outputPath,
      workRoot,
      usageFile,
      agentModels: { primary: { model: 'gpt-6.3-astra', effort: 'medium' }, fallback: null },
      runAgent: async () => { throw new Error('must not re-run') },
    })
    assert.equal(second.skipped, 'already_processed')
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('runPriceCheck blocks outputs containing secrets', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'price-check-secret-'))
  try {
    const askedPath = join(dir, 'prices-asked')
    const outputPath = join(dir, 'prices.json')
    writeFileSync(askedPath, JSON.stringify({
      id: '9988776655443322',
      asked_at: 1798515000,
      models: [{ model: 'claude-sonnet-5-5', platform: null, missing: true, current: null }],
    }))
    const outcome = await runPriceCheck({
      askedPath,
      outputPath,
      workRoot: join(dir, 'work'),
      usageFile: null,
      agentModels: { primary: { model: 'gpt-6.3-astra', effort: 'medium' }, fallback: null },
      now: () => 1798515100,
      runAgent: async () => ({
        stdout: 'leaked sk-1234567890abcdefghijklmnop PRICE_JSON_START {"results":{},"not_found":["claude-sonnet-5-5"]} PRICE_JSON_END',
        trace_steps: [],
      }),
    })
    assert.equal(outcome.status, 'failed')
    assert.equal(outcome.error, 'secret_redacted')
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})
