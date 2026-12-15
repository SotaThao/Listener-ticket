// Build fe-modules.json from modules-spec.mjs + api.json. Verifies every path exists.
import fs from 'node:fs'
import path from 'node:path'
import rawSpec from './modules-spec.mjs'

// Merge a few small modules into their natural parent to keep the catalog near the 30–60 target.
const MERGES = {
  'pos-estimate': 'pos-tickets-checkout',
  'news-library': 'community-blog-news',
  'customer-community': 'customer-loyalty-app',
  'community-stories-reels': 'community-feed',
}
const OVERRIDES = {
  'pos-tickets-checkout': {
    name_vi: 'POS Ticket, đơn hàng, báo giá & thanh toán', name_en: 'POS Tickets, Orders, Estimates & Checkout',
    summary_vi: 'Tạo/sửa ticket, danh sách đơn, báo giá (estimate), gán/đổi thợ cho dịch vụ, add-on, giảm giá, coupon, tip & chia tip, thanh toán (tiền mặt, thẻ, VLINKPAY, chia hóa đơn), thu tiền trực tiếp, đơn hoàn tất, huỷ/hoàn tiền đơn.',
  },
  'community-blog-news': {
    name_vi: 'Blog, tin tức & thư viện', name_en: 'Blog, News & News Library',
    summary_vi: 'Blog trên Community (viết, ảnh bìa, xuất bản, blog của tôi, chủ đề), tin tức Community, và Tin tức & Thư viện (tài liệu PDF) trong dashboard chủ tiệm và trang công khai.',
  },
  'customer-loyalty-app': {
    name_vi: 'App khách: Điểm thưởng & Community', name_en: 'Customer Rewards App & Community Access',
    summary_vi: 'App khách hàng /rewards: đăng nhập OTP khách, ví điểm, quà, đổi quà, hạng, lịch sử ghé, giới thiệu bạn, hồ sơ, ngày sinh, looks, thông báo; vào Community từ app (xác minh email, liên kết hồ sơ).',
  },
  'community-feed': {
    name_vi: 'Community: bảng tin, bài đăng, story & reels', name_en: 'Community Feed, Posts, Stories & Reels',
    summary_vi: 'Bảng tin Community: đăng bài (ảnh/video/khảo sát/sự kiện/hỏi đáp), bình luận, thích, chia sẻ, lưu, ẩn, báo cáo, kiểm duyệt nội dung, boost bài, bài nháp, chi tiết bài; Story và Reels (video ngắn).',
    keywords: ['bảng tin', 'đăng bài', 'bình luận', 'chia sẻ bài', 'ẩn bài', 'báo cáo bài', 'tải ảnh lên', 'đăng story', 'video ngắn', 'feed', 'post', 'comment', 'like', 'share', 'composer', 'image upload', 'poll', 'boost', 'report post', 'drafts', 'story', 'reels', 'reel'],
  },
}
const spec = rawSpec.map((m) => ({ ...m, fe_paths: [...m.fe_paths], routes: [...m.routes], keywords: [...m.keywords], docs: [...(m.docs || [])], related: [...(m.related || [])] }))
for (const [from, into] of Object.entries(MERGES)) {
  const s = spec.find((m) => m.id === from), t = spec.find((m) => m.id === into)
  t.fe_paths.push(...s.fe_paths)
  for (const r of s.routes) if (!t.routes.includes(r)) t.routes.push(r)
  t.keywords = [...t.keywords.slice(0, 6), ...s.keywords.slice(0, 3), ...t.keywords.slice(6), ...s.keywords.slice(3)]
  t.docs.push(...s.docs)
  t.related.push(...s.related)
  t.actors = [...new Set([...t.actors, ...s.actors])]
  if (s.extra_endpoints_from) t.extra_endpoints_from = { ...(t.extra_endpoints_from || {}), ...s.extra_endpoints_from }
  Object.assign(t, OVERRIDES[into] || {})
  spec.splice(spec.indexOf(s), 1)
}
for (const m of spec) m.related = [...new Set(m.related.map((r) => MERGES[r] || r))].filter((r) => r !== m.id)

// usage: node build.mjs <feRoot> <api.json> <out.json> --branch <name> --commit <sha> [--platform webapp|app]
const argv = process.argv.slice(2)
const opt = (name, def) => { const i = argv.indexOf(`--${name}`); return i >= 0 ? argv[i + 1] : def }
const positional = argv.filter((a, i) => !a.startsWith('--') && !(i > 0 && argv[i - 1].startsWith('--')))
const [ROOT, API, OUT] = positional
const BRANCH = opt('branch')
const COMMIT = opt('commit')
const PLATFORM = opt('platform', BRANCH === 'app-master' ? 'app' : 'webapp')
if (!BRANCH || !COMMIT) { console.error('--branch and --commit are required'); process.exit(2) }
const review = argv.includes('--review-webapp')
if (review) {
  const { applyReview } = await import('./review-bindings.mjs')
  applyReview(spec, { ROOT, BRANCH, PLATFORM, COMMIT })
}
const api = JSON.parse(fs.readFileSync(API, 'utf8'))
const warnings = []
const exists = (p) => fs.existsSync(path.join(ROOT, p))
const isDir = (p) => fs.statSync(path.join(ROOT, p)).isDirectory()

