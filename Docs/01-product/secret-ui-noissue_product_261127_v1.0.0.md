# Sửa key và API key trên Admin UI

**noissue · v1.0.0 · 27/11/2026 · Owner AlexChu · Trạng thái: Owner đã chốt §8 ngày 27/11/2026, chờ triển khai**

Giai đoạn 2 của [Engineering Doc gom key](../02-engineering/secret-setup-noissue_engineering_261126_v1.0.0.md) (§4). Giai đoạn 1 đã chạy trên gw-01 từ 27/11/2026, release `bafedbf`. Tài liệu này mô tả phần người dùng nhìn thấy và thao tác. Phần kỹ thuật (helper chạy quyền root, unix socket, API) giữ nguyên như §4 của Engineering Doc và sẽ được chi tiết hoá khi bắt đầu code.

## 1. Persona

| Vai | Ai | Cần gì |
|---|---|---|
| **Chính: người vận hành** | Owner, hoặc bất kỳ ai có mật khẩu Admin UI (quyết định §8 câu 1) | Thay key bị lộ hoặc sắp hết hạn trong vài phút, không cần SSH và sudo, và biết chắc bot đã chạy lại với key mới |
| **Phụ: PM** | Người theo dõi vận hành | Xem key nào sắp hết hạn, ai đổi lần cuối, lần đổi gần nhất có thành công không |

## 2. Tình huống

| | Mô tả |
|---|---|
| **Hiện tại** | Trang "Key & cấu hình" chỉ hiện trạng thái và một lệnh để copy. Muốn thay key phải SSH vào gw-01, chạy `sudo tg-triage secrets set <tên> --restart` và đọc output trên terminal. Lần cut-over ngày 27/11 cần 4 lượt chạy sudo và nhiều lượt nhắn qua lại mới xong. |
| **Mong muốn** | Trên trang "Key & cấu hình", bấm "Thay key", dán key mới, nhập lại mật khẩu admin rồi bấm Lưu. Trang hiện từng bước (lưu → khởi động lại → kiểm sức khoẻ) và kết quả cuối: thành công, hoặc đã tự quay về key cũ. |
| **Tác động** | Rút thời gian thay key từ khoảng 15–30 phút có SSH xuống còn khoảng 2 phút. Người không có quyền sudo cũng thay được key. Mỗi lần thay key đều có nhật ký và tin báo vào Telegram ops. |

## 3. Phân tích

- Rủi ro lớn nhất là **Admin UI là một service web**. Vì vậy service này không được giữ quyền ghi key: việc ghi do một helper riêng chạy quyền root làm, chỉ nhận đúng danh sách key cho phép (Engineering Doc §4.1).
- Thay key luôn kéo theo **restart bot**. Thời gian restart có thể tới khoảng 3,5 phút: dừng bot tối đa 180 giây (bot được phép dừng tới 150 giây khi đang gọi model), cộng 30 giây kiểm sức khoẻ. Giao diện phải hiện tiến độ, không được để người dùng tưởng trang bị treo rồi bấm lại.
- **Mật khẩu admin** và **phiên đăng nhập Telegram** không có form (quyết định §8 câu 1). Phiên Telegram cần nhập OTP và 2FA ngay trên terminal.
- Nếu bot đang dừng có chủ đích (halt H1–H7, hoặc chưa có phiếu GO), lưu key kèm restart sẽ bật bot lại. Giao diện phải phát hiện bot đang dừng và mặc định **không** restart.

## 4. Giải pháp

### 4.1 Mục tiêu và phạm vi

| Trong phạm vi | Ngoài phạm vi |
|---|---|
| Thay giá trị cho 6 key: `gh-token`, `tg-api-id`, `tg-api-hash`, `tg-proxy-secret`, `model-key.json`, `router-key`, cộng `assistant-github-token` | `admin-password`, phiên Telegram: chỉ CLI |
| Đặt hoặc đổi ngày hết hạn | Tạo token mới trên GitHub hoặc nhà cung cấp model |
| Kiểm key trước khi lưu (`verify`, tuỳ chọn) | Xem giá trị key đang dùng: **không bao giờ** hiện |
| Quay về key trước (rollback) | Đổi config không phải key (repo, model, ngưỡng…) |
| Hiện 10 lần thay key gần nhất (từ nhật ký, không có giá trị) | Phân quyền nhiều mức người dùng |

### 4.2 Chỉ số thành công

- Thay một key trên UI và thấy kết quả trong **≤ 4 phút**, không cần SSH.
- **0** giá trị key xuất hiện trong log, nhật ký, response HTTP hay DOM sau khi gửi.
- Mọi lần thay key đều có đúng 1 dòng nhật ký. Tin Telegram ops gửi theo kiểu cố gắng gửi: không bao giờ gửi trùng, có thể thiếu trong ca hiếm bot crash đúng lúc gửi; nhật ký là nguồn đối soát (Engineering Doc GĐ2 §6, §9).

