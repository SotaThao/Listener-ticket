// Extract API endpoints per source file of the Nexora FE copy. Read-only on the source.
import fs from 'node:fs'
import path from 'node:path'

const ROOT = process.argv[2]
const OUT = process.argv[3]
const SRC = path.join(ROOT, 'src')

function walk(dir, acc = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) walk(p, acc)
    else if (/\.(ts|tsx|js|jsx)$/.test(e.name) && !/\.(test|spec)\.(ts|tsx|js)$/.test(e.name)) acc.push(p)
  }
  return acc
}

// read a JS string/template literal starting at index i (quote char at i). returns {raw, end}
function readLiteral(s, i) {
  const q = s[i]
  let j = i + 1
  let out = ''
  while (j < s.length) {
    const c = s[j]
    if (c === '\\') { out += s.slice(j, j + 2); j += 2; continue }
    if (c === q) return { raw: out, end: j + 1, q }
    if (q === '`' && c === '$' && s[j + 1] === '{') {
      // nested expression
      let depth = 1; let k = j + 2
      while (k < s.length && depth > 0) {
        const ck = s[k]
        if (ck === '`' || ck === '"' || ck === "'") { const r = readLiteral(s, k); k = r.end; continue }
        if (ck === '{') depth++
        else if (ck === '}') depth--
        k++
      }
      out += s.slice(j, k)
      j = k
      continue
    }
    if (q !== '`' && c === '\n') return null
    out += c; j++
  }
  return null
}

function normalize(raw, consts, depth = 0) {
  // replace ${expr}
  let res = ''
  let i = 0
  while (i < raw.length) {
    if (raw[i] === '$' && raw[i + 1] === '{') {
      let d = 1; let k = i + 2
      while (k < raw.length && d > 0) {
        const ck = raw[k]
        if (ck === '`' || ck === '"' || ck === "'") { const r = readLiteral(raw, k); if (r) { k = r.end; continue } }
        if (ck === '{') d++; else if (ck === '}') d--
        k++
      }
      const expr = raw.slice(i + 2, k - 1).trim()
      res += resolveExpr(expr, consts, depth, res)
      i = k
      continue
    }
    res += raw[i]; i++
  }
  return res
}

