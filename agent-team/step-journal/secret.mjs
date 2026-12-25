// The five-bot system keeps its own filter: it shares no code with listener/.
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

const SECRET = /\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{20,}|AIza[\w-]{35}|ya29\.[\w-]{20,}|1\/\/0[\w-]{30,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,})|\b\d{8,10}:[A-Za-z0-9_-]{30,}\b|-----BEGIN [A-Z ]*PRIVATE KEY|\bAKIA[0-9A-Z]{16}\b|\bxox[abprs]-[\w-]{10,}/

/** The real keys on this machine, from AGENT_TEAM_VENDORS/<vendor>/login/env. Not set: only the shape of a key is checked. */
export function machineKeys(folder = process.env.AGENT_TEAM_VENDORS) {
  if (!folder || !existsSync(folder)) return []
  return readdirSync(folder).map(name => join(folder, name, 'login', 'env')).filter(existsSync)
    .flatMap(file => readFileSync(file, 'utf8').split('\n'))
    .map(line => line.slice(line.indexOf('=') + 1).trim()).filter(key => key.length >= 12)
}

export const holdsSecret = text => SECRET.test(text) || machineKeys().some(key => text.includes(key))