## 5. Luồng người dùng

```mermaid
flowchart TD
    A["Mở trang Key và cấu hình"] --> B["Bấm Thay key ở một dòng"]
    B --> C["Panel thay key mở ra"]
    C --> D["Dán key mới, chọn ngày hết hạn nếu có"]
    D --> E{"Bot đang chạy?"}
    E -->|Có| F["Ô Khởi động lại bot được tick sẵn"]
    E -->|Không| G["Ô Khởi động lại bỏ tick, hiện cảnh báo bot đang dừng"]
    F --> H["Nhập lại mật khẩu admin, bấm Lưu key"]
    G --> H
    H --> I{"Kiểm tra phía server"}
    I -->|Sai mật khẩu| J["Báo sai mật khẩu, đếm chung với khoá đăng nhập"]
    I -->|Sai định dạng key| K["Báo key sai định dạng, không lưu gì"]
    I -->|Đang có thao tác khác| L["Báo đang bận, thử lại sau"]
    I -->|Hợp lệ| M["Lưu key, cất bản cũ"]
    M --> N{"Có khởi động lại?"}
    N -->|Không| O["Thành công: key mới có hiệu lực ở lần khởi động tới"]
    N -->|Có| P["Hiện tiến độ: dừng bot, khởi động, kiểm sức khoẻ"]
    P --> Q{"Bot khoẻ?"}
    Q -->|Có| R["Thành công: hiện PID mới"]
    Q -->|Không| S["Tự quay về key cũ và khởi động lại"]
    S --> T["Báo đã rollback, kèm gợi ý kiểm key"]
```

Luồng quay về key trước: bấm "Quay về key trước" → hộp xác nhận nêu rõ ngày đổi của bản trước → nhập lại mật khẩu → hiện tiến độ restart giống trên.

## 6. Wireframe

### 6.1 Trang "Key & cấu hình" (mở rộng từ giai đoạn 1)

```text
┌─ Header: Listener Admin ─────────── [Theo dõi] [Batch] [Key & cấu hình] ─┐
│ ⚠ Banner hết hạn (đã có ở GĐ1): "router-key hết hạn sau 5 ngày"  [Xem]  │
├──────────────────────────────────────────────────────────────────────────┤
│ Key & cấu hình                       Bot: ● Đang chạy · PID 3447309       │
│                                                                          │
│ ┌ gh-token ─ Token GitHub tạo và cập nhật issue ─────────────────────┐   │
│ │ [OK]  Bắt buộc · Đổi 27/11 14:29 bởi startechai · Hết hạn —         │   │
│ │                              [Thay key]  [Quay về key trước]        │   │
│ └─────────────────────────────────────────────────────────────────────┘   │
│ ┌ router-key ─ Key router của trợ lý ───────────────────────────────┐   │
│ │ [Sắp hết hạn]  Bắt buộc · Đổi 27/11 · Hết hạn 02/12                 │   │
│ │                              [Thay key]  [Quay về key trước]        │   │
│ └─────────────────────────────────────────────────────────────────────┘   │
│ ┌ admin-password ─ Mật khẩu Admin ──────────────────────────────────┐   │
│ │ [OK]  Chỉ đổi trên server: sudo tg-triage secrets set …   [Copy]    │   │
│ └─────────────────────────────────────────────────────────────────────┘   │
│ … các key khác …                                                         │
│                                                                          │
│ Lịch sử thay key (10 lần gần nhất)                                       │
│  27/11 14:29  migrate  gh-token        startechai   OK                   │
│  …                                                                       │
└──────────────────────────────────────────────────────────────────────────┘
```

### 6.2 Panel "Thay key" (mở ngay dưới dòng key; trên mobile mở toàn màn hình)

```text
┌ Thay router-key ───────────────────────────────────────────── [✕] ┐
│ Key mới            [•••••••••••••••••••]   35 ký tự               │
│                    Dán key, không có khoảng trắng.                 │
│ Hết hạn (tuỳ chọn) [ dd/mm/yyyy ]                                  │
│ [✓] Kiểm tra key với dịch vụ trước khi lưu                         │
│ [✓] Khởi động lại bot sau khi lưu (mất tới khoảng 4 phút)          │
│ Mật khẩu admin     [••••••••]                                      │
│                                      [Huỷ]   [Lưu key]            │
└────────────────────────────────────────────────────────────────────┘
```

- `model-key.json`: panel hiện thêm dòng **chỉ đọc** "Nhà cung cấp: deepseek · https://api.deepseek.com/" lấy từ `[model]`. Người dùng chỉ nhập key; server tự dựng JSON scope.
- Ô key: `type=password`, `autocomplete=off`, chỉ hiện **độ dài**. Không có nút "hiện key". Sau khi gửi, giá trị bị xoá khỏi DOM.