function expand(p) {
  if (!p.includes('*')) return [p]
  const dir = path.posix.dirname(p)
  const pat = new RegExp('^' + path.posix.basename(p).replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*') + '$')
  if (!exists(dir)) return []
  return fs.readdirSync(path.join(ROOT, dir)).filter((n) => pat.test(n)).sort().map((n) => `${dir}/${n}`)
}

function allFiles(rel, acc = []) {
  const abs = path.join(ROOT, rel)
  if (!fs.existsSync(abs)) return acc
  if (fs.statSync(abs).isDirectory()) for (const n of fs.readdirSync(abs)) allFiles(`${rel}/${n}`, acc)
  else acc.push(rel)
  return acc
}

const strip = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D')

function cleanEndpoints(list) {
  let eps = [...new Set(list.map((e) => e.replace(/([a-z\-])\:id$/, '$1')))]
  eps = eps.filter((e) => /^(GET|POST|PUT|PATCH|DELETE|ANY|WS) \/(api|hubs|gifthubs)\b/.test(e))
  // bare `/api/v1/<area>` constants (allow-lists, bases) are not endpoints
  eps = eps.filter((e) => !/^ANY \/api\/v1\/[^/]+$/.test(e))
  eps = eps.map((e) => e.replace('/calls/hide/:call/', '/calls/hide/:kind/'))
  const paths = eps.filter((e) => !e.startsWith('ANY ')).map((e) => e.slice(e.indexOf(' ') + 1))
  eps = eps.filter((e) => {
    if (!e.startsWith('ANY ')) return true
    const p = e.slice(4)
    return !paths.some((q) => q === p || q.startsWith(p + '/'))
  })
  return eps.sort((a, b) => {
    const pa = a.slice(a.indexOf(' ') + 1), pb = b.slice(b.indexOf(' ') + 1)
    return pa.localeCompare(pb) || a.localeCompare(b)
  })
}

const missing = []
const covered = new Set()
const modules = []
const excluded = []
const platformSpec = spec.filter((m) => (m.platforms || ['webapp', 'app']).includes(PLATFORM))
for (const m of platformSpec) {
  const fe = []
  const absent = []
  for (const p of m.fe_paths) {
    const ex = expand(p)
    if (!ex.length || !ex.every(exists)) { absent.push(p); continue }
    for (const e of ex) if (!fe.includes(e)) fe.push(e)
  }
  // A path that is absent on this branch is dropped (feature not on this branch); a module with no
  // path left is excluded from this branch's catalog altogether.
  if (!fe.length) { excluded.push(m.id); continue }
  for (const p of absent) warnings.push(`${m.id}: path not on ${BRANCH}: ${p}`)
  const files = fe.flatMap((p) => allFiles(p))
  files.forEach((f) => covered.add(f))
  let eps = []
  for (const [file, v] of Object.entries(api)) {
    if (!files.includes(file)) continue
    eps.push(...v.endpoints)
  }
  if (m.ep_include) { const rx = new RegExp(m.ep_include); eps = eps.filter((e) => rx.test(e)) }
  if (m.ep_exclude) { const rx = new RegExp(m.ep_exclude); eps = eps.filter((e) => !rx.test(e)) }
  for (const [file, re] of Object.entries(m.extra_endpoints_from || {})) {
    if (!api[file]) { warnings.push(`${m.id}: extra_endpoints_from not on ${BRANCH}: ${file}`); continue }
    const rx = new RegExp(re)
    eps.push(...api[file].endpoints.filter((e) => rx.test(e)))
  }
  eps.push(...(m.extra_endpoints || []))
  const docs = []
  for (const d of m.docs || []) { if (exists(d)) docs.push(d); else warnings.push(`${m.id}: doc not on ${BRANCH}: ${d}`) }
  // keywords: originals + no-diacritics variants, cap 30
  const kw = []
  const push = (k) => { if (k && !kw.some((x) => x.toLowerCase() === k.toLowerCase())) kw.push(k) }
  // keep a balance: up to 9 Vietnamese phrases with their no-diacritics variant, then English /
  // neutral labels, then any remaining Vietnamese phrases while room is left (cap 30)
  const vi = m.keywords.filter((k) => strip(k) !== k)
  const other = m.keywords.filter((k) => strip(k) === k)
  for (const k of vi.slice(0, 9)) { push(k); push(strip(k)) }
  for (const k of other) if (kw.length < 30) push(k)
  for (const k of vi.slice(9)) { if (kw.length < 29) { push(k); push(strip(k)) } }
  const mod = {
    id: m.id, name_vi: m.name_vi, name_en: m.name_en, summary_vi: m.summary_vi,
    platforms: m.platforms || ['webapp', 'app'], actors: m.actors,
    routes: m.routes, keywords: kw.slice(0, 30), fe_paths: fe,
    ...(review && m.embedded ? { embedded: m.embedded } : {}),
  }
  // Native project folders that live outside the copied source (not verifiable here).
  if (m.native_paths) mod.native_paths = m.native_paths
  mod.api_endpoints = cleanEndpoints(eps)
  mod.docs = docs
  mod.related = m.related || []
  modules.push(mod)
}
const ids = new Set(modules.map((m) => m.id))
for (const m of modules) {
  const dropped = m.related.filter((r) => !ids.has(r))
  for (const r of dropped) {
    if (!spec.some((s) => s.id === r)) missing.push(`${m.id}: related ${r} (unknown id)`)
  }
  m.related = m.related.filter((r) => ids.has(r))
}

// coverage over src/components, src/data, and other src dirs
const scopes = ['src/components', 'src/data', 'src/calls', 'src/lib', 'src/auth', 'src/app', 'src/utils', 'src/constants', 'src/types', 'src/hooks', 'src/contexts', 'src/communityChat', 'src/new-home', 'src/locales', 'src/assets', 'src/native'].filter(exists)
const all = scopes.flatMap((s) => allFiles(s)).filter((f) => !/\.(test|spec)\.(ts|tsx|js)$/.test(f))
const ROUTER = new Set(['src/app/AppRouter.tsx', 'src/app/lazyWithRetry.ts', 'src/components/dashboard/routes/index.tsx'])
const unc = all.filter((f) => !covered.has(f) && !ROUTER.has(f))
// collapse to the largest fully-uncovered directories
function collapse(files) {
  const res = new Set(files)
  let changed = true
  while (changed) {
    changed = false
    const byDir = {}
    for (const f of res) { const d = path.posix.dirname(f); (byDir[d] ||= []).push(f) }
    for (const [d, list] of Object.entries(byDir)) {
      if (scopes.includes(d) || d === 'src') continue
      const children = fs.readdirSync(path.join(ROOT, d)).map((n) => `${d}/${n}`)
        .filter((c) => !/\.(test|spec)\.(ts|tsx|js)$/.test(c))
      if (children.every((c) => res.has(c))) { children.forEach((c) => res.delete(c)); res.add(d); changed = true }
    }
  }
  return [...res].sort()
}
const unassigned = collapse(unc)
const out = {
  ...(review ? { review_webapp: true } : {}),
  repo: 'vlink-group/vlink-nexora-fe',
  branch: BRANCH,
  commit: COMMIT,
  platform: PLATFORM,
  router_files: [
    'src/main.tsx', 'src/App.tsx', 'src/app/AppRouter.tsx', 'src/app/lazyWithRetry.ts', 'src/app/RequireAuth.tsx', 'src/app/RequireOnboarded.tsx',
    'src/app/RequireStaffReady.tsx', 'src/app/PosOnboardingLayout.tsx', 'src/app/RootRedirect.tsx', 'src/components/dashboard/routes/index.tsx',
    'src/components/dashboard/constants.tsx', 'src/components/dashboard/layout/sidebarNavigation.ts', 'src/components/dashboard/layout/ownerNavigation.ts',
    'src/components/staff-dashboard/constants.tsx', 'src/components/touchpoints/touchpointSections.ts', 'src/constants/posFrontDesk.ts',
    'src/constants/posReports.ts', 'src/constants/posSalonSettings.ts', 'src/constants/oneQr.ts', 'src/constants/customerApp.ts',
    'src/constants/communityFeed.ts', 'src/components/public/booking/constants.js',
    ...(PLATFORM === 'app' ? ['capacitor.config.json'] : []),
  ].filter((p) => { if (!exists(p)) { warnings.push(`router_files not on ${BRANCH}: ${p}`); return false } return true }),
  modules,
  unassigned,
}
fs.writeFileSync(OUT, JSON.stringify(out, null, 2) + '\n', review ? { flag: 'wx', encoding: 'utf8' } : 'utf8')
console.log(`branch ${BRANCH} @${COMMIT} platform ${PLATFORM}`)
console.log('modules:', modules.length, '| excluded (no path on this branch):', excluded.join(', ') || '-')
console.log('missing:', missing.length ? '\n  ' + missing.join('\n  ') : 0)
console.log('warnings:', warnings.length ? '\n  ' + warnings.join('\n  ') : 0)
console.log('files in scope:', all.length, 'covered:', all.length - unc.length, 'uncovered:', unc.length)
console.log('unassigned entries:', unassigned.length)
console.log('endpoints per module:', modules.map((m) => `${m.id}=${m.api_endpoints.length}`).join(' '))
const allEps = new Set(Object.values(api).flatMap((v) => v.endpoints))
const modEps = new Set(modules.flatMap((m) => m.api_endpoints))
const lost = [...allEps].filter((e) => !modEps.has(e.replace(/([a-z\-])\:id$/, '$1').replace('/calls/hide/:call/', '/calls/hide/:kind/')) && /\/(api|hubs|gifthubs)\//.test(e) && !e.startsWith('ANY '))
console.log('endpoints not in any module:', lost.length, '\n  ' + lost.join('\n  '))
