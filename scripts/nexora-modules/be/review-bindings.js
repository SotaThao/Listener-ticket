'use strict'
const { lstatSync, realpathSync, readFileSync } = require('node:fs')
const { join } = require('node:path')

const PIN = 'd2f4102d72ef3e0ad88172ef20f4407fd78cf57a'

// Optional Webapp-only search hints. Do not put these routes in the App matcher.
function applyReview(mods, { R, BRANCH, COMMIT }) {
  if (BRANCH !== 'master' || COMMIT !== PIN || !Array.isArray(mods))
    throw new Error('Expected pinned master backend and module list')
  const root = realpathSync(R)
  const ids = new Set(mods.map(m => m.id))
  if (ids.size !== mods.length) throw new Error('Duplicate backend ID')
  const pending = []
  const used = new Set()
  const restaurant = names => names.split(' ').map(s => 'Restaurant/' + s)
  const merchant = names => names.split(' ').map(s => 'Merchant/Restaurant/Restaurant' + s + 'Controller')
  const guest = names => names.split(' ').map(s => 'Public/PublicRestaurant' + s + 'Controller')

  function check(rel) {
    if (!/^backend\/src\/[\w./-]+$/.test(rel) || rel.split('/').some(s => !s || s === '.' || s === '..'))
      throw new Error('Invalid review source')
    const file = join(root, rel)
    const stat = lstatSync(file)
    if (realpathSync(file) !== file || !(rel.endsWith('.cs') ? stat.isFile() : stat.isDirectory()))
      throw new Error('Unexpected review source ' + rel)
  }
  function add(id, vi, en, domain, sum, actors, terms, features, ctrls) {
    const kw = terms.split('|')
    if (ids.has(id) || kw.length < 15 || kw.length > 30 || kw.some(k => !k.trim()) || new Set(kw).size !== kw.length)
      throw new Error('Invalid review module ' + id)
    const paths = features.map(s => 'backend/src/Application/Features/' + s)
    paths.forEach(check)
    for (const item of ctrls) {
      const c = Array.isArray(item) ? item[0] : item
      if (/admin/i.test(c) || used.has(c) ||
          !(c === 'AffiliateController' || c === 'CommunityFeaturesController' ||
            (id === 'community-spin' && c === 'PlatformSpinController') || c.startsWith('Merchant/') || c.startsWith('Public/')))
        throw new Error('Unexpected review controller ' + c)
      check('backend/src/Web/Controllers/' + c + '.cs')
      used.add(c)
    }
    ids.add(id)
    pending.push({ id, vi, en, domain, sum, actors, kw, paths, ctrls, rel: [] })
  }

  add('restaurant-management', 'Quản lý nhà hàng', 'Restaurant management',
    'restaurant', 'Quản lý thực đơn, bàn, kho, nhân sự và báo cáo nhà hàng.',
    ['merchant'],
    'nhà hàng|quản lý nhà hàng|thực đơn|danh mục món|giờ mở cửa|bàn ăn|chi phí|tồn kho|bảng lương|chấm công|mã PIN|khách hàng|báo cáo|restaurant settings|menu studio|inventory|payroll',
    restaurant('Access Cameras Expenses Inventory Marketing Menu MenuStudio Payroll Reports Settings StaffPin Tables TimeClock Vertical'),
    merchant('Access Availability Banners Cameras Customers Expenses Inventory MenuCategories Menu MenuStudio Payroll Reports Settings StaffPin StampCard Tables TimeClock'))
  add('restaurant-operations', 'Vận hành nhà hàng', 'Restaurant operations',
    'restaurant', 'Điều phối đón khách, phục vụ, hóa đơn và thanh toán tại nhà hàng.',
    ['merchant', 'staff'],
    'đón khách|xếp bàn|phục vụ bàn|quầy lễ tân|đợt món|phiếu bếp|thu ngân|hóa đơn nhà hàng|thanh toán bàn|hoàn tiền|thẻ quà tặng|restaurant batches|restaurant billing|receptionist|seating|restaurant refunds',
    restaurant('Batches Billing Payments Receptionist Seating'),
    // The controller root is also used by other controllers. Keep these GET paths specific.
    [...merchant('Billing GiftCardPayments Receptionist Refunds'),
      ['Merchant/Restaurant/RestaurantBatchesController', ['batches', 'kitchen', 'order-menu']],
      ['Merchant/Restaurant/RestaurantSeatingController', ['waitlist', 'tickets/active', 'station-counts']]])
  add('public-restaurant', 'Khách dùng bữa', 'Restaurant guest',
    'restaurant', 'Khách xem thực đơn, nhận bàn và kiểm tra hóa đơn.', ['public'],
    'khách dùng bữa|mã QR bàn|quét mã bàn|thực đơn QR|xem món|xem hóa đơn|nhận bàn|khách nhà hàng|ưu đãi nhà hàng|guest menu|guest bill|table QR|public restaurant|guest seating|guest batches|restaurant check-in',
    restaurant('Batches Billing Marketing Menu Seating'),
    guest('Batches Billing Marketing Menu Seating'))
  add('merchant-website', 'Quản lý website', 'Merchant website',
    'website', 'Chủ doanh nghiệp quản lý website của mình.', ['merchant'],
    'website doanh nghiệp|quản lý website|cài đặt website|cấu hình trang|nội dung trang|trang doanh nghiệp|chỉnh sửa website|trang giới thiệu|thiết lập website|merchant website|website settings|website configuration|business website|website management|merchant site',
    ['Website/MerchantWebsiteRequests.cs'], ['Merchant/MerchantWebsiteController'])
  add('public-website', 'Website công khai', 'Public website',
    'website', 'Khách xem website công khai của doanh nghiệp.', ['public'],
    'website công khai|trang công khai|trang cửa hàng|xem website|trang doanh nghiệp|thông tin cửa hàng|khách truy cập|trang giới thiệu|website khách|public website|public site|store website|business page|website visitor|public business page',
    ['Website/PublicWebsiteRequests.cs'], ['Public/PublicWebsiteController'])
  add('business-locations', 'Địa điểm kinh doanh', 'Business locations',
    'business', 'Chủ doanh nghiệp quản lý địa điểm và chi nhánh.', ['merchant'],
    'địa điểm kinh doanh|chi nhánh|địa chỉ cửa hàng|danh sách địa điểm|quản lý chi nhánh|địa điểm cửa hàng|cơ sở kinh doanh|nhiều địa điểm|business locations|business address|store locations|location management|merchant locations|branch locations|business branches',
    ['BusinessLocations'], ['Merchant/BusinessLocationsController'])
  add('pos-gift-card-sales', 'Bán thẻ quà tặng', 'POS gift card sales',
    'pos', 'Bán thẻ quà tặng tại quầy POS.', ['merchant'],
    'bán thẻ quà tặng|thẻ quà tặng POS|mua thẻ quà tặng|thẻ quà tặng tại quầy|giá trị thẻ|mệnh giá thẻ|phiếu quà tặng|bán gift card|gift card sales|POS gift card|sell gift card|gift card purchase|gift card amount|gift card value|gift certificate sales',
    ['Pos/GiftCardSales'], ['Merchant/PosGiftCardSalesController'])
  add('pos-support', 'Hỗ trợ tại quầy', 'POS support',
    'pos', 'Hỗ trợ người dùng trong quá trình sử dụng POS.', ['merchant'],
    'hỗ trợ POS|trợ giúp POS|hỗ trợ tại quầy|sự cố POS|yêu cầu hỗ trợ|liên hệ hỗ trợ|hỗ trợ bán hàng|trợ giúp tại quầy|POS support|POS help|POS assistance|support request|merchant support|checkout support|point of sale help',
    ['Pos/Support'], ['Merchant/PosSupportController'])
  add('affiliate', 'Tiếp thị liên kết', 'Affiliate',
    'affiliate', 'Theo dõi hoạt động giới thiệu và tiếp thị liên kết.', ['merchant', 'staff'],
    'tiếp thị liên kết|giới thiệu khách|mã giới thiệu|liên kết giới thiệu|người giới thiệu|đối tác giới thiệu|chương trình giới thiệu|hoa hồng giới thiệu|affiliate|affiliate program|affiliate link|referral|referral code|referral link|referral commission',
    ['Affiliate'], ['AffiliateController'])
  // This public action is more specific than the legacy admin-portal prefix.
  add('public-homepage', 'Nội dung trên trang chủ', 'Public homepage',
    'public', 'Trang chủ đọc banner đang hoạt động và danh sách gói dịch vụ.', ['public'],
    'banner đang hiển thị|banner công khai|banner trang chủ|ảnh trang chủ|banner đang hoạt động|ảnh quảng bá|biểu ngữ|trang chủ công khai|public banners|active banners|homepage banners|banner list|public homepage|hero banner|home carousel',
    ['Public/Banners/Queries/GetActiveBannersQuery.cs', 'Subscriptions/Queries/GetSubscriptionPackages'],
    [['Public/PublicBannersController', ['active']], 'Public/PublicSubscriptionPackagesController'])
  add('public-deals', 'Ưu đãi công khai', 'Public offers',
    'public', 'Khách lọc danh sách ưu đãi công khai.', ['public'],
    'ưu đãi công khai|trang ưu đãi|danh sách ưu đãi|ngành nghề|cửa hàng ưu đãi|khuyến mại công khai|mã ưu đãi|bộ lọc ưu đãi|public deals|public offers|deal site|offer list|deal industries|deal shops|deal filters',
    ['Public/Offers/GetPublicDealsQuery.cs'], [['Public/PublicOffersController', ['deals']]])
  // Limit search hints to the member/customer queries. The controller also has write actions.
  const spinReads = ['', 'history', 'prizes']
  add('community-spin', 'Vòng quay cộng đồng', 'Community Spin', 'community',
    'Trạng thái tham gia, lịch sử quay và danh sách quà trong Cộng đồng.',
    ['merchant', 'staff', 'customer'],
    'vòng quay cộng đồng|vòng quay Community|lượt quay cộng đồng|lịch sử quay cộng đồng|quà vòng quay cộng đồng|nhiệm vụ vòng quay cộng đồng|trạng thái vòng quay cộng đồng|community spin|platform spin|community spin status|community spin history|community spin prizes|platform spin history|platform spin prizes|platform spin status|vòng quay|spin',
    ['PlatformSpin/Participation/GetPlatformSpinStatusQuery.cs',
      'PlatformSpin/Spins/GetPlatformSpinHistoryQuery.cs',
      'PlatformSpin/Prizes/GetMyPlatformSpinPrizesQuery.cs'],
    [['PlatformSpinController', spinReads]])
  const spin = readFileSync(join(root, 'backend/src/Web/Controllers/PlatformSpinController.cs'), 'utf8')
  if (!spin.includes('[AuthorizeMemberOrCustomer]') || !spin.includes('[Route("api/v1/community/spin")]') ||
      !spinReads.every(path => spin.includes('[HttpGet("' + path + '")]')))
    throw new Error('Unexpected Community Spin source')

  add('community-features', 'Cờ tính năng cộng đồng', 'Community features',
    'community', 'Thiết bị đọc trạng thái tính năng trước khi hiển thị danh sách ứng dụng.', ['merchant', 'staff', 'customer'],
    'trạng thái ứng dụng|cờ tính năng|bật tin nhắn|ứng dụng thành viên|cộng đồng|danh sách ứng dụng|ứng dụng khách hàng|chế độ thiết bị|feature flags|community features|app shell|messages enabled|mobile launcher|app launcher|community flags',
    ['Community/FeatureFlags/GetCommunityFeaturesQuery.cs'], ['CommunityFeaturesController'])

  // The file defines an abstract base plus two controllers. gen.js reads only
  // the first class. Verify the member action, never infer the customer route.
  const source = readFileSync(join(root, 'backend/src/Web/Controllers/AffiliateController.cs'), 'utf8')
  if (!/public abstract class AffiliateControllerBase\s*:\s*ApiControllerBase[^]*?\[HttpGet\("overview"\)\]/.test(source) ||
      !/\[Route\("api\/v1\/affiliate"\)\]\s*public class AffiliateController\s*:\s*AffiliateControllerBase/.test(source))
    throw new Error('Unexpected affiliate route')
  pending.find(m => m.id === 'affiliate').verifiedRoutes = ['/api/v1/affiliate/overview']
  mods.push(...pending)
  return pending.map(m => m.id)
}

module.exports = { applyReview }
