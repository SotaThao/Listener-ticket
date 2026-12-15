// Proposed source bindings for the frozen Webapp tree. No URL or role here grants access.
import { lstatSync, realpathSync, readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { join } from 'node:path'

const PIN = '00496d2b36d362b6129697ec5411871a7d2db070'
const dashboard = '/dashboard/restaurant'
const restaurant = 'src/components/dashboard/views/restaurant'
const pos = 'src/components/dashboard/views/pos'
const repo = name => 'src/data/repositories/' + name + '.ts'
const repos = (...names) => names.map(repo)
const hooks = (...names) => names.map(n => 'src/data/hooks/use' + n + '.ts')
const constants = (...names) => names.map(n => 'src/constants/' + n + '.ts')
const merchant = ['merchant']
const staff = ['staff']
const members = ['merchant', 'staff']
const customers = ['customer']
const guest = ['public']

export function applyReview(spec, { ROOT, BRANCH, PLATFORM, COMMIT }) {
  if (BRANCH !== 'master' || PLATFORM !== 'webapp' || COMMIT !== PIN)
    throw new Error('Review requires the pinned master Webapp source')
  const root = realpathSync(ROOT)
  const next = new Map(spec.map(m => [m.id, m]))
  if (next.size !== spec.length) throw new Error('Duplicate module ID')

  function source(p) {
    if (!/^src\/[\w./-]+$/.test(p) || p.split('/').some(s => !s || s === '.' || s === '..'))
      throw new Error('Invalid review source')
    const file = join(root, p)
    const stat = lstatSync(file)
    if (realpathSync(file) !== file ||
        !(p.includes('.') ? stat.isFile() : stat.isDirectory()))
      throw new Error('Unexpected review source ' + p)
  }

  function add(id, name_vi, name_en, actors, routes, fe_paths, keywords, options = {}) {
    if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id) || next.has(id))
      throw new Error('Invalid or duplicate review ID ' + id)
    if (!actors.length || !routes.length || !fe_paths.length ||
        !actors.every(a => ['public', 'merchant', 'customer', 'staff'].includes(a)) ||
        routes.some(r => !r.startsWith('/') || r.includes('*')))
      throw new Error('Invalid review scope ' + id)
    fe_paths.forEach(source)
    Object.keys(options.extra_endpoints_from || {}).forEach(source)
    next.set(id, {
      id, name_vi, name_en, actors, routes, fe_paths, keywords,
      summary_vi: name_vi + '. ' + keywords.join(', ') + '.',
      docs: [], related: [], ...options, platforms: ['webapp'],
    })
  }

  function extend(id, paths, routes = [], obsolete = [], extra = {}) {
    const old = next.get(id)
    if (!old || obsolete.some(p => !old.fe_paths.includes(p)))
      throw new Error('Stale review extension ' + id)
    paths.forEach(source)
    Object.keys(extra).forEach(source)
    const retained = old.fe_paths.filter(p => !obsolete.includes(p))
    next.set(id, {
      ...old, fe_paths: [...new Set([...retained, ...paths])],
      routes: [...new Set([...old.routes, ...routes])],
      extra_endpoints_from: { ...old.extra_endpoints_from, ...extra },
    })
  }

  source('src/constants/restaurantRoutes.ts')
  const areas = (...names) => names.map(n => restaurant + '/' + n)
  const stations = ['host', 'service', 'kitchen', 'cashier']
  const shared = [...constants('restaurantRoutes'), ...repos('restaurant'), ...hooks('RestaurantVertical')]
  const stationPaths = [
    ...areas(...stations, 'order', 'pos', 'restaurantBusinessContext.tsx'), ...shared,
    ...repos('restaurantBatches', 'restaurantBilling', 'restaurantHost', 'restaurantKitchen', 'restaurantPayments'),
    ...hooks('RestaurantBatches', 'RestaurantBilling', 'RestaurantHost', 'RestaurantKitchen', 'RestaurantPayments'),
  ]
  // createRestaurantStaffApi and createRestaurantGuestApi construct the base dynamically.
  // Keep only GET examples checked at both ends. Generic /restaurant roots are not endpoints.
  const stationEndpoints = {
    ep_include: '^GET /api/v1/merchant/restaurant/',
    extra_endpoints: ['GET /api/v1/merchant/restaurant/:id/waitlist', 'GET /api/v1/merchant/restaurant/:id/tickets/active'],
  }
  add('restaurant-management', 'Quản lý nhà hàng', 'Restaurant management', merchant,
    [dashboard, ...['setup', 'settings', 'marketing', 'reports', 'menu', 'tables', 'staff', 'inventory',
      'expenses', 'customers', 'staff/roles-permissions', 'marketing/customers', 'marketing/banners',
      'marketing/campaigns', 'marketing/sms-campaigns'].map(s => dashboard + '/' + s)],
    [...shared, ...areas('admin', 'marketing', 'staff', 'setup', 'settings', 'reports', 'RestaurantVerticalGuard.tsx'),
      ...constants('restaurantMarketing'),
      ...repos('restaurantExpenses', 'restaurantInventory', 'restaurantMarketing', 'restaurantMenu',
        'restaurantPayroll', 'restaurantReports', 'restaurantSettings', 'restaurantTables',
        'restaurantTimeClock', 'restaurantVertical')],
    ['thực đơn nhà hàng', 'quản lý bàn', 'chi phí nhà hàng', 'kho nhà hàng', 'restaurant management'],
    { ep_include: '^GET /api/v1/merchant/restaurant/',
      extra_endpoints: ['GET /api/v1/merchant/restaurant/:id/settings'],
      related: ['restaurant-owner-stations', 'pos-sms-marketing'] })
  add('restaurant-owner-stations', 'Điều hành nhà hàng', 'Restaurant owner stations', merchant,
    stations.map(s => dashboard + '/' + s), stationPaths,
    ['đón khách nhà hàng', 'bếp nhà hàng', 'thu ngân nhà hàng', 'restaurant cashier'],
    { ...stationEndpoints, related: ['restaurant-management'] })
  const staffBase = '/staff/salons/:businessId/restaurant'
  add('restaurant-staff-stations', 'Trạm làm việc của nhân viên nhà hàng', 'Restaurant staff stations', staff,
    [staffBase, ...stations.map(s => staffBase + '/' + s)],
    [...stationPaths, ...areas('RestaurantStaffRoute.tsx')],
    ['nhân viên nhà hàng', 'phục vụ bàn', 'trạm bếp', 'restaurant staff'], stationEndpoints)
  add('restaurant-guest', 'Khách dùng bữa', 'Restaurant guest', guest,
    ['', '/check-in', '/t/:qrToken', '/menu', '/bill'].map(s => '/r/:slug' + s),
    ['src/components/public/restaurant', ...constants('restaurantRoutes'), ...hooks('RestaurantGuest'),
      ...repos('restaurant', 'restaurantGuest', 'restaurantGuestToken')],
    ['quét mã bàn', 'thực đơn QR', 'hóa đơn tại bàn', 'restaurant guest', 'guest bill'],
    { ep_include: '^GET /api/v1/public/restaurant/', extra_endpoints: ['GET /api/v1/public/restaurant/:slug/menu'] })

  // Member and customer routes share views but never exchange role sets.
  const flags = { [repo('communityWaveD')]: '^GET /api/v1/community/features$' }
  const sharedShell = ['src/components/app-shell', ...constants('appShell'), ...hooks('CommunityWaveD')]
  const messages = ['src/components/messages-app', ...constants('messagesApp', 'communityConnect'),
    ...hooks('CommunityChat', 'CommunityConnect'), ...repos('communityChat', 'communityConnect')]
  for (const [kind, prefix, actors, label] of [
    ['member', '', members, 'thành viên'], ['customer', '/rewards', customers, 'khách hàng'],
  ]) {
    const route = prefix + '/messages'
    const sections = ['messages', 'calls', 'groups', 'contacts', 'privacy']
    add(kind + '-apps', 'Ứng dụng của ' + label, kind + ' app launcher', actors,
      [prefix + '/apps'], sharedShell, ['danh sách ứng dụng', 'màn hình ứng dụng', 'app launcher'],
      { extra_endpoints_from: flags })
    add(kind + '-messages', 'Tin nhắn của ' + label, kind + ' messages', actors,
      [route, ...sections.map(s => route + '?section=' + s)], messages,
      ['tin nhắn', 'hộp thư', 'nhóm chat', 'danh bạ', 'messages app', 'messenger'],
      { ep_include: '^GET /api/v1/community/(chat|connect)/',
        related: ['community-chat', 'community-calls', kind + '-apps'] })
  }

  for (const [area, code, vi, en, constant] of [
    ['branches', 'businessLocations', 'Chi nhánh', 'branches', 'businessLocation'],
    ['kitchen', 'posKitchen', 'Bếp POS', 'kitchen', 'posKitchen'],
    ['cameras', 'posCameras', 'Camera tại quầy', 'cameras', 'posCameras'],
    ['support', 'posSupport', 'Hỗ trợ tại quầy', 'support', 'posSupport'],
  ]) {
    const paths = [pos + '/' + area, ...constants(constant), repo(code)]
    add('pos-' + area, vi, 'POS ' + en, merchant, ['/dashboard/pos/' + area], paths,
      [vi, 'POS ' + en], { ep_include: area === 'branches' ? '^GET /api/v1/merchant/businesses/' : '^GET ' })
    if (area === 'cameras')
      add('staff-cameras', 'Camera của nhân viên', 'Staff cameras', staff, ['/staff/salons/:businessId/cameras'],
        [...paths, 'src/components/staff-dashboard/views/StaffSalonCameras.tsx'],
        ['quyền xem camera của nhân viên', 'staff cameras'], { ep_include: '^GET ' })
  }

  const website = [...constants('businessWebsite'), ...hooks('BusinessWebsite'), repo('businessWebsite')]
  add('pos-website', 'Cấu hình website cửa hàng', 'Merchant website', merchant,
    ['/dashboard/pos/settings/website'], [pos + '/website', ...website],
    ['cài đặt website', 'trình dựng website', 'website studio'],
    { ep_include: '^GET /api/v1/merchant/website/', related: ['pos-salon-settings'] })
  add('public-website', 'Website cửa hàng công khai', 'Public business website', guest,
    ['/w/:businessSlug'], ['src/components/public/website', ...website],
    ['trang web cửa hàng', 'website công khai', 'public website'],
    { ep_include: '^GET /api/v1/public/websites/' })
  add('public-deal-site', 'Ưu đãi công khai', 'Public deal site', guest,
    ['/deal-site', ...['offers', 'other-offers', 'imported-offers', 'fanpage-offers']
      .flatMap(s => ['/deal-site/' + s + '/:offerId', '/deal-site/' + s + '/:offerId/:offerSlug'])],
    ['src/components/deal-site', ...constants('dealSite'), repo('communityDeals')],
    ['trang ưu đãi', 'ưu đãi công khai', 'deal site'],
    { ep_include: '^GET /api/v1/public/deals', related: ['community-deals'] })

  // SHOW_FUTURE_UNIT_ENTRY is false in production at this pin. Keep these in the QA denominator.
  for (const [kind, prefix, actors] of [['merchant', '/dashboard', merchant], ['staff', '/staff', staff]]) {
    add(kind + '-affiliate', 'Tiếp thị liên kết (' + kind + ')', kind + ' affiliate', actors,
      [prefix + '/affiliate'], ['src/components/future-unit', ...constants('futureUnit'), repo('futureUnit')],
      ['tiếp thị liên kết', 'mạng lưới giới thiệu', 'affiliate', 'future unit'],
      { ep_include: '^GET /api/v1/affiliate/', extra_endpoints: ['GET /api/v1/affiliate/overview'] })
  }

  extend('auth-login', ['src/app/CrossSiteHandoffPage.tsx', 'src/app/CrossSiteReceivePage.tsx',
    'src/app/SessionUnavailableScreen.tsx', ...constants('crossSiteSignIn')], ['/sso/handoff', '/sso/receive'])
  extend('customer-loyalty-app', ['src/components/customer-flow/verification', repo('customerVerification')])
  // StoryRail mounts StoryEditorHost, which imports the separate singular story tree.
  // The Community tab has its own program. POS Lucky Rewards uses different screens.
  source('src/components/platform-spin/PlatformSpinTab.tsx')
  add('community-spin', 'Vòng quay cộng đồng', 'Community Spin', [...members, ...customers],
    ['/dashboard/community?tab=spin', '/staff/community?tab=spin', '/rewards/community?tab=spin'],
    ['src/components/platform-spin', ...constants('platformSpin'), ...hooks('PlatformSpin'),
      repo('platformSpin'), 'src/types/platformSpin.ts'],
    ['vòng quay cộng đồng', 'vòng quay Community', 'lượt quay cộng đồng', 'quà vòng quay cộng đồng',
      'lịch sử quay cộng đồng', 'nhiệm vụ vòng quay cộng đồng', 'Community Spin', 'platform spin',
      'community spin history', 'community spin prizes', 'community spin missions', 'vòng quay', 'spin'],
    { ep_include: '^GET /api/v1/community/spin(?:/(?:history|prizes))?$', related: ['community-feed'] })

  extend('community-feed', ['src/components/community/reel', 'src/components/community/story',
    ...hooks('ReelComposerFeeds')])
  // LivePostPanel uses useInView. Live and the assistant share the broadcaster state.
  extend('community-live', ['src/hooks/useInView.ts', 'src/calls/broadcasterScreenState.ts'])
  extend('merchant-ai-assistant', ['src/calls/broadcasterScreenState.ts'])
  extend('pos-gift-card', [repo('posGiftCardSales')])
  // Existing IDs only. A route narrows the case, never conveys operations access.
  const staffDesk = '/staff/salons/:businessId/front-desk?tab='
  for (const [id, tabs] of [
    ['pos-booking', ['booking']],
    ['pos-customers', ['customer']],
    ['pos-reports', ['report']],
    ['pos-turn-board', ['turnboard', 'staff']],
    ['pos-tickets-checkout', ['orderlist', 'estimate', 'completed', 'checkoutcustomer']],
  ]) {
    if (!next.get(id)?.actors.includes('staff')) throw new Error('Missing staff scope ' + id)
    extend(id, [], tabs.map(tab => staffDesk + tab))
  }
  extend('public-deal-site', [], ['/deal/:offerId', '/deal/:offerId/:offerSlug'])
  extend('homepage-public', [repo('banners')], [], [],
    { [repo('subscriptionPayments')]: '^(GET|ANY) /api/v1/public/subscription-packages$' })
  extend('oneqr-merchant-config', constants('industryIconKeys'), [], constants('industryIconPaths'))
  extend('public-booking', ['src/components/public/booking/PublicBookingPage.jsx'], [],
    ['src/components/public/PublicBookingPage.tsx'])
  extend('community-chat', [], [], ['src/lib/hubConnectionLifecycle.ts', 'src/data/communityChatMarkRead.ts'])

  // Only exact business sources from this reviewed tree can supply additional GĐ1 evidence.
  const inventory = JSON.parse(readFileSync(new URL('../webapp-inventory.json', import.meta.url), 'utf8'))
  if (inventory.pin !== COMMIT) throw new Error('Stale Webapp inventory')
  for (const [file, { kind, owners, blob }] of Object.entries(inventory.entries)) {
    source(file)
    const data = readFileSync(join(root, file))
    const id = createHash('sha1').update('blob ' + data.length + '\0').update(data).digest('hex')
    if (id !== blob || owners.some(o => !next.has(o))) throw new Error('Inventory mismatch ' + file)
    if (kind !== 'module') continue
    if (owners.length !== 1 || file.endsWith('.test.tsx')) throw new Error('Invalid owner ' + file)
    extend(owners[0], [file])
  }

  // A subview is not an alias of its host. Do not add these routes to search hints.
  for (const [id, actor, host, route, file] of [
    ['reviews', 'public', 'oneqr-public-page', '/o/:businessSlug',
      'src/components/public/reviews/BusinessReviewsPanel.tsx'],
    ['pos-services-catalog', 'staff', 'pos-tickets-checkout', staffDesk + 'estimate',
      pos + '/PosServiceCatalogPanel.tsx'],
    ['merchant-ai-assistant', 'merchant', 'dashboard-shell', '/dashboard',
      'src/components/ai-assistant/AiAssistantLauncher.tsx'],
  ]) {
    const child = next.get(id)
    const parent = next.get(host)
    if (!child?.actors.includes(actor) || !parent?.actors.includes(actor) ||
        !parent.routes.includes(route) || child.routes.includes(route) || child.embedded)
      throw new Error('Invalid embedded scope ' + id)
    source(file)
    next.set(id, { ...child, embedded: [{ actor, host, route, source: file }] })
  }
  // Match short reports on embedded controls without turning their host URL into a synonym.
  for (const [id, terms] of [
    ['pos-loyalty', ['đổi điểm', 'dùng điểm']],
    ['pos-gift-card', ['thẻ quà', 'trạng thái cấp thẻ']],
    ['pos-card-payments-refunds', ['máy thanh toán']],
  ]) {
    const row = next.get(id)
    next.set(id, { ...row, keywords: [...row.keywords, ...terms] })
  }

  // These actions require excerpts from both the order surface and the child.
  const host = 'pos-tickets-checkout'
  const checkout = ['orderlist', 'checkoutcustomer']
  for (const [id, tabs, child, caller] of [
    ['pos-gift-card', ['completed'], 'PosGiftCardIssueStatus', 'PosCompletedOrdersPanel'],
    ['pos-loyalty', checkout, 'RewardRedemptionPanel', 'PosOrderWorkspace'],
    ['pos-card-payments-refunds', checkout, 'PosPaymentStationPanel', 'PosOrderWorkspace'],
  ]) {
    const row = next.get(id)
    const file = pos + '/' + child + '.tsx'
    const hostFile = pos + '/' + caller + '.tsx'
    if (!row?.actors.includes('staff') || row.embedded || !row.fe_paths.includes(file)
        || !next.get(host).fe_paths.includes(hostFile)) throw new Error('Invalid order source ' + id)
    source(file)
    source(hostFile)
    const embedded = tabs.map(tab => {
      const route = staffDesk + tab
      if (!next.get(host).routes.includes(route)) throw new Error('Missing order route ' + route)
      return { actor: 'staff', host, route, source: file, host_source: hostFile }
    })
    next.set(id, { ...row, embedded })
  }
  spec.splice(0, spec.length, ...next.values())
}