### 6.3 Trạng thái sau khi bấm Lưu

| Trạng thái | Hiển thị | Thao tác tiếp |
|---|---|---|
| Đang xử lý | Danh sách bước: ✓ Đã lưu key → ⏳ Đang dừng bot (có thể tới 3 phút) → Khởi động → Kiểm sức khoẻ. Nút Lưu bị khoá | Không đóng được panel; rời trang vẫn có thể xem lại kết quả ở Lịch sử |
| Thành công | Nền xanh: "Đã thay router-key. Bot chạy lại, PID 3451234" | Đóng |
| Đã rollback | Nền vàng: "Bot không khoẻ với key mới nên đã quay về key cũ và chạy lại." | Kiểm lại key; Đóng |
| Rollback hỏng | Nền đỏ: "Không khôi phục được key cũ. Cần xử lý trên server: sudo tg-triage secrets status" | Copy lệnh |
| Restart bị ngắt | Nền đỏ: "Key cũ đã được khôi phục nhưng bot chưa chạy lại. Chạy: sudo systemctl start tg-triage" | Copy lệnh |
| Lỗi nhập | Lỗi ngay dưới ô: "Sai mật khẩu admin" / "Key sai định dạng" / "Kiểm tra với dịch vụ thất bại" | Sửa rồi gửi lại |
| Bận hoặc giới hạn | "Đang có thao tác thay key hoặc deploy khác" / "Quá 10 lần mỗi giờ, thử lại sau HH:MM" | Đóng |
| Helper không chạy | "Dịch vụ ghi key chưa chạy trên server" kèm lệnh CLI thay thế | Copy lệnh |

### 6.4 Breakpoint

| Breakpoint | Bố cục | Ghi chú |
|---|---|---|
| Mobile (< 768px) | Mỗi key là một card dọc, hai nút xếp dọc full-width; panel mở toàn màn hình | Ô nhập tối thiểu cao 44px |
| Tablet (768–1024px) | Card một cột, nút nằm cùng hàng; panel mở ngay dưới card | Lịch sử thu gọn thành danh sách |
| Desktop (> 1024px) | Như wireframe 6.1, nội dung tối đa 960px | Lịch sử dạng bảng |

**Tái sử dụng / mới:** dùng lại card, badge trạng thái, banner hết hạn và nút copy của giai đoạn 1. Thành phần mới: panel thay key, danh sách bước tiến độ, hộp xác nhận rollback, bảng lịch sử.

## 7. Kiểm design system

**Ngày kiểm: 27/11/2026 · Trạng thái: ⚠️ Cần cập nhật** (không chặn giai đoạn 2)

- **Primitive tokens:** ✅ có trong `:root` của `admin_static/app.css` (`--bg`, `--card`, `--border`, `--fg`, `--accent`, `--link`, các màu trạng thái `--s-*`, cỡ chữ `--t-*`, khoảng cách `--sp-*`, `--r`).
- **Semantic tokens:** ⚠️ chưa có token cho trạng thái lỗi, cảnh báo và thành công dạng nền. Giai đoạn 2 cần `--surface-success`, `--surface-warning`, `--surface-danger` và `--fg-danger`.
- **Component tokens:** ❌ chưa có.
- **Màu viết cứng ngoài token:** 8 chỗ.
  - `app.css:47` `#1E2A44` → nên là token nền dòng đang chọn
  - `app.css:80` `#0B1222` → nên là token nền khối code
  - `app.css:152` `#fca5a5` → nên là `--fg-danger`
  - `app.css:224` `#121d30` → nên là token nền sidebar
  - `app.css:235` `#23364f` / `#4c698d` → nên là token nền và viền khi chọn
  - `app.css:239` `#17392f` / `#79deb3` → nên là `--surface-success` và màu chữ đi kèm
  - `app.css:240` `#392a20` / `#ffcf86` → nên là `--surface-warning` và màu chữ đi kèm
- **Khuyến nghị:** thêm 4 token semantic ở trên và dùng ngay cho panel và các trạng thái mới. Thay 8 chỗ viết cứng trong cùng PR nếu không làm diff phình quá; nếu không thì để PR riêng.

## 8. Quyết định của Owner (27/11/2026)

| # | Câu hỏi | Quyết định |
|---|---|---|
| 1 | Mặc định của ô "Khởi động lại bot sau khi lưu"? | Theo trạng thái bot: tick sẵn khi bot đang chạy. Khi bot đang dừng, **không hiện ô restart**: Web chỉ lưu key và hiện cảnh báo "bot đang dừng, bật lại bằng CLI sau khi có GO" (chốt thêm 27/11/2026 17:40, xem Engineering Doc GĐ2 §9) |
| 2 | Tin báo Telegram khi thay key gửi vào đâu? | Group ops; chỉ nêu tên key, người thay và kết quả |
| 3 | Có hiện Lịch sử thay key trên UI? | Có, 10 lần gần nhất. Helper root đọc nhật ký và chỉ trả các trường không nhạy cảm |
| 4 | Ô "Kiểm tra key với dịch vụ trước khi lưu" có tick sẵn? | Có |

