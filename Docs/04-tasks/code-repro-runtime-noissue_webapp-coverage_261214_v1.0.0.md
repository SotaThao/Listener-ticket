# GĐ2 · Tiêu chí vận hành và danh mục tra cứu Webapp

**v1.0.4 · 17/12/2026 10:02 ICT · AlexChu · Đề xuất · NO-GO**

**Mọi loại ticket GĐ1 dùng chung một luồng.** Với `READY` và `APPEND` hợp lệ, Assistant chỉ xác định nhu cầu và gọi `process_case(case_ref)`. Harness kiểm theo loại gốc gồm Bug, Task và Feedback. Đề xuất `/feature` giữ ngữ cảnh tính năng trong Feedback. Chỉ Bug có kết luận tái hiện. Danh mục 95 mã dùng để tra cứu. Đo tiến độ theo hồ sơ, không yêu cầu thử từng tổ hợp module và vai.

| Mục | Chứng cứ cần có | Trạng thái đề xuất |
|---|---|---|
| TC-21 | Màn hình chưa biết trước, không có mẫu, sinh ca hợp lệ mà không sửa mã | Chưa nghiệm thu |
| TC-22 | Đổi tên hoặc đổi thao tác, nguồn cũ, vai mơ hồ và mất quyền | Chưa nghiệm thu |
| TC-23 | Quan sát thấy, chưa thấy, thiếu căn cứ. Biên nhận ảnh cùng lượt | Chưa nghiệm thu |
| TC-24 | Nhiều job chung DB, dừng đột ngột, chặn dùng chéo | Chưa nghiệm thu |
| TC-25 | Kiểm đích, một lần gửi, mất phản hồi, đối soát theo thao tác | Chưa nghiệm thu |
| TC-26 | Diễn tập trước GO và đối chiếu gói sau GO | Chưa nghiệm thu |
| TC-27 | Ba loại hợp lệ và ngữ cảnh Feature cùng qua một lệnh, đúng mẫu và quyền | Chưa nghiệm thu |
| TC-28 | Nhiều mục tiêu và nhiều chủ đề | Chưa nghiệm thu |
| TC-29 | Bổ sung và chống phát lại | Chưa nghiệm thu |
| TC-30 | Phân biệt khảo sát và thực thi | Chưa nghiệm thu |

## Dữ liệu gợi ý định vị

Nguồn là danh mục GĐ1 và bản nháp đối chiếu 95 mã lưu trên gw-01 hôm 14/12. Tách riêng community-spin. Kiểm lại đường dẫn và quyền theo source tại thời điểm nhận tin. Biên bản 76 mã và năm lô còn trong bản kế hoạch 1.0.13.

