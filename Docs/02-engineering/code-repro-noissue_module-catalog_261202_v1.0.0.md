# Danh mục module Nexora (BE + FE Webapp + FE App)

**noissue · v1.0.0 · 02/12/2026 · Owner AlexChu · Trạng thái: khảo sát lại theo nhánh gốc mới nhất, chờ Owner duyệt**

Danh mục giúp assistant chọn đúng nền tảng, phân loại case vào đúng tính năng của Nexora, rồi chỉ tìm code trong đường dẫn của module đó thay vì cả repo. Xem [Product Doc](../01-product/code-repro-noissue_product_261202_v1.0.0.md) §3.

- Dữ liệu máy đọc: [code-repro-noissue_module-catalog_261202_v1.0.0.json](code-repro-noissue_module-catalog_261202_v1.0.0.json)
- Script sinh lại: `scripts/nexora-modules/` (xem README trong thư mục).

## 1. Tóm tắt

| | BE | FE · Webapp | FE · App |
|---|---|---|---|
| Repo · nhánh gốc | `vlink-group/vlink-nexora` · `master` | `vlink-group/vlink-nexora-fe` · `master` | `vlink-group/vlink-nexora-fe` · `app-master` |
| Commit đã khảo sát | `526448c` | `a0e7fa8` | `d2158f1` |
| Chạy ở đâu | API .NET 8 | Trình duyệt | App iOS/Android (Capacitor) |
| Số module | 70 | 76 | 77 |
| Độ phủ | 46/46 thư mục Features, 3.331/3.331 file feature, 305/305 controller, 400/400 entity, 50/50 job | 2.909/2.995 file; phần còn lại là UI/hook/util dùng chung | 2.859/2.943 file; phần còn lại là UI/hook/util dùng chung |
| Endpoint FE khớp route BE | — | 1395/1400 | 1372/1377 |

Mỗi module có: tên tiếng Việt, tóm tắt nghiệp vụ, vai người dùng, **từ khoá** (có dạng không dấu và nhãn UI), **đường dẫn code**, route màn hình (FE) hoặc route API (BE), entity, tài liệu sẵn có trong repo, module liên quan. Module FE có `platforms` và `be_modules` (module BE nó gọi, kèm số endpoint). Module BE có `fe_modules.webapp` và `fe_modules.app`.

## 2. Cách assistant dùng danh mục

1. **Chọn nền tảng FE:** "trên app", "iPhone", "Android", "cập nhật app", "thông báo đẩy" → App (`app-master`). "Trên web", "trình duyệt", "máy tính" → Webapp (`master`). Chưa rõ thì xét cả hai.
2. So từ khoá, route, tên màn hình với danh mục của nền tảng đó, chọn 1–3 module khớp nhất (FE hoặc BE).
3. Từ module FE đi sang `be_modules` (và ngược lại) để có đủ luồng FE → API → BE.
4. Chỉ tìm và đọc code trong `fe_paths` / `be_paths` của các module đã chọn, trên đúng nhánh của nền tảng.
5. Không khớp module nào, hoặc tìm trong module không thấy: mở rộng ra cả repo và ghi rõ trong mục Evidence.

## 3. BE `vlink-group/vlink-nexora` · `master` — theo nhóm nghiệp vụ

### ai-assistant (2)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `ai-assistant-merchant` | Trợ lý AI cho chủ tiệm (Nexi) | Nexi, trợ lý AI, tro ly AI, AI assistant, chat AI, chatbot | community-jobs, merchant-ai-assistant | community-jobs, merchant-ai-assistant |
| `ai-assistant-customer` | Trợ lý AI cho khách (OneQR & app khách) | trợ lý khách, customer assistant, chat trên OneQR, AI trên landing, AI check-in, AI đặt lịch cho khách | customer-ai-assistant | customer-ai-assistant |

### ai-hub (7)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `voice-tenant-setup` | AI Hub – Thiết lập, số điện thoại & nhân viên cho AI | AI Hub, lễ tân AI, le tan AI, AI receptionist, voice receptionist, NexoraVoice | ai-hub-voice | ai-hub-voice |
| `voice-calls` | AI Hub – Cuộc gọi AI, giọng đọc & lead | cuộc gọi, cuoc goi, call, gọi điện, AI nghe máy, AI answer | ai-hub-voice | ai-hub-voice |
| `voice-knowledge` | AI Hub – Tài liệu kiến thức & câu hỏi chưa trả lời | tài liệu kiến thức, tai lieu, knowledge, knowledge base, tải tài liệu, upload document | ai-hub-voice | ai-hub-voice |
| `voice-booking` | AI Hub – Đặt lịch qua AI (NexoraVoice booking) | đặt lịch qua AI, AI booking, voice booking, đặt lịch qua điện thoại, phone booking, AI đặt lịch | ai-hub-voice, public-booking | ai-hub-voice, public-booking |
| `sms-campaigns` | SMS & chiến dịch SMS | SMS, tin nhắn, tin nhan, chiến dịch, chien dich, campaign | pos-sms-marketing | pos-sms-marketing |
| `voice-credits-usage` | AI Hub – Gói, credit, mức dùng & dùng thử | credit, mua credit, buy credits, nạp credit, gói AI, plan | ai-hub-voice | ai-hub-voice |
| `a2p-10dlc` | Đăng ký A2P 10DLC & đồng ý nhận SMS | A2P, 10DLC, a2p 10dlc, đăng ký SMS, đăng ký thương hiệu, brand registration | customer-tip-flow, pos-sms-marketing, service-applications-a2p | customer-tip-flow, pos-sms-marketing, service-applications-a2p |

### billing (3)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `subscriptions-billing` | Gói đăng ký & thanh toán gói | gói, goi, gói dịch vụ, subscription, đăng ký gói, package | subscriptions-billing | subscriptions-billing |
| `service-applications` | Đơn đăng ký dịch vụ (máy quẹt thẻ / Crypto Gateway) | đơn đăng ký dịch vụ, service application, đăng ký máy quẹt thẻ, card terminal application, Crypto Gateway, cổng crypto | service-applications-a2p | service-applications-a2p |
| `vlinkpay-integration` | Tích hợp VlinkPay (ví, KYC, kích hoạt) | VlinkPay, vlink pay, ví VlinkPay, wallet, kích hoạt VlinkPay, activate | settings-profile-security | settings-profile-security |

