# Design System Master — Listener Admin (v2.0.0)

> **Source of Truth** cho toàn bộ giao diện **Listener Admin** (`listener/src/tg_triage/admin_static/`).
> Mọi thay đổi UI sau này phải đọc và cập nhật đồng bộ tài liệu này + [tokens.css](tokens.css) trước khi triển khai.

---

## 1. Kiến trúc thẩm mỹ & định hướng

- **Tham khảo nền tảng:** Orca Workspace Shell + shadcn/ui component primitives + `ui-ux-pro-max` (`Minimalism & Swiss Style` + `Real-Time / Operations` + `Glassmorphism`).
- **Chế độ màu:** **Light mặc định** (`:root`), chuyển đổi **Dark mode** (`:root[data-theme="dark"]`), lưu tuỳ chọn tại `localStorage["listener-admin.theme"]`.
- **Nguyên tắc bề mặt (Full-Width Flat Frosted Glass + Soft Morphism):**
  - Toàn bộ vùng nội dung (Detail Inspector lẫn Tài nguyên & Cài đặt) **trải full-width theo thiết bị**, không bó `max-width` thừa lề trống.
  - Bề mặt nội dung chính dùng **Flat Frosted Glass** (`--glass-pane`, `--blur-pane`, phân tách bằng đường kẻ mảnh `1px solid var(--border)`), đồng nhất liền mạch với cột danh sách bên trái — **không bọc nội dung thành floating card/tab lơ lửng**.
  - **Elevated Glass + Shadow (`--shadow-overlay`)** chỉ dùng cho lớp nổi: `Project Switcher Popover`, `Filter Dialog`, `Mobile Sidebar Drawer`, và `Login Auth Card`.
  - **Soft Morphism Inset Wells (`--well`, `--well-shadow`)** dùng cho ô nhập liệu, hộp mã thiết bị và khối code/diff.

---

## 2. Hệ màu & Độ tương phản (WCAG AA ≥ 4.5:1)

Token đầy đủ nằm tại [tokens.css](tokens.css) (đồng bộ 1:1 với `listener/src/tg_triage/admin_static/app.css`):

| Vai trò | Light Default | Dark Mode | Tỷ lệ tương phản |
|---|---|---|---|
| Canvas nền | `#eef2f9` + ambient mesh | `#070912` + obsidian mesh | — |
| Mặt kính nội dung (`--glass-pane`) | `rgba(255, 255, 255, 0.80)` + `blur(18px)` | `rgba(15, 19, 30, 0.80)` + `blur(20px)` | — |
| Mặt kính Sidebar (`--glass-sidebar`) | `rgba(255, 255, 255, 0.66)` + `blur(22px)` | `rgba(11, 14, 24, 0.76)` + `blur(22px)` | — |
| Chữ chính (`--fg`) | `#0f172a` | `#f8fafc` | ≥ 16:1 |
| Chữ phụ (`--fg-muted`) | `#475569` | `#94a3b8` | ≥ 6.4:1 |
| Accent / Focus Ring (`--accent`) | `#4f46e5` | `#818cf8` | ≥ 4.5:1 |
| Primary Button | Gradient `#1e293b → #0f172a` / chữ `#f8fafc` | Gradient `#f8fafc → #e2e8f0` / chữ `#0f172a` | ≥ 12:1 |
| Status Pills (`ok`/`warn`/`info`/`hold`/`err`/`chat`) | Nền mềm 11–13% + viền 26–32% + chữ đậm | Nền mềm 16–18% + viền 32–34% + chữ sáng | ≥ 4.5:1 |

---

## 3. Typography & Iconography

- **Quy tắc chữ thường vs code (Bắt buộc):**
  - Toàn bộ chữ giao diện, tiêu đề, metadata, nhãn `Phạm vi`, thời gian, người gửi, nội dung tin nhắn và mô tả trace **dùng `--font-sans` (`font-feature-settings: "tnum" 1`)** — không ép sang font code/monospace.
  - `--font-mono` **chỉ dùng** cho nội dung thực sự là mã/token: `<pre>`, `.agent-diff`, `#profiles-code`, lệnh CLI trong `<code>`, email/ID kỹ thuật trong `<code>`.
- **Thang chữ:** `12px (--t-xs)` · `14px (--t-sm)` · `16px (--t-md)` · `18px (--t-lg)` · `20px (--t-xl)`.
- **Iconography:** **100% SVG inline outline** (`16×16px`, `stroke-width="1.75"`, `stroke="currentColor"`), tuyệt đối không dùng emoji làm icon điều hướng/nút; icon trang trí cạnh chữ gắn `aria-hidden="true"`, nút chỉ có icon phải có `aria-label`.

---