## 9. Tài khoản Codex (App Server)

Thêm ngày 07/12/2026 cho task S4 (đổi tài khoản OAuth Codex trên UI). Ảnh Mong muốn đã duyệt: `D:\Listener\evidence\T-261206-s4-codex-auth\prompts\01-mockup\` (3 trạng thái × 2 chiều rộng).

| Mục | Hành vi |
|---|---|
| Vị trí | Một card riêng trong danh sách key: "Tài khoản Codex (App Server)", key `codex-auth`, cùng kiểu các card khác. Badge "Thiếu" khi chưa cấu hình, "OK" khi đã có |
| Dòng tài khoản | Chưa cấu hình: "Chưa cấu hình tài khoản Codex. Bot chưa dùng được App Server." Đã cấu hình: "Đang dùng: a***@example.com · Gói: Plus · Verify lúc 07/12/2026 08:00 · Có bản trước" (hoặc "Chưa có bản trước"). Email luôn che; không bao giờ hiện token. Không đọc được trạng thái: "Chưa đọc được trạng thái tài khoản Codex." |
| Nút | "Cấu hình tài khoản" (chưa có) / "Đổi tài khoản" (đã có). Dịch vụ ghi key không sẵn sàng thì không có nút và không có lệnh CLI thay thế |
| Panel | Dùng lại panel đổi key: ô che ký tự "Nội dung auth.json" (gợi ý "Dán nội dung auth.json lấy bằng `codex login` trên máy của bạn."), ghi chú "Không restart bot — kết nối App Server kế tiếp dùng tài khoản mới.", "Nhập lại mật khẩu Admin", nút "Lưu tài khoản" và "Quay về bản trước". Không có ô hết hạn, ô "Kiểm tra key", ô restart. Ô nhập xoá ngay sau khi gửi |
| Quay về bản trước | Nằm trong cùng panel, gọi đúng luồng rollback; khoá khi chưa có bản trước; cần mật khẩu Admin |
| Thành công | Nền xanh: "Đã đổi tài khoản Codex (App Server). Lưu xong, áp dụng ở kết nối kế tiếp." Quay về bản trước: "Đã quay về tài khoản Codex trước đó. Lưu xong, áp dụng ở kết nối kế tiếp." |
| Lỗi có thể thử lại | Panel giữ mở. `bad_format` yêu cầu dán lại đúng định dạng. Khi OpenAI từ chối tài khoản, UI yêu cầu chạy lại `codex login`. Khi chưa kiểm tra được với OpenAI hoặc hết thời gian, UI hướng dẫn thử lại. Khi thiếu CLI, UI hướng dẫn báo người quản trị máy chủ. Lỗi lưu đã xác nhận chưa đổi file thì báo tài khoản hiện tại được giữ. |
| Kiểm tra bản trước thất bại | Giữ tài khoản hiện tại. Lỗi kiểm tra tạm thời hướng dẫn thử lại, thiếu CLI hướng dẫn báo người quản trị máy chủ, bản trước không dùng được hướng dẫn đăng nhập lại. |
| Cần đối soát | Nếu tài khoản có thể đã đổi và helper chưa xác nhận được kết quả, UI yêu cầu người vận hành đối soát trên máy chủ. Thao tác đổi tiếp bị khóa cho tới khi Owner xác nhận đã đối soát. |
| Lịch sử | Dòng `codex-auth` kết quả "Đã lưu, áp dụng ở kết nối kế tiếp" |
| Giữ nguyên | Mật khẩu xác nhận, CSRF, Origin, rate limit, 8 trạng thái job, notice group ops |
| Sửa kèm | Lỗi CSS có sẵn: `.action-btn` ghi đè nền `.secret-primary`, nên nút chính ("Lưu key", "Cấu hình tài khoản") mất màu nhấn. Owner đã duyệt sửa |

## Changelog

| Phiên bản | Ngày giờ | Thay đổi |
|---|---|---|
| v1.0.0 | 27/11/2026 15:00 | Bản đầu: persona, tình huống, luồng, wireframe, trạng thái, kiểm design system, câu hỏi mở |
| v1.0.0 | 27/11/2026 15:10 | Ghi 4 quyết định của Owner vào §8 (chưa phát hành bản nào trước đó nên giữ số phiên bản) |
| v1.0.0 | 07/12/2026 00:23 | Thêm §9 Tài khoản Codex (App Server): card, panel, copy, trạng thái (task S4) |