### community (14)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `community-feed` | Community – Bảng tin, bài đăng & story | community, cộng đồng, cong dong, bảng tin, bang tin, feed | community-feed, community-friends-profile, community-groups, community-marketplace | community-feed, community-friends-profile, community-groups, community-marketplace |
| `community-groups-marketplace` | Community – Nhóm & chợ mua bán | nhóm, nhom, group, tham gia nhóm, join group, rời nhóm | community-groups, community-marketplace | community-groups, community-marketplace |
| `community-moderation-boost` | Community – Kiểm duyệt & bài nổi bật trả phí | kiểm duyệt, kiem duyet, moderation, báo cáo vi phạm, report post, vi phạm | community-feed | community-feed |
| `community-pages` | Community – Trang (Fanpage) | trang, fanpage, fan page, page, trang tiệm, business page | community-pages, reviews | community-pages, reviews |
| `community-chat-calls-meet` | Community – Tin nhắn, cuộc gọi & họp (Meet) | tin nhắn, tin nhan, chat, nhắn tin, message, nhóm chat | community-calls, community-chat, community-feed, community-meet | community-calls, community-chat, community-feed, community-meet |
| `community-friends-profile` | Community – Bạn bè, theo dõi & trang cá nhân | bạn bè, ban be, friend, kết bạn, ket ban, lời mời kết bạn | community-feed, community-friends-profile, community-groups, community-shell | community-feed, community-friends-profile, community-groups, community-shell |
| `community-live` | Community – Phát trực tiếp (Live) | live, livestream, phát trực tiếp, phat truc tiep, live stream, xem live | community-live | community-live |
| `community-jobs-service-listings` | Community – Việc làm & thuê dịch vụ | việc làm, viec lam, job, tuyển dụng, tuyen dung, tuyển thợ | community-jobs, community-shell | community-jobs, community-shell |
| `community-extra-shifts` | Community – Ca làm thêm | ca làm thêm, ca lam them, extra shift, shift, đăng ca, post shift | community-feed, community-friends-profile, community-groups, community-jobs | community-feed, community-friends-profile, community-groups, community-jobs |
| `community-deals-grand-opening` | Community – Ưu đãi, Deal Match & Khai trương | deal, ưu đãi, uu dai, ví coupon, coupon wallet, Ví NEXORA | community-deals, community-live | community-deals, community-live |
| `community-blog-news` | Blog & Tin tức | blog, bài viết, bai viet, article, tin tức, tin tuc | community-blog-news | community-blog-news |
| `community-salon-listings-realestate` | Sang nhượng tiệm & Địa ốc (The Nail Hub) | sang nhượng tiệm, sang nhuong, bán tiệm, ban tiem, salon for sale, tin bán tiệm | community-marketplace | community-marketplace |
| `business-listings` | Kho hồ sơ doanh nghiệp (Listings), claim & nạp dữ liệu | listing, hồ sơ doanh nghiệp, kho hồ sơ, danh bạ tiệm, directory, gian hàng | business-listings |  |
| `public-links-share-cards` | Link công khai (@handle) & thẻ chia sẻ | link công khai, link cong khai, public link, handle, @handle, @nickname | community-friends-profile, public-handle-links | community-friends-profile |

### customer-engagement (5)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `pos-customers-crm` | Khách hàng (CRM) của tiệm | khách hàng, khach hang, customer, CRM, hồ sơ khách, danh sách khách | ai-hub-voice, pos-customers, pos-services-catalog, pos-sms-marketing | ai-hub-voice, pos-customers, pos-services-catalog, pos-sms-marketing |
| `pos-promotions-discounts` | Khuyến mãi, coupon & giảm giá | khuyến mãi, khuyen mai, promotion, giảm giá, giam gia, discount | oneqr-public-page, pos-promotions, pos-sms-marketing | oneqr-public-page, pos-promotions, pos-sms-marketing |
| `pos-spin-wheel` | Vòng quay của tiệm (Spin Wheel) | vòng quay, vong quay, spin wheel, spin, quay thưởng, quay trúng thưởng | customer-shop-app, pos-spin-wheel |  |
| `loyalty-rewards` | Loyalty – Tích điểm & đổi quà | tích điểm, tich diem, điểm, diem, points, loyalty | customer-loyalty-app, oneqr-merchant-config, pos-loyalty | customer-loyalty-app, oneqr-merchant-config, pos-loyalty |
| `customer-app` | Ứng dụng khách hàng (Rewards app) | app khách, app khach, customer app, rewards app, /rewards, tiệm của tôi | customer-loyalty-app, customer-shop-app | customer-loyalty-app, customer-shop-app |

### identity (4)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `customer-auth` | Đăng nhập khách hàng (OTP) | đăng nhập khách, customer login, OTP khách, mã OTP, ma otp, không nhận được mã | customer-loyalty-app | customer-loyalty-app |
| `auth-login` | Đăng nhập / đăng ký (Merchant & Staff) | đăng nhập, dang nhap, login, sign in, đăng ký, dang ky | auth-login, dashboard-shell, merchant-register, support-legal | auth-login, dashboard-shell, merchant-register, support-legal |
| `user-profile-kyc-pin` | Hồ sơ người dùng, KYC/KYB & mã PIN | hồ sơ, ho so, profile, thông tin cá nhân, avatar, ảnh đại diện | auth-login, settings-profile-security, staff-registration-invite | auth-login, settings-profile-security, staff-registration-invite |
| `notifications-push` | Thông báo & push | thông báo, thong bao, notification, push, không nhận được thông báo, chuông | notifications | app-push-notifications, notifications |

### merchant (5)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `merchant-onboarding-profile` | Thiết lập tiệm, hồ sơ & giờ mở cửa | tạo tiệm, tao tiem, onboarding, thiết lập tiệm, setup business, thông tin tiệm | ai-hub-voice, auth-login, customer-shop-app, merchant-onboarding | ai-hub-voice, auth-login, customer-shop-app, merchant-onboarding |
| `merchant-staff-management` | Quản lý nhân viên của tiệm | nhân viên, nhan vien, staff, thợ, mời nhân viên, invite staff | auth-login, merchant-staff-management, settings-profile-security, staff-dashboard-home | auth-login, merchant-staff-management, settings-profile-security, staff-dashboard-home |
| `touchpoints-qr-cards` | Điểm chạm, mã QR & thẻ vật lý | điểm chạm, diem cham, touchpoint, touch point, QR, mã QR | dashboard-overview, touchpoints-qr-nfc | dashboard-overview, touchpoints-qr-nfc |
| `certifications` | Chứng chỉ nhân viên | chứng chỉ, chung chi, certificate, certification, chứng nhận, chung nhan | certificates | certificates |
| `payment-methods` | Phương thức nhận tiền | phương thức nhận tiền, phuong thuc nhan tien, payment method, nơi nhận tiền, Zelle, Venmo | payout-methods | payout-methods |

### oneqr (5)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `oneqr-config-landing` | OneQR – Cấu hình & trang landing | OneQR, one qr, oneqr, QR tổng, landing, trang OneQR | oneqr-merchant-config, oneqr-public-page, reviews | oneqr-merchant-config, oneqr-public-page, reviews |
| `oneqr-nearby-offers` | OneQR – Khám phá quanh đây & ưu đãi công khai | quanh đây, gần đây, gan day, nearby, khám phá, kham pha | community-deals, community-pages, direct-payment-public, oneqr-public-page | community-deals, community-pages, direct-payment-public, oneqr-public-page |
| `paid-boost-ads-credit` | Paid Boost & Ads Credit (quảng cáo trả phí) | paid boost, quảng cáo, quang cao, ads, quảng cáo trả phí, paid ad | ai-ads-credit, oneqr-public-page, pos-promotions | ai-ads-credit, oneqr-public-page, pos-promotions |
| `oneqr-earnings` | OneQR Earnings – điểm & ví | OneQR Earnings, thu nhập OneQR, điểm OneQR, OneQR points, tham gia quảng cáo, participation | oneqr-earnings-advertising | oneqr-earnings-advertising |
| `sponsor-referral` | Sponsor – hoa hồng giới thiệu | sponsor, hoa hồng giới thiệu, hoa hong gioi thieu, referral commission, người giới thiệu, sponsor tree | sponsor-program | sponsor-program |

### platform (2)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `admin-portal` | Cổng quản trị Admin & cấu hình hệ thống | admin, quản trị, quan tri, admin portal, cổng admin, người dùng | auth-login, dashboard-overview | app-updates-version, auth-login, dashboard-overview |
| `platform-shared` | Nền tảng dùng chung (upload, địa lý, cache, middleware) | upload ảnh, upload image, ảnh lỗi, HEIC, file, quốc gia | community-feed, oneqr-public-page | community-feed, oneqr-public-page |