## 4. Kiến trúc Điều hướng & Quản lý Tài nguyên

- **Single Source of Truth Sidebar (`#app-sidebar`):**
  1. **Project Context Switcher (`#project-switcher`):** 1 bộ chọn dự án duy nhất dạng Searchable Combobox Popover (scale 1–30+ dự án), áp dụng chung cho `Theo dõi batch` và `Nhật ký lượt`; khi đang lọc 1 dự án, Topbar hiện 1 pill trạng thái gọn `#project-scope-pill` có nút `×` để gỡ lọc.
  2. **Nhóm Giám sát:** `Theo dõi batch` (`#batches`), `Nhật ký lượt` (`#runs`), `Báo cáo Agent` (`#agent-reports`).
  3. **Nhóm Tài nguyên & Cài đặt:** `Tổng quan` (`#secrets` — giữ đủ DOM tương thích deep-link `#secret-card-*` & test E2E), `Dự án` (`#secrets/projects` — tự nạp dự án + nút tắt `Theo dõi`), `Tài khoản Codex` (`#secrets/accounts`), `AI & Model` (`#secrets/models` — gồm thẻ `Kết nối vendor` ngay trên `Agent Microbig`), `Key & Secrets` (`#secrets/keys`), `Lịch sử thay đổi` (`#secrets/history`).
  4. **Sidebar Footer:** Trạng thái Bot (`#sidebar-bot-state`) + nút chuyển Sáng/Tối (`#theme-toggle`).
- **Global Slim Alert Strip (`#expiry-banner`):** full-bleed sát dưới Topbar (`display: block`), link `Xem Key & cấu hình` luôn nối đuôi inline ngay sau text ở mọi viewport.
- **Dedicated Runs Filter Bar (`#filters`):** sub-toolbar riêng ngay dưới Topbar/Alert, chỉ hiện ở `#runs`.

---

## 5. Responsive Matrix (4 Bậc + Container Queries)

| Bậc thiết bị | Breakpoint | Sidebar | Master-Detail | Tài nguyên & Bảng |
|---|---|---|---|---|
| **Desktop / MBP 13"** | `>= 1200px` (`1200–1320px`: `216px`; `> 1320px`: `228px`) | Cố định + nút thu gọn (`body.sidebar-collapsed`) | Master `264–304px` + Flat Detail full phần còn lại | 5 KPI 1 hàng · 2 cột Key/Model · Bảng 5 cột |
| **iPad Landscape / Cửa sổ hẹp** | `1024px – 1199px` | Slide-over Drawer (`body.sidebar-open` + blur scrim) | Master `268px` + Flat Detail full phần còn lại | 5 KPI 1 hàng · 2 cột Key/Model · Bảng 5 cột |
| **iPad Portrait / Narrow** | `768px – 1023px` | Slide-over Drawer | Master `256px` + Flat Detail (tự xếp dòng qua `@container`) | KPI lưới 3+2 · `AI & Model` xếp dọc · Bảng 5 cột |
| **Phone** | `< 768px` | Slide-over Drawer | Chuyển 2 màn hình List ⇄ Detail (`100%` width) | Tiêu đề + nút `Làm mới` cùng hàng 1 · KPI 2 cột (thẻ lẻ full hàng) · Bảng → Card rows (`display: block`) |

- **CSS Container Query (`container-type: inline-size; container-name: detail`):** đặt trên `.batch-detail`, `.detail`, `.agent-detail` — khi cột chi tiết `< 560px`, mỗi hàng tin nhắn tự chuyển sang layout 2 hàng (Hàng 1: Giờ + Trạng thái; Hàng 2: Người gửi + Nội dung full-width), ngăn tuyệt đối lỗi badge đè chữ hoặc bóp text.
- **Touch & Safe-Area:** touch target ≥ `44px` trên form & mobile/tablet (`@media (pointer: coarse)`), `scroll-margin-top: 72px` cho anchor, tôn trọng `env(safe-area-inset-*)`.

---

## 6. Motion & Security Invariants

- **Motion:** Chỉ animate `transform` / `opacity` (`glassReveal`, `panelExpand`, `livePulse`, `stepGlow`, `scale(0.985)` press), bọc trọn trong `@media (prefers-reduced-motion: no-preference)`. Không phụ thuộc `animationend` cho logic state.
- **Zero-Build & Strict CSP:** Chỉ 3 file tĩnh trong `listener/src/tg_triage/admin_static/` (`index.html`, `app.css`, `app.js`); không inline `<style>` / `style=""` / `<script>` / `on*` / URL `http(s)://` / `innerHTML` / `<textarea>`; giữ selector `.action-btn.secret-primary {` (không dùng bare `.secret-primary {`) và giữ `#secret-panel` `position: static` inline trong card.