| Mã gợi ý | Tên nghiệp vụ |
|---|---|
| `auth-login` | Đăng nhập / OTP / Passkey |
| `merchant-register` | Đăng ký tài khoản merchant |
| `merchant-onboarding` | Thiết lập cửa hàng (Onboarding) |
| `staff-registration-invite` | Mời & đăng ký nhân viên |
| `dashboard-shell` | Khung dashboard merchant (menu, header) |
| `dashboard-overview` | Tổng quan dashboard & phân tích |
| `merchant-staff-management` | Quản lý nhân viên (merchant) |
| `tips-payouts` | Tiền tip & chi trả nhân viên |
| `payout-methods` | Phương thức nhận tiền (Zelle/Venmo/Bank) |
| `direct-payments-activity` | Thanh toán QR trực tiếp & hoạt động thanh toán |
| `income-payout-categories` | Danh mục thu nhập / chi trả |
| `reviews` | Đánh giá khách hàng |
| `touchpoints-qr-nfc` | Trạm QR / NFC (Touchpoints) |
| `oneqr-merchant-config` | Cấu hình One QR (merchant) |
| `oneqr-earnings-advertising` | Quảng cáo & thu nhập OneQR |
| `oneqr-public-page` | Trang OneQR công khai của tiệm |
| `customer-tip-flow` | Luồng khách tip & đánh giá (Touch) |
| `direct-payment-public` | Thanh toán trực tiếp qua link /pay |
| `public-booking` | Đặt lịch online (trang công khai) |
| `checkin-public` | Khách tự check-in bằng điện thoại |
| `checkin-kiosk-devices` | Kiosk / iPad tự check-in |
| `checkin-setup-qr-print` | Cài đặt check-in & in poster QR |
| `pos-front-desk-checkin` | POS Lễ tân: Check-in & tổng quan |
| `pos-turn-board` | POS Bảng lượt phục vụ (Turn board) |
| `pos-tickets-checkout` | POS Ticket, đơn hàng, báo giá & thanh toán |
| `pos-card-payments-refunds` | POS Thanh toán thẻ & hoàn tiền |
| `pos-booking` | POS Lịch hẹn (Booking) |
| `pos-time-clock-beeper` | POS Chấm công & Beeper gọi thợ |
| `pos-customers` | POS Khách hàng |
| `pos-gift-card` | Thẻ quà tặng (Gift Card Center) |
| `pos-salon-settings` | POS Cài đặt salon |
| `pos-services-catalog` | POS Dịch vụ, danh mục & sản phẩm |
| `pos-staff-profiles` | POS Hồ sơ thợ, vai trò & cấp độ |
| `pos-promotions` | POS Khuyến mãi & Paid Boost |
| `pos-loyalty` | Điểm thưởng / Loyalty (merchant) |
| `pos-sms-marketing` | SMS: chiến dịch, cài đặt & đồng ý SMS |
| `pos-reports` | POS Báo cáo (thợ, doanh thu, lương) |
| `pos-receipt-printer` | POS Máy in & hoá đơn |
| `ai-hub-voice` | AI Hub: Lễ tân AI giọng nói (Nexora Voice) |
| `merchant-ai-assistant` | Trợ lý AI NEXI (merchant) |
| `customer-ai-assistant` | Trợ lý AI NEXI cho khách |
| `ai-ads-credit` | AI Ads & Ads credit |
| `subscriptions-billing` | Gói dịch vụ, thanh toán & hoá đơn |
| `settings-profile-security` | Cài đặt: hồ sơ, KYB, PIN & bảo mật |
| `service-applications-a2p` | Đăng ký dịch vụ: A2P SMS & cổng thanh toán |
| `notifications` | Thông báo (chuông) |
| `support-legal` | Hỗ trợ, liên hệ & điều khoản |
| `certificates` | Chứng chỉ NEXORA TOUCH |
| `sponsor-program` | Chương trình Sponsor |
| `homepage-public` | Trang chủ NEXORA (marketing) |
| `customer-loyalty-app` | App khách: Điểm thưởng & Community |
| `customer-shop-app` | App khách: Cửa hàng của tôi / đăng ký khách |
| `staff-dashboard-home` | Dashboard nhân viên: khung & trang chủ |
| `staff-earnings-payments` | Nhân viên: thu nhập, tip & giao dịch |
| `staff-salons` | Nhân viên: Salon của tôi & báo cáo salon |
| `staff-work-orders-calendar` | Nhân viên: Tickets của tôi & lịch |
| `taxiq-owner` | Tax IQ (chủ tiệm): thuế & khấu trừ |
| `taxiq-payroll` | Tax IQ: lương, payroll & pháp nhân |
| `taxiq-staff` | Tax IQ (nhân viên) |
| `community-shell` | Community: khung, menu khám phá & trang khách |
| `community-feed` | Community: bảng tin, bài đăng, story & reels |
| `community-groups` | Community: Nhóm |
| `community-pages` | Community: Trang / Fanpage doanh nghiệp |
| `community-friends-profile` | Community: Bạn bè, hồ sơ cá nhân |
| `community-chat` | Community: Tin nhắn (Messenger) |
| `community-calls` | Community: Gọi thoại/video |
| `community-live` | Community: Livestream |
| `community-meet` | NEXORA Meet (họp video) |
| `community-jobs` | Community: Việc làm & tuyển dụng |
| `community-shifts` | Community: Ca làm thêm |
| `community-deals` | Community: Deal, coupon & khai trương |
| `community-marketplace` | Community: Chợ mua bán, sang tiệm & địa ốc |
| `community-blog-news` | Blog, tin tức & thư viện |
| `pos-spin-wheel` | Vòng quay may mắn (Lucky Rewards) |
| `business-listings` | Danh bạ doanh nghiệp (Places) & nhận quyền sở hữu |
| `public-handle-links` | Link công khai /@handle |
| `restaurant-management` | Quản lý nhà hàng |
| `restaurant-owner-stations` | Điều hành nhà hàng |
| `restaurant-staff-stations` | Trạm làm việc của nhân viên nhà hàng |
| `restaurant-guest` | Khách dùng bữa |
| `member-apps` | Ứng dụng của thành viên |
| `member-messages` | Tin nhắn của thành viên |
| `customer-apps` | Ứng dụng của khách hàng |
| `customer-messages` | Tin nhắn của khách hàng |
| `pos-branches` | Chi nhánh |
| `pos-kitchen` | Bếp POS |
| `pos-cameras` | Camera tại quầy |
| `staff-cameras` | Camera của nhân viên |
| `pos-support` | Hỗ trợ tại quầy |
| `pos-website` | Cấu hình website cửa hàng |
| `public-website` | Website cửa hàng công khai |
| `public-deal-site` | Ưu đãi công khai |
| `merchant-affiliate` | Tiếp thị liên kết (merchant) |
| `staff-affiliate` | Tiếp thị liên kết (staff) |
| `community-spin` | Vòng quay cộng đồng |
## Related Documents

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [Plan](../02-engineering/code-repro-runtime/plan.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](code-repro-runtime-noissue_tasks_261213_v1.0.0.md)

## Changelog

| Phiên bản | Ngày | Giờ VN | Người soạn | Nội dung |
|---|---|---|---|---|
| v1.0.4 | 17/12/2026 | 10:02 | Codex · AlexChu | Đối chiếu độ phủ theo loại gốc và phương pháp kiểm. |
| v1.0.3 | 15/12/2026 | 12:25 | Codex · AlexChu | Ưu tiên Bug từ tin đến ticket. Giữ 95 mã cho tra cứu. |
| v1.0.2 | 15/12/2026 | 00:12 | Codex · AlexChu | Bổ sung tiêu chí tiếp nhận mọi loại GĐ1 và xử lý nhiều mục tiêu. |
| v1.0.1 | 14/12/2026 | 23:58 | Codex · AlexChu | Đổi thành tiêu chí theo luồng và danh mục tham khảo. |
| v1.0.0 | 14/12/2026 | 10:27 | Codex · AlexChu | Lập danh sách gốc, chia năm lô, bổ sung ca đọc dự kiến và cách ký nhận. |