function resolveExpr(expr, consts, depth, prefix) {
  if (depth > 5) return ':id'
  const m = expr.match(/^([A-Za-z_$][\w$.]*)$/)
  const look = (n) => consts[n] !== undefined ? consts[n] : GLOBAL[n]
  if (m && look(m[1]) !== undefined) return normalize(look(m[1]), consts, depth + 1)
  const fm = expr.match(/^([A-Za-z_$][\w$.]*)\s*\(/)
  if (fm && look(fm[1]) !== undefined) return normalize(look(fm[1]), consts, depth + 1)
  if (/\?/.test(expr) && /[`'"]/.test(expr)) return ''
  // query-string-ish expressions
  if (/\?|query|qs|search|params|toString\(\)/i.test(expr) && !/Id\b|id\b/.test(expr)) {
    if (prefix.endsWith('/')) return ':param'
    return ''
  }
  if (/encodeURIComponent\(/.test(expr)) {
    const inner = expr.replace(/^.*encodeURIComponent\(/, '').replace(/\).*$/, '')
    return paramName(inner)
  }
  return paramName(expr)
}

function paramName(expr) {
  const last = (expr.match(/([A-Za-z_$][\w$]*)\s*(\)|\?\?.*)?$/) || [])[1] || expr
  if (/id$/i.test(last) || /Id\b/.test(expr)) return ':id'
  if (/slug/i.test(last)) return ':slug'
  if (/token/i.test(last)) return ':token'
  if (/code/i.test(last)) return ':code'
  if (/handle/i.test(last)) return ':handle'
  if (/year/i.test(last)) return ':year'
  if (/base|prefix|root|url|path/i.test(last)) return `{${last}}`
  return `:${last}`
}

const METHODS = { get: 'GET', getBlob: 'GET', getText: 'GET', post: 'POST', postStream: 'POST', upload: 'POST', put: 'PUT', patch: 'PATCH', del: 'DELETE', delete: 'DELETE' }

const files = walk(SRC)
const result = {}
const GLOBAL = {}
const CLIENTS = /^(client|httpClient|memberClient|customerClient|communityHttpClient|customerHttpClient|vlinkPayHttpClient|merchantVlinkPayHttpClient|posDeviceHttpClient|posDeviceClient|transport|http|api|publicClient|anonClient)$/
for (const f of files) {
  const s = fs.readFileSync(f, 'utf8')
  const re = /export\s+const\s+([A-Za-z_$][\w$]*)\s*(?::\s*[\w<>[\]| ]+)?=\s*(?:\([^)]*\)\s*(?::\s*\w+\s*)?=>\s*)?(?=['`\"])/g
  let m
  while ((m = re.exec(s))) { const lit = readLiteral(s, re.lastIndex); if (lit) GLOBAL[m[1]] = lit.raw }
  const re2 = /export\s+function\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*(?::\s*[\w<>|\[\] ]+\s*)?\{\s*(?:\/\/[^\n]*\n\s*)*return\s+(?=['`\"])/g
  while ((m = re2.exec(s))) { const lit = readLiteral(s, re2.lastIndex); if (lit) GLOBAL[m[1]] = lit.raw }
}
for (const f of files) {
  const s = fs.readFileSync(f, 'utf8')
  if (!/\/api\/|Client\b|httpClient|\.get\(|\.post\(/.test(s)) continue
  const consts = {}
  // const NAME = 'literal' / `literal`
  const reConst = /(?:const|let)\s+([A-Za-z_$][\w$]*)\s*(?::\s*[\w<>[\]| ]+)?=\s*(?=['"`])/g
  let m
  while ((m = reConst.exec(s))) {
    const lit = readLiteral(s, reConst.lastIndex)
    if (lit) consts[m[1]] = lit.raw
  }
  const reAlias = /(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*([A-Z][A-Z0-9_]+)\s*[;\n]/g
  while ((m = reAlias.exec(s))) { if (consts[m[1]] === undefined) consts[m[1]] = '${' + m[2] + '}' }
  // arrow fn returning literal: NAME = (...) => `...`
  const reArrow = /(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*\([^)]*\)\s*(?::\s*\w+\s*)?=>\s*(?=['"`])/g
  while ((m = reArrow.exec(s))) {
    const lit = readLiteral(s, reArrow.lastIndex)
    if (lit) consts[m[1]] = lit.raw
  }
  // function NAME(...) { return `...` }
  const reFn = /function\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*(?::\s*\w+\s*)?\{\s*return\s+(?=['"`])/g
  while ((m = reFn.exec(s))) {
    const lit = readLiteral(s, reFn.lastIndex)
    if (lit) consts[m[1]] = lit.raw
  }
  // object property: key: `...` (for maps like ENDPOINTS = { list: '/api/..' })
  const reProp = /([A-Za-z_$][\w$]*)\s*:\s*(?:\([^)]*\)\s*=>\s*)?(?=['"`]\/api)/g
  while ((m = reProp.exec(s))) {
    const lit = readLiteral(s, reProp.lastIndex)
    if (lit && consts[m[1]] === undefined) consts[m[1]] = lit.raw
  }
  const found = new Set()
  const reCall = /\b([A-Za-z_$][\w$]*)\.(get|getBlob|getText|post|postStream|upload|put|patch|del|delete)\s*(?:<[^()]*?>)?\s*\(\s*/g
  while ((m = reCall.exec(s))) {
    const obj = m[1]
    if (!CLIENTS.test(obj)) continue
    const at = reCall.lastIndex
    let p = null
    const c = s[at]
    if (c === '`' || c === '"' || c === "'") {
      const lit = readLiteral(s, at)
      if (lit) p = normalize(lit.raw, consts)
    } else {
      const im = s.slice(at).match(/^([A-Za-z_$][\w$.]*)/)
      if (im) {
        const name = im[1]
        if (consts[name] !== undefined) p = normalize(consts[name], consts)
        else if (GLOBAL[name] !== undefined) p = normalize(GLOBAL[name], consts)
        else p = `{${name}}`
      }
    }
    if (!p) continue
    if (!p.startsWith('/') && !p.startsWith('{') && !p.startsWith(':')) continue
    p = p.replace(/\?.*$/, '').replace(/\/+$/, '')
    found.add(`${METHODS[m[2]]} ${p}  [${obj}]`)
  }
  // any other literal containing /api/ or /hubs/
  const reLit = /['"`]/g
  const refs = new Set()
  for (let i = 0; i < s.length; i++) {
    const c = s[i]
    if (c === '/' && s[i + 1] === '/') { const nl = s.indexOf('\n', i); i = nl < 0 ? s.length : nl; continue }
    if (c === '/' && s[i + 1] === '*') { const e = s.indexOf('*/', i + 2); i = e < 0 ? s.length : e + 1; continue }
    if (c === '`' || c === '"' || c === "'") {
      const lit = readLiteral(s, i)
      if (!lit) continue
      let startsApi = /^\/(api|hubs|gifthubs)\//.test(lit.raw) || /^\$\{[^}]+\}\/(api|hubs)\//.test(lit.raw)
      if (!startsApi && lit.q === '`') {
        const lead = lit.raw.match(/^\$\{\s*([A-Za-z_$][\w$]*)\s*\}/)
        if (lead) {
          const v = consts[lead[1]] !== undefined ? consts[lead[1]] : GLOBAL[lead[1]]
          if (v !== undefined && /^\/(api|hubs)\//.test(normalize(v, consts))) startsApi = true
        }
      }
      if (startsApi) {
        const before = s.slice(Math.max(0, i - 220), i)
        const mm = [...before.matchAll(/\.(get|getBlob|getText|post|postStream|upload|put|patch|del|delete)\s*(?:<[^()]*?>)?\s*\(/g)].pop()
        // only trust the method if no statement boundary sits between the call and the literal
        let method = 'ANY'
        if (mm) {
          const between = before.slice(mm.index + mm[0].length)
          if (!/;|\n\s*\n|return\b|const\b/.test(between)) method = METHODS[mm[1]]
        }
        if (method === 'ANY') {
          // wrapper helpers such as getJson(`...`), postJson(...), deleteJson(...)
          const wm = before.match(/\b(get|post|put|patch|del|delete)[A-Z]\w*\s*(?:<[^()]*?>)?\s*\(\s*$/)
          if (wm) method = METHODS[wm[1]] || 'ANY'
        }
        if (/^\/hubs\//.test(lit.raw)) method = 'WS'
        refs.add(`${method} ${normalize(lit.raw, consts).replace(/\?.*$/, '').replace(/\/+$/, '')}`)
      }
      i = lit.end - 1
    }
  }
  const rel = path.relative(ROOT, f).replace(/\\/g, '/')
  const eps = new Set()
  for (const c of found) { const e = c.replace(/  \[\w+\]$/, ''); if (!/\{/.test(e)) eps.add(e) }
  const have = new Set([...eps].map(e => e.split(' ')[1]))
  for (const r of refs) {
    const [meth, p] = [r.slice(0, r.indexOf(' ')), r.slice(r.indexOf(' ') + 1)]
    if (/\{/.test(p) || p === '/api') continue
    if (meth === 'ANY' && have.has(p)) continue
    if (eps.has(r)) continue
    eps.add(r)
  }
  if (found.size || refs.size) result[rel] = { calls: [...found].sort(), refs: [...refs].sort(), endpoints: [...eps].sort((a, b) => a.split(' ')[1].localeCompare(b.split(' ')[1]) || a.localeCompare(b)) }
}
fs.writeFileSync(OUT, JSON.stringify(result, null, 1))
console.log('files with endpoints:', Object.keys(result).length)



