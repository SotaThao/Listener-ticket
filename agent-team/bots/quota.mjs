// How much of its limit the account behind a model has used. Read from the files the quota readers of tg-triage publish:
// this program asks no provider and sees no login.
import { readFileSync } from 'node:fs'
import { splitModel } from '../../listener/gd2-native/codex-agent.mjs'

const FILES = { codex: '/run/tg-codex-quota/quota.json', vendors: '/run/tg-vendor-quota/quota.json' }
const FRESH = 1800 // MM-56: older than half an hour is not known

/** The window that is used most (EC-14): { used, resets, minutes }, or null when it is not known. */
export function quotaOf(model, { codex = FILES.codex, vendors = FILES.vendors, account } = {}, now = Date.now() / 1000) {
  const { provider } = splitModel(model)
  try {
    let item
    if (provider === 'codex') {
      const accounts = JSON.parse(readFileSync(codex, 'utf8')).accounts, names = Object.keys(accounts)
      item = accounts[account ?? (names.length === 1 ? names[0] : '')] // with several accounts somebody has to say which one
    } else item = JSON.parse(readFileSync(vendors, 'utf8')).providers[provider]
    if (item?.state !== 'ok' || !(now - item.at <= FRESH)) return null
    const windows = item.windows.map(window => Array.isArray(window) ? { minutes: window[0], used: window[1], resets: window[2] } : window).filter(window => Number.isFinite(window.used))
    return windows.sort((a, b) => b.used - a.used)[0] ?? null
  } catch { return null }
}