### pos (14)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `pos-front-desk-tickets` | POS – Phiếu dịch vụ / quầy lễ tân | phiếu, phieu, ticket, phiếu dịch vụ, quầy lễ tân, le tan | pos-loyalty, pos-reports, pos-sms-marketing, pos-staff-profiles | pos-loyalty, pos-reports, pos-sms-marketing, pos-staff-profiles |
| `pos-direct-checkout` | POS – Thanh toán nhanh, bán sản phẩm & bảng giá | thanh toán nhanh, thanh toan nhanh, direct checkout, quick checkout, khách vãng lai, walk-in | pos-loyalty, pos-reports, pos-staff-profiles, pos-tickets-checkout | pos-loyalty, pos-reports, pos-staff-profiles, pos-tickets-checkout |
| `pos-ticket-adjustment-cancel` | POS – Điều chỉnh / hủy phiếu | hủy phiếu, huy phieu, cancel ticket, void, điều chỉnh phiếu, dieu chinh | pos-reports, pos-sms-marketing, pos-tickets-checkout | pos-reports, pos-sms-marketing, pos-tickets-checkout |
| `pos-payments` | POS – Thanh toán, máy quẹt thẻ & hoá đơn | thanh toán, thanh toan, payment, quẹt thẻ, quet the, card reader | pos-card-payments-refunds, pos-loyalty, pos-receipt-printer, pos-reports | pos-card-payments-refunds, pos-loyalty, pos-receipt-printer, pos-reports |
| `pos-turn-board` | POS – Bảng lượt thợ | bảng lượt, bang luot, turn board, lượt, luot, xoay lượt | pos-turn-board | pos-turn-board |
| `pos-booking` | POS – Đặt lịch & thưởng đặt lịch | đặt lịch, dat lich, booking, lịch hẹn, lich hen, appointment | pos-booking, public-booking | pos-booking, public-booking |
| `pos-check-in` | POS – Check-in, kiosk & SMS báo chờ | check-in, checkin, check in, khách đến, quét QR check-in, kiosk | checkin-kiosk-devices, checkin-public, checkin-setup-qr-print, pos-front-desk-checkin | checkin-kiosk-devices, checkin-public, checkin-setup-qr-print, pos-front-desk-checkin |
| `pos-time-clock-beep` | POS – Chấm công & beep thợ | chấm công, cham cong, time clock, clock in, clock out, vào ca | pos-sms-marketing, pos-time-clock-beeper | pos-sms-marketing, pos-time-clock-beeper |
| `pos-staff-profiles-skills` | POS – Hồ sơ thợ, cấp bậc & tay nghề | hồ sơ thợ, ho so tho, staff profile, technician, thợ nail, cấp bậc | pos-sms-marketing, pos-staff-profiles, pos-turn-board | pos-sms-marketing, pos-staff-profiles, pos-turn-board |
| `pos-weekly-payroll` | POS – Lương tuần & hoa hồng | lương, luong, payroll, lương tuần, weekly payroll, hoa hồng | pos-sms-marketing, taxiq-payroll | pos-sms-marketing, taxiq-payroll |
| `pos-technician-workspace` | POS – Không gian làm việc của thợ | work order, phiếu của thợ, thợ tự nhận, my tickets, app thợ, app nhân viên | pos-loyalty, pos-reports, pos-tickets-checkout, staff-work-orders-calendar | pos-loyalty, pos-reports, pos-tickets-checkout, staff-work-orders-calendar |
| `pos-reports` | POS – Báo cáo | báo cáo, bao cao, report, doanh thu, doanh thu tiệm, store income | pos-reports, pos-sms-marketing | pos-reports, pos-sms-marketing |
| `pos-roles-access` | POS – Vai trò, phân quyền & thiết lập | phân quyền, phan quyen, quyền, permission, role, vai trò | pos-front-desk-checkin, pos-sms-marketing, pos-staff-profiles | pos-front-desk-checkin, pos-sms-marketing, pos-staff-profiles |
| `pos-services-catalog` | Dịch vụ, danh mục & sản phẩm | dịch vụ, dich vu, service, danh mục, danh muc, category | ai-hub-voice, pos-services-catalog, pos-sms-marketing, public-booking | ai-hub-voice, pos-services-catalog, pos-sms-marketing, public-booking |

### taxiq (6)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `taxiq-owner-setup` | TaxIQ – Năm thuế, khấu trừ & tài sản của chủ tiệm | TaxIQ, thuế, thue, tax, năm thuế, tax year | taxiq-owner, taxiq-payroll, taxiq-staff | taxiq-owner, taxiq-payroll, taxiq-staff |
| `taxiq-payroll-forms` | TaxIQ – Payroll runs, 1099-NEC & biểu mẫu | payroll, chạy lương, payroll run, khấu trừ thuế lương, withholding, 1099 | taxiq-owner, taxiq-payroll | taxiq-owner, taxiq-payroll |
| `taxiq-ledger-estimate` | TaxIQ – Sổ thuế, ước tính & nhắc nộp | sổ thuế, so thue, tax ledger, ước tính thuế, tax estimate, quarterly | taxiq-owner, taxiq-payroll | taxiq-owner, taxiq-payroll |
| `taxiq-tip-ledger` | TaxIQ – Sổ tip (Tip Ledger) | tip ledger, sổ tip, so tip, tip thuế, khai tip, tip reporting | taxiq-owner | taxiq-owner |
| `taxiq-staff` | TaxIQ – Thuế của nhân viên | thuế nhân viên, staff tax, năm thuế nhân viên, thu nhập tự khai, self-reported income, quãng đường | taxiq-staff | taxiq-staff |
| `taxiq-cpa-share-export` | TaxIQ – CPA, link chia sẻ, chứng từ & xuất dữ liệu | CPA, kế toán, ke toan, accountant, cấp quyền CPA, link chia sẻ | taxiq-owner, taxiq-staff | taxiq-owner, taxiq-staff |

### tip (3)

| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |
|---|---|---|---|---|
| `tip-touch-direct-payment` | Tip, đánh giá & thanh toán QR trực tiếp | tip, típ, bo, tiền bo, tien bo, tip nhân viên | community-deals, community-pages, customer-tip-flow, direct-payment-public | community-deals, community-pages, customer-tip-flow, direct-payment-public |
| `merchant-staff-dashboard` | Dashboard chủ tiệm & nhân viên | dashboard, bảng điều khiển, tổng quan, overview, biểu đồ, chart | dashboard-overview, merchant-staff-management, reviews, staff-dashboard-home | dashboard-overview, merchant-staff-management, reviews, staff-dashboard-home |
| `payouts-transaction-categories` | Chi trả tip (payout) & danh mục thu chi | payout, chi trả, chi tra, trả tip, tra tip, trả tiền nhân viên | income-payout-categories, staff-earnings-payments, tips-payouts | income-payout-categories, staff-earnings-payments, tips-payouts |

## 4. FE · Webapp — `master` @ `a0e7fa8`

76 module, trong đó 73 dùng chung với App và 3 chỉ có trên Webapp.

### 4.1 Chỉ có trên Webapp

| Module | Tên | Route (trích) | Module BE được gọi (số endpoint) |
|---|---|---|---|
| `pos-spin-wheel` | Vòng quay may mắn (Lucky Rewards) | /dashboard/pos/lucky-rewards, /dashboard/pos/lucky-rewards/setup, /spin/:businessSlug | pos-spin-wheel (15) |
| `business-listings` | Danh bạ doanh nghiệp (Places) & nhận quyền sở hữu | /places, /place/:handle | business-listings (7) |
| `public-handle-links` | Link công khai /@handle | /@:handle | public-links-share-cards (1) |

