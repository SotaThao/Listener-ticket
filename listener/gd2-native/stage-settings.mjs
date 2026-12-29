// What the Owner sets on Admin once for every project: the models of GĐ2 and GĐ3, and which stage runs for which project.
import { readFileSync } from 'node:fs'
import { splitModel } from './codex-agent.mjs'

export const SETTINGS = '/var/lib/microbig-review/decisions'
export const MODELS = 'microbig-models.json'
export const PRICE_AGENT = 'price-agent.json'
export const SWITCHES = 'stage-switches.json'

const picked = choice => choice?.model && choice?.effort ? { model: choice.model, effort: choice.effort } : null

/** The model of a stage and the one behind it. `shared` is false until the Owner has saved the common models once. */
export function stageModels(file, stage) {
  let saved
  try {
    saved = JSON.parse(readFileSync(file, 'utf8')).selected
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }
  const spare = stage + '_fallback'
  return { primary: picked(saved?.[stage]) || { model: 'gpt-6.3-astra', effort: 'high' }, fallback: picked(saved?.[spare]),
    shared: Boolean(saved && spare in saved) }
}

/** The Agent chosen by the Owner to check model prices, with optional cross-vendor fallback. */
export function priceAgentModels(file, fallbackFile) {
  let saved
  try {
    saved = JSON.parse(readFileSync(file, 'utf8')).selected
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }
  if (saved && picked(saved.primary)) {
    return { primary: picked(saved.primary), fallback: picked(saved.fallback) }
  }
  const base = fallbackFile ? stageModels(fallbackFile, 'analysis') : { primary: { model: 'gpt-6.3-astra', effort: 'medium' }, fallback: null }
  return { primary: base.primary, fallback: base.fallback }
}

/** Models of one provider share its quota and login, so only another provider can help. */
export const helps = (spare, model) => Boolean(spare) && splitModel(spare.model).provider !== splitModel(model).provider

/** Every stage runs until the Owner switches it off. A file that cannot be read may hide such a switch, so then nothing starts. */
export function stageOn(file, project, stage) {
  try {
    return !(JSON.parse(readFileSync(file, 'utf8')).off[project] || []).includes(stage)
  } catch (error) {
    return error.code === 'ENOENT'
  }
}