### 4.2 Dùng chung với App

| Module | Tên | Route (trích) | Module BE được gọi (số endpoint) |
|---|---|---|---|
| `auth-login` | Đăng nhập / OTP / Passkey | /, /login, /forgot-password | auth-login (19), admin-portal (2), merchant-onboarding-profile (1), merchant-staff-management (1) |
| `merchant-register` | Đăng ký tài khoản merchant | /register | auth-login (6) |
| `merchant-onboarding` | Thiết lập cửa hàng (Onboarding) | /onboarding | merchant-onboarding-profile (12) |
| `staff-registration-invite` | Mời & đăng ký nhân viên | /invite, /invite/:token, /invite/public/:businessSlug | merchant-staff-management (4), user-profile-kyc-pin (1) |
| `dashboard-shell` | Khung dashboard merchant (menu, header) | /dashboard, /dashboard/* | auth-login (3) |
| `dashboard-overview` | Tổng quan dashboard & phân tích | /dashboard, /dashboard/overview, /dashboard/products | merchant-staff-dashboard (3), admin-portal (1), touchpoints-qr-cards (1) |
| `merchant-staff-management` | Quản lý nhân viên (merchant) | /dashboard/staff, /dashboard/staff/:staffId, /dashboard/settings/staff | merchant-staff-management (24), merchant-staff-dashboard (1) |
| `tips-payouts` | Tiền tip & chi trả nhân viên | /dashboard/tips | payouts-transaction-categories (11), merchant-staff-dashboard (1), tip-touch-direct-payment (1) |
| `payout-methods` | Phương thức nhận tiền (Zelle/Venmo/Bank) | /dashboard/settings/profile, /staff/pay | payment-methods (7) |
| `direct-payments-activity` | Thanh toán QR trực tiếp & hoạt động thanh toán | /dashboard/reports, /dashboard/payments, /dashboard/payments/:paymentId | tip-touch-direct-payment (8) |
| `income-payout-categories` | Danh mục thu nhập / chi trả | /dashboard/category-management, /staff/categories | payouts-transaction-categories (10) |
| `reviews` | Đánh giá khách hàng | /dashboard/reviews, /staff/reviews | tip-touch-direct-payment (2), community-pages (1), oneqr-config-landing (1), merchant-staff-dashboard (1) |
| `touchpoints-qr-nfc` | Trạm QR / NFC (Touchpoints) | /dashboard/touchpoints, /dashboard/touchpoints?section=tip, /dashboard/touchpoints?section=payment | touchpoints-qr-cards (11), merchant-onboarding-profile (2) |
| `oneqr-merchant-config` | Cấu hình One QR (merchant) | /dashboard/touchpoints?section=one-qr, /dashboard/touchpoints/oneqr/artwork, /dashboard/touchpoints/oneqr/industry | oneqr-config-landing (17), merchant-onboarding-profile (7), loyalty-rewards (2) |
| `oneqr-earnings-advertising` | Quảng cáo & thu nhập OneQR | /dashboard/touchpoints?section=advertising | oneqr-earnings (12) |
| `oneqr-public-page` | Trang OneQR công khai của tiệm | /o/:businessSlug, /o/:businessSlug/open, /o/:businessSlug/nearby | oneqr-config-landing (6), platform-shared (4), pos-promotions-discounts (2), paid-boost-ads-credit (1) |
| `customer-tip-flow` | Luồng khách tip & đánh giá (Touch) | /touch/:businessSlug, /touch/:businessSlug/:touchPointSlug | tip-touch-direct-payment (15), a2p-10dlc (2) |
| `direct-payment-public` | Thanh toán trực tiếp qua link /pay | /pay/:businessId, /pay/staff/:staffProfileId | oneqr-nearby-offers (6), tip-touch-direct-payment (6) |
| `public-booking` | Đặt lịch online (trang công khai) | /b/:salonSlug, /booking/:businessSlug, /booking/manage/:manageToken | pos-booking (9), voice-booking (2), pos-services-catalog (1) |
| `checkin-public` | Khách tự check-in bằng điện thoại | /checkin/:businessSlug, /checkin/status/:receiptToken | pos-check-in (7) |
| `checkin-kiosk-devices` | Kiosk / iPad tự check-in | /pos-device/pair, /self-checkin, /dashboard/touchpoints?section=checkin-devices | pos-check-in (19) |
| `checkin-setup-qr-print` | Cài đặt check-in & in poster QR | /dashboard/touchpoints?section=check-in, /dashboard/touchpoints?section=public-checkin, /dashboard/pos/public-checkin | pos-check-in (2) |
| `pos-front-desk-checkin` | POS Lễ tân: Check-in & tổng quan | /dashboard/pos, /dashboard/pos?tab=checkin, /dashboard/pos?tab=overview | pos-check-in (6), pos-roles-access (1) |
| `pos-turn-board` | POS Bảng lượt phục vụ (Turn board) | /dashboard/pos?tab=turnboard, /dashboard/pos?tab=staff | pos-turn-board (7), pos-staff-profiles-skills (2) |
| `pos-tickets-checkout` | POS Ticket, đơn hàng, báo giá & thanh toán | /dashboard/pos?tab=orderlist, /dashboard/pos?tab=checkoutcustomer, /dashboard/pos?tab=completed | pos-front-desk-tickets (60), pos-direct-checkout (46), pos-technician-workspace (36), pos-payments (36) |
| `pos-card-payments-refunds` | POS Thanh toán thẻ & hoàn tiền | /dashboard/pos/report/card-transactions, /dashboard/pos/report/card, /dashboard/pos/settings/payment-methods-and-fees | pos-payments (6) |
| `pos-booking` | POS Lịch hẹn (Booking) | /dashboard/pos?tab=booking, /dashboard/pos/settings | pos-booking (15) |
| `pos-time-clock-beeper` | POS Chấm công & Beeper gọi thợ | /dashboard/pos?tab=timeclock, /dashboard/pos/settings/beeper, /staff/clock-scan | pos-time-clock-beep (19) |
| `pos-customers` | POS Khách hàng | /dashboard/pos/customers, /dashboard/pos?tab=customer, /dashboard/pos/settings/customers | pos-customers-crm (6) |
| `pos-gift-card` | Thẻ quà tặng (Gift Card Center) | /dashboard/pos/gift-card-center, /dashboard/pos?tab=gift-card-center, /dashboard/product-management | — |
| `pos-salon-settings` | POS Cài đặt salon | /dashboard/pos/settings, /dashboard/pos/settings/:settingsTab, /dashboard/pos/settings/salon-information | merchant-onboarding-profile (4), pos-payments (2) |
| `pos-services-catalog` | POS Dịch vụ, danh mục & sản phẩm | /dashboard/pos/services, /dashboard/pos/categories, /dashboard/pos/products | pos-services-catalog (20), pos-customers-crm (1) |
| `pos-staff-profiles` | POS Hồ sơ thợ, vai trò & cấp độ | /dashboard/pos/staff, /dashboard/pos/roles, /dashboard/pos/settings/staff | pos-staff-profiles-skills (24), pos-roles-access (4), pos-front-desk-tickets (2), pos-direct-checkout (2) |
| `pos-promotions` | POS Khuyến mãi & Paid Boost | /dashboard/pos/promotions, /dashboard/pos/promotions/new, /dashboard/pos/promotions/:promotionId/edit | pos-promotions-discounts (9), paid-boost-ads-credit (3) |
| `pos-loyalty` | Điểm thưởng / Loyalty (merchant) | /dashboard/pos/loyalty | loyalty-rewards (17), pos-front-desk-tickets (4), pos-direct-checkout (4), pos-technician-workspace (4) |
| `pos-sms-marketing` | SMS: chiến dịch, cài đặt & đồng ý SMS | /dashboard/pos/sms-campaigns, /dashboard/pos/settings/sms, /sms-consent | sms-campaigns (16), pos-check-in (7), pos-staff-profiles-skills (5), pos-services-catalog (5) |
| `pos-reports` | POS Báo cáo (thợ, doanh thu, lương) | /dashboard/pos/report, /dashboard/pos/report/:reportTab, /dashboard/pos/report/technician | pos-reports (11), pos-front-desk-tickets (1), pos-direct-checkout (1), pos-technician-workspace (1) |
| `pos-receipt-printer` | POS Máy in & hoá đơn | /dashboard/pos/printer, /dashboard/pos/printer/print-return/:printAttemptId, /dashboard/pos/settings/receipt-printer | pos-payments (1) |
| `ai-hub-voice` | AI Hub: Lễ tân AI giọng nói (Nexora Voice) | /dashboard/ai-hub, /dashboard/ai-hub?tab=call-log, /dashboard/ai-hub?tab=receptionist-setup | voice-tenant-setup (12), pos-services-catalog (11), voice-calls (9), voice-knowledge (8) |
| `merchant-ai-assistant` | Trợ lý AI NEXI (merchant) | /dashboard/* | ai-assistant-merchant (13) |
| `customer-ai-assistant` | Trợ lý AI NEXI cho khách | /assistant/:businessSlug, /o/:businessSlug, /rewards | ai-assistant-customer (16) |
| `ai-ads-credit` | AI Ads & Ads credit | /dashboard/ai-ads, /dashboard/package-management?tab=ads-credit | paid-boost-ads-credit (10) |
| `subscriptions-billing` | Gói dịch vụ, thanh toán & hoá đơn | /dashboard/subscriptions, /dashboard/package-management, /dashboard/package-management/billing | subscriptions-billing (11) |
| `settings-profile-security` | Cài đặt: hồ sơ, KYB, PIN & bảo mật | /dashboard/settings, /dashboard/settings/:tab, /dashboard/settings/profile | user-profile-kyc-pin (16), vlinkpay-integration (3), merchant-staff-management (2) |
| `service-applications-a2p` | Đăng ký dịch vụ: A2P SMS & cổng thanh toán | /dashboard/settings/service-applications | a2p-10dlc (7), service-applications (4) |
| `notifications` | Thông báo (chuông) | /staff/notifications, /community?tab=notifications | notifications-push (6) |
| `support-legal` | Hỗ trợ, liên hệ & điều khoản | /dashboard/support, /contact-us, /privacy-policy | auth-login (1) |
| `certificates` | Chứng chỉ NEXORA TOUCH | /dashboard/certifications, /staff/certifications, /certificate/:certificateId | certifications (2) |
| `sponsor-program` | Chương trình Sponsor | /dashboard/sponsor, /staff/sponsor | sponsor-referral (9) |
| `homepage-public` | Trang chủ NEXORA (marketing) | / | — |
| `customer-loyalty-app` | App khách: Điểm thưởng & Community | /rewards, /rewards/:businessId, /rewards/community | customer-auth (23), loyalty-rewards (10), customer-app (4) |
| `customer-shop-app` | App khách: Cửa hàng của tôi / đăng ký khách | /s/:businessSlug, /r/:referralCode, /customer/register | customer-app (13), pos-spin-wheel (2), merchant-onboarding-profile (1) |
| `staff-dashboard-home` | Dashboard nhân viên: khung & trang chủ | /staff, /staff/qr, /staff/* | merchant-staff-management (7), merchant-staff-dashboard (2) |
| `staff-earnings-payments` | Nhân viên: thu nhập, tip & giao dịch | /staff/earnings, /staff/tips, /staff/payments | tip-touch-direct-payment (6), payouts-transaction-categories (6), merchant-staff-dashboard (5) |
| `staff-salons` | Nhân viên: Salon của tôi & báo cáo salon | /staff/salons, /staff/salons/report, /staff/salons/:businessId/front-desk | merchant-staff-management (12), merchant-staff-dashboard (2) |
| `staff-work-orders-calendar` | Nhân viên: Tickets của tôi & lịch | /staff/work-orders/:salonId?/:ticketId?, /staff/calendar | pos-technician-workspace (9) |
| `taxiq-owner` | Tax IQ (chủ tiệm): thuế & khấu trừ | /dashboard/taxiq, /dashboard/taxiq/deductions, /dashboard/taxiq/income | taxiq-payroll-forms (52), taxiq-owner-setup (46), taxiq-ledger-estimate (43), taxiq-cpa-share-export (21) |
| `taxiq-payroll` | Tax IQ: lương, payroll & pháp nhân | /dashboard/taxiq/employers, /dashboard/taxiq/pay-engine, /dashboard/taxiq/weekly-payroll | taxiq-ledger-estimate (25), taxiq-owner-setup (20), taxiq-payroll-forms (20), pos-weekly-payroll (5) |
| `taxiq-staff` | Tax IQ (nhân viên) | /staff/taxiq, /staff/taxiq/deductions, /staff/taxiq/receipts | taxiq-staff (38), taxiq-cpa-share-export (13), taxiq-owner-setup (1) |
| `community-shell` | Community: khung, menu khám phá & trang khách | /community, /dashboard/community, /staff/community | community-extra-shifts (2), community-feed (2), community-friends-profile (2), community-jobs-service-listings (1) |
| `community-feed` | Community: bảng tin, bài đăng, story & reels | /community, /community?tab=feed, /community/posts/:postId | community-feed (65), community-extra-shifts (14), community-friends-profile (14), platform-shared (2) |
| `community-groups` | Community: Nhóm | /community?tab=groups, /community/groups/:groupId | community-groups-marketplace (23), community-extra-shifts (4), community-feed (4), community-friends-profile (4) |
| `community-pages` | Community: Trang / Fanpage doanh nghiệp | /community?tab=pages, /community?tab=shop | community-pages (60), oneqr-nearby-offers (1), tip-touch-direct-payment (1) |
| `community-friends-profile` | Community: Bạn bè, hồ sơ cá nhân | /community/friends, /community/people/:handle, /community?tab=friends | community-friends-profile (20), community-extra-shifts (16), community-feed (16), public-links-share-cards (4) |
| `community-chat` | Community: Tin nhắn (Messenger) | /community?tab=connect, /dashboard/*, /staff/* | community-chat-calls-meet (42) |
| `community-calls` | Community: Gọi thoại/video | /community?tab=connect | community-chat-calls-meet (6) |
| `community-live` | Community: Livestream | /community?tab=live | community-live (34), community-deals-grand-opening (1) |
| `community-meet` | NEXORA Meet (họp video) | /meet/:slug, /community?tab=meet | community-chat-calls-meet (26), community-feed (1) |
| `community-jobs` | Community: Việc làm & tuyển dụng | /community?tab=jobs, /community?tab=jobs-my-posts, /community?tab=jobs-applied | community-jobs-service-listings (31), ai-assistant-merchant (1), community-extra-shifts (1) |
| `community-shifts` | Community: Ca làm thêm | /community?tab=shifts, /community?tab=jobs-availability | community-extra-shifts (45), community-feed (3), community-friends-profile (3) |
| `community-deals` | Community: Deal, coupon & khai trương | /community?tab=deals | community-deals-grand-opening (22), oneqr-nearby-offers (3), tip-touch-direct-payment (3) |
| `community-marketplace` | Community: Chợ mua bán, sang tiệm & địa ốc | /community?tab=market, /community?tab=jobs-salon-listings, /community?tab=real-estate | community-groups-marketplace (7), community-feed (3), community-salon-listings-realestate (2) |
| `community-blog-news` | Blog, tin tức & thư viện | /community?tab=blog, /dashboard/news-library, /news-library | community-blog-news (12) |

## 5. FE · App — `app-master` @ `d2158f1`

77 module, trong đó 73 dùng chung với Webapp (cùng id, đường dẫn kiểm trên nhánh `app-master`) và 4 chỉ có trên App.

### 5.1 Chỉ có trên App

| Module | Tên | Từ khoá (trích) | Module BE được gọi (số endpoint) |
|---|---|---|---|
| `app-native-shell` | App iOS/Android: khung native (Capacitor) | ứng dụng, ung dung, app điện thoại, app dien thoai, màn hình trắng, man hinh trang, bàn phím che, ban phim che | — |
| `app-push-notifications` | App: thông báo đẩy (push) | không nhận thông báo, khong nhan thong bao, thông báo đẩy, thong bao day, bấm thông báo không mở, bam thong bao khong mo, thông báo cuộc gọi, thong bao cuoc goi | notifications-push (2) |
| `app-updates-version` | App: cập nhật & phiên bản | cập nhật app, cap nhat app, app bắt cập nhật, app bat cap nhat, phiên bản app, phien ban app, bản mới, ban moi | admin-portal (1) |
| `app-camera-media` | App: camera, quét QR & tải file | không mở được camera, khong mo duoc camera, quyền camera, quyen camera, chụp ảnh, chup anh, chọn ảnh, chon anh | — |

### 5.2 Dùng chung với Webapp

| Module | Tên | Route (trích) | Module BE được gọi (số endpoint) |
|---|---|---|---|
| `auth-login` | Đăng nhập / OTP / Passkey | /, /login, /forgot-password | auth-login (19), admin-portal (2), merchant-onboarding-profile (1), merchant-staff-management (1) |
| `merchant-register` | Đăng ký tài khoản merchant | /register | auth-login (6) |
| `merchant-onboarding` | Thiết lập cửa hàng (Onboarding) | /onboarding | merchant-onboarding-profile (12) |
| `staff-registration-invite` | Mời & đăng ký nhân viên | /invite, /invite/:token, /invite/public/:businessSlug | merchant-staff-management (4), user-profile-kyc-pin (1) |
| `dashboard-shell` | Khung dashboard merchant (menu, header) | /dashboard, /dashboard/* | auth-login (3) |
| `dashboard-overview` | Tổng quan dashboard & phân tích | /dashboard, /dashboard/overview, /dashboard/products | merchant-staff-dashboard (3), admin-portal (1), touchpoints-qr-cards (1) |
| `merchant-staff-management` | Quản lý nhân viên (merchant) | /dashboard/staff, /dashboard/staff/:staffId, /dashboard/settings/staff | merchant-staff-management (24), merchant-staff-dashboard (1) |
| `tips-payouts` | Tiền tip & chi trả nhân viên | /dashboard/tips | payouts-transaction-categories (11), merchant-staff-dashboard (1), tip-touch-direct-payment (1) |
| `payout-methods` | Phương thức nhận tiền (Zelle/Venmo/Bank) | /dashboard/settings/profile, /staff/pay | payment-methods (7) |
| `direct-payments-activity` | Thanh toán QR trực tiếp & hoạt động thanh toán | /dashboard/reports, /dashboard/payments, /dashboard/payments/:paymentId | tip-touch-direct-payment (8) |
| `income-payout-categories` | Danh mục thu nhập / chi trả | /dashboard/category-management, /staff/categories | payouts-transaction-categories (10) |
| `reviews` | Đánh giá khách hàng | /dashboard/reviews, /staff/reviews | tip-touch-direct-payment (2), community-pages (1), oneqr-config-landing (1), merchant-staff-dashboard (1) |
| `touchpoints-qr-nfc` | Trạm QR / NFC (Touchpoints) | /dashboard/touchpoints, /dashboard/touchpoints?section=tip, /dashboard/touchpoints?section=payment | touchpoints-qr-cards (11), merchant-onboarding-profile (2) |
| `oneqr-merchant-config` | Cấu hình One QR (merchant) | /dashboard/touchpoints?section=one-qr, /dashboard/touchpoints/oneqr/artwork, /dashboard/touchpoints/oneqr/industry | oneqr-config-landing (17), merchant-onboarding-profile (7), loyalty-rewards (2) |
| `oneqr-earnings-advertising` | Quảng cáo & thu nhập OneQR | /dashboard/touchpoints?section=advertising | oneqr-earnings (12) |
| `oneqr-public-page` | Trang OneQR công khai của tiệm | /o/:businessSlug, /o/:businessSlug/open, /o/:businessSlug/nearby | oneqr-config-landing (6), platform-shared (4), pos-promotions-discounts (2), paid-boost-ads-credit (1) |
| `customer-tip-flow` | Luồng khách tip & đánh giá (Touch) | /touch/:businessSlug, /touch/:businessSlug/:touchPointSlug | tip-touch-direct-payment (15), a2p-10dlc (2) |
| `direct-payment-public` | Thanh toán trực tiếp qua link /pay | /pay/:businessId, /pay/staff/:staffProfileId | oneqr-nearby-offers (6), tip-touch-direct-payment (6) |
| `public-booking` | Đặt lịch online (trang công khai) | /b/:salonSlug, /booking/:businessSlug, /booking/manage/:manageToken | pos-booking (9), voice-booking (2), pos-services-catalog (1) |
| `checkin-public` | Khách tự check-in bằng điện thoại | /checkin/:businessSlug, /checkin/status/:receiptToken | pos-check-in (7) |
| `checkin-kiosk-devices` | Kiosk / iPad tự check-in | /pos-device/pair, /self-checkin, /dashboard/touchpoints?section=checkin-devices | pos-check-in (19) |
| `checkin-setup-qr-print` | Cài đặt check-in & in poster QR | /dashboard/touchpoints?section=check-in, /dashboard/touchpoints?section=public-checkin, /dashboard/pos/public-checkin | pos-check-in (2) |
| `pos-front-desk-checkin` | POS Lễ tân: Check-in & tổng quan | /dashboard/pos, /dashboard/pos?tab=checkin, /dashboard/pos?tab=overview | pos-check-in (6), pos-roles-access (1) |
| `pos-turn-board` | POS Bảng lượt phục vụ (Turn board) | /dashboard/pos?tab=turnboard, /dashboard/pos?tab=staff | pos-turn-board (7), pos-staff-profiles-skills (2) |
| `pos-tickets-checkout` | POS Ticket, đơn hàng, báo giá & thanh toán | /dashboard/pos?tab=orderlist, /dashboard/pos?tab=checkoutcustomer, /dashboard/pos?tab=completed | pos-front-desk-tickets (60), pos-direct-checkout (44), pos-technician-workspace (36), pos-payments (36) |
| `pos-card-payments-refunds` | POS Thanh toán thẻ & hoàn tiền | /dashboard/pos/report/card-transactions, /dashboard/pos/report/card, /dashboard/pos/settings/payment-methods-and-fees | pos-payments (6) |
| `pos-booking` | POS Lịch hẹn (Booking) | /dashboard/pos?tab=booking, /dashboard/pos/settings | pos-booking (15) |
| `pos-time-clock-beeper` | POS Chấm công & Beeper gọi thợ | /dashboard/pos?tab=timeclock, /dashboard/pos/settings/beeper, /staff/clock-scan | pos-time-clock-beep (19) |
| `pos-customers` | POS Khách hàng | /dashboard/pos/customers, /dashboard/pos?tab=customer, /dashboard/pos/settings/customers | pos-customers-crm (6) |
| `pos-gift-card` | Thẻ quà tặng (Gift Card Center) | /dashboard/pos/gift-card-center, /dashboard/pos?tab=gift-card-center, /dashboard/product-management | — |
| `pos-salon-settings` | POS Cài đặt salon | /dashboard/pos/settings, /dashboard/pos/settings/:settingsTab, /dashboard/pos/settings/salon-information | merchant-onboarding-profile (4), pos-payments (2) |
| `pos-services-catalog` | POS Dịch vụ, danh mục & sản phẩm | /dashboard/pos/services, /dashboard/pos/categories, /dashboard/pos/products | pos-services-catalog (20), pos-customers-crm (1) |
| `pos-staff-profiles` | POS Hồ sơ thợ, vai trò & cấp độ | /dashboard/pos/staff, /dashboard/pos/roles, /dashboard/pos/settings/staff | pos-staff-profiles-skills (24), pos-roles-access (4), pos-front-desk-tickets (2), pos-direct-checkout (2) |
| `pos-promotions` | POS Khuyến mãi & Paid Boost | /dashboard/pos/promotions, /dashboard/pos/promotions/new, /dashboard/pos/promotions/:promotionId/edit | pos-promotions-discounts (9), paid-boost-ads-credit (3) |
| `pos-loyalty` | Điểm thưởng / Loyalty (merchant) | /dashboard/pos/loyalty | loyalty-rewards (17), pos-front-desk-tickets (4), pos-direct-checkout (4), pos-technician-workspace (4) |
| `pos-sms-marketing` | SMS: chiến dịch, cài đặt & đồng ý SMS | /dashboard/pos/sms-campaigns, /dashboard/pos/settings/sms, /sms-consent | sms-campaigns (16), pos-check-in (7), pos-staff-profiles-skills (5), pos-services-catalog (5) |
| `pos-reports` | POS Báo cáo (thợ, doanh thu, lương) | /dashboard/pos/report, /dashboard/pos/report/:reportTab, /dashboard/pos/report/technician | pos-reports (11), pos-front-desk-tickets (1), pos-direct-checkout (1), pos-technician-workspace (1) |
| `pos-receipt-printer` | POS Máy in & hoá đơn | /dashboard/pos/printer, /dashboard/pos/printer/print-return/:printAttemptId, /dashboard/pos/settings/receipt-printer | pos-payments (1) |
| `ai-hub-voice` | AI Hub: Lễ tân AI giọng nói (Nexora Voice) | /dashboard/ai-hub, /dashboard/ai-hub?tab=call-log, /dashboard/ai-hub?tab=receptionist-setup | voice-tenant-setup (12), pos-services-catalog (11), voice-calls (9), voice-knowledge (8) |
| `merchant-ai-assistant` | Trợ lý AI NEXI (merchant) | /dashboard/* | ai-assistant-merchant (13) |
| `customer-ai-assistant` | Trợ lý AI NEXI cho khách | /assistant/:businessSlug, /o/:businessSlug, /rewards | ai-assistant-customer (16) |
| `ai-ads-credit` | AI Ads & Ads credit | /dashboard/ai-ads, /dashboard/package-management?tab=ads-credit | paid-boost-ads-credit (10) |
| `subscriptions-billing` | Gói dịch vụ, thanh toán & hoá đơn | /dashboard/subscriptions, /dashboard/package-management, /dashboard/package-management/billing | subscriptions-billing (11) |
| `settings-profile-security` | Cài đặt: hồ sơ, KYB, PIN & bảo mật | /dashboard/settings, /dashboard/settings/:tab, /dashboard/settings/profile | user-profile-kyc-pin (17), vlinkpay-integration (3), merchant-staff-management (2) |
| `service-applications-a2p` | Đăng ký dịch vụ: A2P SMS & cổng thanh toán | /dashboard/settings/service-applications | a2p-10dlc (7), service-applications (4) |
| `notifications` | Thông báo (chuông) | /staff/notifications, /community?tab=notifications | notifications-push (6) |
| `support-legal` | Hỗ trợ, liên hệ & điều khoản | /dashboard/support, /contact-us, /privacy-policy | auth-login (1) |
| `certificates` | Chứng chỉ NEXORA TOUCH | /dashboard/certifications, /staff/certifications, /certificate/:certificateId | certifications (2) |
| `sponsor-program` | Chương trình Sponsor | /dashboard/sponsor, /staff/sponsor | sponsor-referral (9) |
| `homepage-public` | Trang chủ NEXORA (marketing) | / | — |
| `customer-loyalty-app` | App khách: Điểm thưởng & Community | /rewards, /rewards/:businessId, /rewards/community | customer-auth (23), loyalty-rewards (10), customer-app (4) |
| `customer-shop-app` | App khách: Cửa hàng của tôi / đăng ký khách | /s/:businessSlug, /r/:referralCode, /customer/register | customer-app (13), merchant-onboarding-profile (1) |
| `staff-dashboard-home` | Dashboard nhân viên: khung & trang chủ | /staff, /staff/qr, /staff/* | merchant-staff-management (7), merchant-staff-dashboard (2) |
| `staff-earnings-payments` | Nhân viên: thu nhập, tip & giao dịch | /staff/earnings, /staff/tips, /staff/payments | tip-touch-direct-payment (6), payouts-transaction-categories (6), merchant-staff-dashboard (5) |
| `staff-salons` | Nhân viên: Salon của tôi & báo cáo salon | /staff/salons, /staff/salons/report, /staff/salons/:businessId/front-desk | merchant-staff-management (12), merchant-staff-dashboard (2) |
| `staff-work-orders-calendar` | Nhân viên: Tickets của tôi & lịch | /staff/work-orders/:salonId?/:ticketId?, /staff/calendar | pos-technician-workspace (9) |
| `taxiq-owner` | Tax IQ (chủ tiệm): thuế & khấu trừ | /dashboard/taxiq, /dashboard/taxiq/deductions, /dashboard/taxiq/income | taxiq-payroll-forms (52), taxiq-owner-setup (46), taxiq-ledger-estimate (43), taxiq-cpa-share-export (21) |
| `taxiq-payroll` | Tax IQ: lương, payroll & pháp nhân | /dashboard/taxiq/employers, /dashboard/taxiq/pay-engine, /dashboard/taxiq/weekly-payroll | taxiq-ledger-estimate (25), taxiq-owner-setup (20), taxiq-payroll-forms (20), pos-weekly-payroll (5) |
| `taxiq-staff` | Tax IQ (nhân viên) | /staff/taxiq, /staff/taxiq/deductions, /staff/taxiq/receipts | taxiq-staff (38), taxiq-cpa-share-export (13), taxiq-owner-setup (1) |
| `community-shell` | Community: khung, menu khám phá & trang khách | /community, /dashboard/community, /staff/community | community-extra-shifts (2), community-feed (2), community-friends-profile (2), community-jobs-service-listings (1) |
| `community-feed` | Community: bảng tin, bài đăng, story & reels | /community, /community?tab=feed, /community/posts/:postId | community-feed (65), community-extra-shifts (14), community-friends-profile (14), platform-shared (2) |
| `community-groups` | Community: Nhóm | /community?tab=groups, /community/groups/:groupId | community-groups-marketplace (23), community-extra-shifts (4), community-feed (4), community-friends-profile (4) |
| `community-pages` | Community: Trang / Fanpage doanh nghiệp | /community?tab=pages, /community?tab=shop | community-pages (60), oneqr-nearby-offers (1), tip-touch-direct-payment (1) |
| `community-friends-profile` | Community: Bạn bè, hồ sơ cá nhân | /community/friends, /community/people/:handle, /community?tab=friends | community-friends-profile (19), community-extra-shifts (16), community-feed (16), public-links-share-cards (3) |
| `community-chat` | Community: Tin nhắn (Messenger) | /community?tab=connect, /dashboard/*, /staff/* | community-chat-calls-meet (42) |
| `community-calls` | Community: Gọi thoại/video | /community?tab=connect | community-chat-calls-meet (7) |
| `community-live` | Community: Livestream | /community?tab=live | community-live (34), community-deals-grand-opening (1) |
| `community-meet` | NEXORA Meet (họp video) | /meet/:slug, /community?tab=meet | community-chat-calls-meet (26), community-feed (1) |
| `community-jobs` | Community: Việc làm & tuyển dụng | /community?tab=jobs, /community?tab=jobs-my-posts, /community?tab=jobs-applied | community-jobs-service-listings (31), ai-assistant-merchant (1), community-extra-shifts (1) |
| `community-shifts` | Community: Ca làm thêm | /community?tab=shifts, /community?tab=jobs-availability | community-extra-shifts (45), community-feed (3), community-friends-profile (3) |
| `community-deals` | Community: Deal, coupon & khai trương | /community?tab=deals | community-deals-grand-opening (22), oneqr-nearby-offers (3), tip-touch-direct-payment (3) |
| `community-marketplace` | Community: Chợ mua bán, sang tiệm & địa ốc | /community?tab=market, /community?tab=jobs-salon-listings, /community?tab=real-estate | community-groups-marketplace (7), community-feed (3), community-salon-listings-realestate (2) |
| `community-blog-news` | Blog, tin tức & thư viện | /community?tab=blog, /dashboard/news-library, /news-library | community-blog-news (12) |

## 6. Khác biệt Webapp và App

- Hai nhánh tách từ cùng gốc, hiện lệch nhau hàng trăm commit theo mỗi chiều. App được đồng bộ từ `master` theo đợt (các nhánh `app/sync-*`, `ios/master-sync*`).
- **Chỉ Webapp:** `business-listings`, `pos-spin-wheel`, `public-handle-links`. Đây là tính năng mới trên `master`, chưa đồng bộ sang App.
- **Chỉ App:** `app-camera-media`, `app-native-shell`, `app-push-notifications`, `app-updates-version`. Đây là lớp native: shell Capacitor, thông báo đẩy OneSignal, cập nhật OTA (Capgo) và chặn bản iOS cũ, camera/ảnh/QR.
- **Cùng module nhưng khác code**, ví dụ: `pos-tickets-checkout` trên Webapp có thêm thẻ phương thức/tổng thanh toán; `public-booking` trên App có trang `PublicBookingPage.tsx`; `community-chat` trên App có thêm quản lý vòng đời kết nối hub.
- Vì vậy assistant phải đọc code trên đúng nhánh của nền tảng, và ghi nhánh đã đọc trong Evidence.

## 7. Điểm cần lưu ý từ khảo sát

- **Không có logic đặt cọc cho booking.** BE không có "cọc/deposit" cho POS booking hay voice booking. "Deposit" chỉ có ở Community (ca làm thêm, chính sách nhóm) và TaxIQ. Từ khoá "cọc" vẫn gắn vào `pos-booking` để bot trả lời đúng là chưa có tính năng này.
- **Tính năng mới trên `master` BE (526448c):** vòng quay may mắn (`pos-spin-wheel`, mặc định tắt bằng toggle hệ thống), danh bạ doanh nghiệp (`business-listings`: import bằng API key, tìm kiếm public, chủ tiệm nhận trang), link gọn `@handle` và thẻ chia sẻ (`public-links-share-cards`), bán sản phẩm/thu khác tại POS (trong `pos-direct-checkout`).
- **Thư mục dùng chung nhiều module.** `Pos/Orders` là lõi POS, nhiều module POS cùng trỏ vào. `Merchant/Commands|Queries`, `Staff/Commands|Queries`, `TaxIq/Owner/Commands` được tách theo tên command/query.
- **11 controller dùng chung** cho nhiều module, ví dụ `MerchantNexoraVoiceController` (6 module AI Hub), `PosCheckoutController` (4 module), `CustomerAppController` (app khách và spin wheel).
- **Từ dễ nhầm giữa module:** "coupon/ưu đãi" (POS khuyến mãi và Community deals), "tip" (Touch, POS ticket, TaxIQ), "booking" (POS, voice, trợ lý khách). Trường `related` nối các module này.
- **Khoảng 20 controller không có `[Route]`**, dùng mặc định `api/v1/[controller]`, ví dụ `/api/v1/authentication`, `/api/v1/userprofile`.
- **`frontend/` trong repo BE là app riêng** (VLINKPAY Admin portal và website public cũ), không phải Webapp hay App.
- **FE gọi nhiều backend:** ngoài Nexora BE còn VLINKPAY (`/gifthubs/...` cho gift card) và SignalR `/hubs/community-chat`. Module `pos-gift-card`, `homepage-public`, `app-native-shell`, `app-camera-media` không có liên kết BE Nexora.
- **Đường đăng ký push device** trên App có thể bị đổi bằng biến build `VITE_PUSH_DEVICE_REGISTER_PATH`; danh mục ghi giá trị mặc định `/api/v1/UserProfile/push-device`.
- **BE có sẵn `docs/modules/system-function-map.md`** (12 nhóm chức năng, tiếng Việt), nên dùng kèm danh mục này.
- **Endpoint FE chưa khớp route BE:** `/api/v1/blog-categories`, `/api/v1/merchant/transactions`, `/gifthubs/self-issue-gift-card/check-gift-card`, `/hubs/community-chat`.

## 8. Cập nhật danh mục

Danh mục gắn với commit của từng nhánh gốc ghi ở §1. Khi Nexora thêm tính năng hoặc đổi cấu trúc thư mục, chạy lại script trong `scripts/nexora-modules/` cho cả ba nhánh và review diff. Một module FE chỉ có trên một nền tảng được đánh dấu bằng `platforms`; khi App đồng bộ tính năng từ Webapp thì đổi lại trường này. Ở GĐ1 việc này làm tay; bot ghi cảnh báo trong Evidence nếu đường dẫn của module không còn tồn tại ở commit đang đọc.

## 9. Changelog

| Thời gian | Phiên bản | Thay đổi |
|---|---|---|
| 02/12/2026 12:30 | v1.0.0 | Khảo sát đầu: 67 module BE (`6f439a4`), 73 module FE (`081cd61`), nối qua API. |
| 02/12/2026 14:10 | v1.0.0 | FE tách theo nhánh gốc: Webapp `master` (76 module) và App `app-master` (77 module, có 4 module native). Khảo sát lại theo commit mới nhất: BE `526448c` (70 module, thêm spin wheel, business listings, public links), FE Webapp `a0e7fa8`, FE App `d2158f1`. |
