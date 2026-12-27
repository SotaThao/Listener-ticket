# Design System Master — Listener Admin (v2.1.1)

> **Source of Truth** cho toàn bộ giao diện **Listener Admin** (`listener/src/tg_triage/admin_static/`).
> Mọi thay đổi UI phải sửa [tokens.css](tokens.css) và tài liệu này trước, rồi mới sửa `app.css` (quy trình ở mục 12).

| | |
|---|---|
| **Ngôn ngữ thị giác** | Apple Glassmorphism / Liquid Glass |
| **Chế độ `apple-hig`** | `web_apple_inspired`: web lấy cảm hứng từ Apple, **không phải** component native của iOS hay macOS, và không làm giống giao diện hệ thống đến mức gây nhầm là sản phẩm của Apple |
| **Chi tiết ticket 2026-12-27** | Một thẻ quyết định và bảy bước tương tác dùng chung cho cả ba khu vực. Trạng thái thuộc thẻ. Tên dự án đặt dưới tiêu đề. Cài đặt giữ xác thực riêng. |
| **Khác v2.0.0** | Thêm 5 bậc vật liệu kính, viền sáng (specular), tile KPI nổi, pill đang chọn, màu hệ thống Apple đã hiệu chỉnh tương phản, thang bo góc mới, chuyển động chỉ dùng `transform`/`opacity`, và fallback cho giảm trong suốt, tăng tương phản, giảm chuyển động |
| **Bản chỉnh 2026-12-25** | Owner duyệt **phương án A — Pure Liquid Glass Rim**: nút, chip và tile bỏ hẳn viền xám, thay bằng viền khúc xạ `--rim-liquid`; nút thành viên thuốc. Quy tắc ở mục 2.4, 5, 6 và 10 |
| **Select và dropdown 2026-12-25** | Owner yêu cầu đồng bộ ô chọn và menu xổ. Mọi `<select>`, bộ chọn model và bộ chọn dự án giờ là **một họ**: cùng ô đóng, cùng menu mở. Quy tắc ở mục 10.1, giá trị ở mục 12 của `tokens.css` |
| **Bộ chọn model 2026-12-25** | Owner yêu cầu chọn được model của mọi vendor đã kết nối, theo cách của Orca. Mọi ô chọn model dùng `createModelPicker`, thành viên thứ ba của họ ô chọn (mục 10.1) |
| **Danh sách hãng AI 2026-12-25** | Owner yêu cầu theo bố cục của Orca. Mỗi hãng một `.provider-row`: tên, trạng thái, thao tác; tài khoản Codex là các dòng con cùng cột. Mỗi dòng có tối đa một nút chính, phần còn lại nằm trong `⋯` (`rowActions`). Form mở ngay trong dòng của nó. Mức đã dùng là `<progress>` dưới pill trạng thái (`quotaLines`): xanh, cam từ 80%, đỏ từ 95%, luôn kèm số. Hãng có nhiều nhóm model thì mỗi nhóm một tên nhỏ phía trên; hãng tính tiền thì hiện một dòng số dư; hãng không cho đọc thì nói rõ. Đầu danh sách hiện riêng giờ đọc hạn mức của Codex và của các hãng khác, cùng nút `Cập nhật hạn mức`. Giờ đặt lại hiện bằng chữ cạnh từng hạn mức có dữ liệu. Đang đọc thì nút dùng `aria-disabled` để giữ focus. Đọc lỗi thì giữ số liệu và giờ đọc gần nhất |
| **Bảng model 2026-12-25** | Owner báo mỗi nơi một kiểu cài đặt, khó dùng. Bốn thẻ model gộp thành **một bảng**, cùng `createModelPicker`, một thanh lưu, một hộp nhập mật khẩu (mục 10.2). Combobox model `.codex-model-*` đã bỏ |
| **Bảng ticket và danh sách batch 2026-12-25** | Owner yêu cầu dễ dùng hơn, tham khảo Kanban, GitHub, Slack, Trello. `Báo cáo Agent` mở bằng bảng theo **người đang giữ việc** (`.board`), cột `Cần bạn` đứng đầu. `Batch tin nhắn` là danh sách kiểu Slack: nhóm, giờ, câu đầu, kết quả, chia theo ngày. Kéo thẻ sang cột khác mở hộp xác nhận của bước đó, kéo trong hàng chờ đổi thứ tự Agent nhận việc |
| **Đồng bộ các dự án 2026-12-26** | Owner yêu cầu thống nhất giao diện, lấy phần Microbig làm chuẩn. Mọi dự án dùng cùng bảng, thẻ, khung tiến trình, nhãn trạng thái, thông báo và cách đọc lỗi. Phần dự án không có thì ghi rõ, không ẩn và không thêm quyền. Quy tắc ở mục 5, 8, 10 và 10.2 |
| **Giữ nguyên từ v2.0.0** | Workspace phẳng full-width, kiến trúc sidebar, 4 bậc responsive, container query, zero-build, CSP nghiêm ngặt |

**Nhãn nguồn gốc** dùng trong tài liệu và token: `Platform convention` (theo thông lệ nền tảng Apple), `Project decision` (dự án tự chọn), `Assumption` (chưa kiểm chứng). Giá trị không gắn nhãn là `Project decision`. Không có giá trị nào ở đây được ghi là `Apple official`.

---

## 1. Kiến trúc thẩm mỹ & định hướng

- **Tham khảo nền tảng:** Orca Workspace Shell, component primitives kiểu shadcn/ui, và chất liệu kính của macOS Sequoia / iOS 26, cộng các tinh chỉnh của macOS 27 (mục 2.5).
- **Chế độ màu:** **Light mặc định** (`:root`), chuyển sang **Dark** bằng `:root[data-theme="dark"]`, lưu lựa chọn tại `localStorage["listener-admin.theme"]`.
- **Bốn loại bề mặt, mỗi loại một việc:**

| Loại | Dùng cho | Cách dựng |
|---|---|---|
| **Pane phẳng full-width** | Sidebar, Topbar, cột danh sách, Detail Inspector, Lượt, Chi phí, Báo cáo Agent, Tài nguyên | Vật liệu kính + blur, ngăn cách bằng hairline `--border`. **Không** đổ bóng, **không** bọc nội dung thành card lơ lửng |
| **Lớp nổi (Elevated Liquid Glass)** | `Filter Dialog`, hộp xác nhận GĐ3, Sidebar Drawer, `Login Auth Card`; mọi menu xổ | Dialog, drawer, login: **một** hairline `--border-glass` + `--rim-glass` + lớp sáng `--sheen-*` + `--shadow-overlay`. Menu xổ: `border: 0` + `--menu-shadow` (mục 10.1) |
| **Điều khiển và tile kính lỏng (Liquid Rim)** | Nút, chip lọc, nút toolbar, ô chọn, combobox, bộ chọn dự án, tile KPI/tài nguyên, mục đang chọn | **Không viền.** Mép là `--rim-liquid` vẽ trên `::after`; thân dùng `--btn-*`, `--glass-tile` hoặc `--glass-pill`; độ nổi là `--shadow-liquid` (tile: `--rim-glass` + `--shadow-tile`) |
| **Giếng lõm (Recessed Soft Glass Well)** | Ô nhập, ô tìm kiếm, mã thiết bị, khối code/diff, form chỉnh sửa, đầu bảng | `--well` / `--code-bg` + `--well-shadow`. Ô nhập dùng `--well-field`, sáng hơn, để không bị nhầm là đang khoá |

- **Full-width là bắt buộc:** pane nội dung luôn rộng 100% phần còn lại. Không thêm `max-width` để lại lề trống hai bên. Chỉ được giới hạn độ dài dòng của một đoạn văn (`80ch`, `110ch`) hoặc độ rộng của một ô nhập đơn lẻ.

---

## 2. Vật liệu kính

### 2.1 Năm bậc vật liệu

| Token | Light | Dark | Blur đi kèm | Vai trò dùng nó |
|---|---|---|---|---|
| `--glass-ultra-thin` | trắng 36% | trắng xanh 4,5% | `blur(10px) saturate(180%)` | `--glass-card`: card nằm trong pane. Blur của bậc này dùng cho lớp phủ nền (`--blur-scrim`) |
| `--glass-thin` | trắng 48% | obsidian 52% | `blur(20px) saturate(185%)` | `--glass-list`: cột danh sách |
| `--glass-regular` | trắng 64% | obsidian 66% | `blur(28px) saturate(190%)` | `--glass-pane`: pane nội dung chính và thẻ đăng nhập |
| `--glass-thick` | trắng 88% | obsidian 90% | `blur(40px) saturate(210%)` | `--glass-popover`: dialog, drawer, menu của `<select>`; làm nền cho dải cảnh báo có sắc cam hoặc đỏ |
| `--glass-chrome` | ngọc trai 56% | obsidian 58% | `blur(32px) saturate(200%)` | `--glass-sidebar`, `--glass-topbar`: thanh điều hướng, thanh lọc |
| `--glass-menu` | trắng 98% | obsidian 98% | dùng `--blur-popover` | Menu mở **bên trong** một pane đã có blur: bộ chọn dự án, menu chọn model |

Component **chỉ gọi token vai trò** (`--glass-pane`, `--blur-pane`…). Theme chỉ đổi token vật liệu, nên một thay đổi ở bậc vật liệu tự áp dụng cho mọi nơi.

### 2.2 Quy tắc blur

1. Chỉ đặt `backdrop-filter` ở **lớp ngoài cùng** của một vùng: sidebar, topbar, cột danh sách, pane, popover, dialog, lớp phủ. Card, tile, pill và giếng nằm trong pane **không** có blur riêng. Lý do: trình duyệt chỉ lấy nền đến tổ tiên gần nhất có `backdrop-filter`, nên blur lồng nhau tốn GPU mà không thấy khác.
2. Luôn viết đủ cặp `backdrop-filter` và `-webkit-backdrop-filter`, cùng giá trị `var(--blur-*)`.
3. Card chứa menu xổ xuống **không** được có `backdrop-filter`, `filter` hay `transform` còn hiệu lực sau khi animation kết thúc. Các thuộc tính này tạo stacking context và làm menu bị card kế tiếp che.
4. Blur lồng nhau không làm mờ được chữ nằm dưới menu, nên menu trong pane phải dùng `--glass-menu`. Không dùng `--glass-thick` ở đó. Menu của `<select>` là ngoại lệ: trình duyệt mở nó ở top layer, ngoài mọi pane, nên blur của nó có tác dụng thật và nó dùng `--glass-popover`.
5. Trong suốt không được là dấu hiệu duy nhất để tách lớp. Mỗi lớp luôn có thêm hairline, viền sáng hoặc bóng.
6. Nút kính lỏng cũng theo quy tắc 1. Mockup được duyệt có `backdrop-filter` riêng trên nút, nhưng trong app nút luôn nằm trong pane đã blur, nên bỏ đi và giữ đúng phần thân, viền và bóng.

### 2.3 Nền wallpaper

`--canvas-mesh` nằm trên một lớp `position: fixed` riêng (`body::before`), để nền đứng yên khi cuộn và không phải vẽ lại.

- **Light:** nền ngọc trai, ánh xanh trời, tím lavender, xanh mint và hồng nhạt.
- **Dark:** nền obsidian, ánh sapphire, indigo, teal và tím.
- **Màn đăng nhập** thêm `--canvas-glow`: ánh sáng gom sau thẻ, vì đó là thẻ kính duy nhất chỉ có wallpaper phía dưới. Trên điện thoại, lớp này được vẽ rộng 220% để không bị kéo thành vệt dọc.
- Mỗi quầng sáng có 5 điểm dừng giảm dần, để không thấy đỉnh nhọn hay mép cắt.

### 2.4 Ánh sáng ở mép và độ cao

| Token | Tác dụng |
|---|---|
| `--border` | Hairline ngăn cách pane và hàng: `rgba(60, 60, 67, 0.12)` light, `rgba(235, 235, 245, 0.14)` dark (`Platform convention`) |
| `--border-glass`, `--border-specular` | Hairline duy nhất của lớp nổi, và vệt sáng mép trên của kính. Khi giảm trong suốt hoặc tăng tương phản, `--border-glass` cũng là màu viền đặc của nút và tile |
| `--rim-liquid` | **Viền khúc xạ** 1px, gradient chéo 142°: sáng ở góc trên trái, gần tắt ở giữa, sáng lại ở góc dưới phải. Thay cho mọi viền xám của nút, chip và tile |
| `--rim-primary` | Cùng viền đó cho nút xanh, vệt trắng nhẹ hơn |
| `--rim-mask` | Mặt nạ giữ lại đúng 1px ở mép (`mask-composite: exclude`, kèm `-webkit-mask-composite: xor`) |
| `--edge-depth` | Điểm mờ nhất trên viền khúc xạ: 5% ở light, 4% ở dark. **Không còn** là đường viền ngoài |
| `--rim` / `--rim-glass` / `--rim-pill` | Vệt sáng cho bề mặt phẳng / mép vát bên trong cho lớp nổi và tile / vệt nhẹ cho pill trạng thái |
| `--menu-rim`, `--menu-shadow` | Mép của menu xổ: vệt sáng trên trái, vệt nhạt hơn dưới phải, một hairline kính. Vẽ bằng `box-shadow` vì menu của `<select>` không có pseudo-element. `--menu-shadow` cộng thêm `--shadow-overlay` |
| `--shadow-liquid`, `-hover`, `-ok`; `--shadow-primary`, `-hover` | Mặt khum bên trong (sáng trên, sáng dưới, ánh mềm) + **một** bóng lông rất nhạt. Nút xanh thêm quầng xanh nhẹ |
| `--sheen-tile`, `--sheen-overlay`, `--sheen-head`, `--sheen-hover` | Lớp sáng bên trong tile, lớp nổi, đầu card, và khi rê chuột |
| `--shadow-liquid` → `--shadow-tile` → `--shadow-float` → `--shadow-overlay` | Bóng môi trường tăng dần theo độ cao. Pane phẳng và card trong pane không dùng |

**Cách dựng viền kính lỏng (bắt buộc cho mọi điều khiển nổi mới):**

1. `border: 0` và `position: relative`. Thêm selector vào nhóm `::after` dùng chung trong `app.css`, không viết lại gradient hay mặt nạ ở từng component.
2. `::after` chỉ dành cho viền. `::before` đã dùng cho ánh sáng khi rê chuột (nút, tile) và vạch đánh dấu (mục đang chọn). Ngoại lệ duy nhất: `.control` bọc ngoài `<select>` và combobox, vì hai thẻ này không chứa được pseudo-element. Ở đó `::before` là viền, `::after` là mũi tên.
3. **Không chồng viền:** không đặt `border` xám, `box-shadow: 0 0 0 …` hay bóng đậm lên cùng một nút. Ba lớp đó chồng nhau là lý do bản đầu của v2.1.0 trông nặng.
4. Card trong danh sách Agent vẫn có hairline khi nghỉ, nên viền kính của nó đặt `inset: -1px` để trùng lên hairline.

### 2.5 Đối chiếu với macOS 27 (kiểm ngày 2026-12-25)

Ghi chú 27.3 của Apple không nêu thay đổi Liquid Glass nào; phần chỉnh giao diện thuộc macOS 27 nói chung. Bảng này là `Project decision` lấy theo hướng đó, không phải bản sao giao diện hệ thống.

| macOS 27 | Listener Admin v2.1.0 |
|---|---|
| Sidebar sát mép cửa sổ | Có. Dưới `1200px` là drawer |
| Thanh công cụ thống nhất, có nền | Có: `--glass-topbar` + hairline |
| Kính dễ đọc hơn | Có: ngưỡng tương phản ở mục 3, menu dùng `--glass-menu` |
| Viền tối hơn và vệt sáng rõ hơn | Chỉ giữ vệt sáng. **Owner chọn bỏ viền tối** (2026-12-25) vì làm nút trông nặng; người cần viền rõ bật tăng tương phản |
| Icon sidebar có màu | Có: icon dùng `--accent` |
| Thanh trượt chỉnh độ trong của kính | **Chưa có.** Cần thêm điều khiển trong `index.html` và `app.js`. Hiện chỉ theo cài đặt giảm trong suốt của hệ điều hành |

**Khác Apple HIG có chủ ý:** HIG khuyên không dùng Liquid Glass ở lớp nội dung. Dự án vẫn dùng kính cho pane và tile KPI theo yêu cầu của bản nâng cấp này. Để giữ dễ đọc, lớp nội dung dùng bậc kính dày hơn, card không có blur riêng và chữ luôn đạt mục 3.

---

## 3. Màu & tương phản (WCAG AA)

Ngưỡng của dự án (`Project decision`, theo WCAG AA): **chữ ≥ 4.5:1**, **vòng focus, viền ô nhập chữ và hình trạng thái ≥ 3:1**. Tỷ lệ dưới đây là **giá trị thấp nhất** trên mọi lớp bề mặt mà component thật sự dùng, lấy tại điểm xấu nhất của nền wallpaper sau khi áp `saturate()` của vật liệu.

| Vai trò | Light | Thấp nhất | Dark | Thấp nhất |
|---|---|---|---|---|
| Chữ chính `--fg` | `#1d1d1f` | 11.0:1 | `#f5f5f7` | 6.1:1 |
| Chữ phụ `--fg-muted` | `#484b55` | 5.7:1 | `#b6bbca` | 4.5:1 |
| Accent và link `--accent`, `--link` | `#0055b3` | 4.7:1 | `#8ac9ff` | 4.6:1 |
| Chữ trên nút chính `--btn-primary-fg` | `#ffffff` trên xanh kính `rgba(0, 104, 224, 0.93)` → `rgba(0, 92, 206, 0.94)` | 4.6:1 | `#ffffff` trên `rgba(14, 116, 230, 0.92)` → `rgba(8, 100, 208, 0.94)` | 4.8:1 |
| Nút xanh lá `--btn-ok-fg` | `#145a28` | 5.4:1 | `#86efac` | 4.6:1 |
| Nút cam (cần đăng nhập lại) `--warn-fg` | `#8a3e00` | 4.8:1 | `#ffc266` | 4.5:1 |
| Nút đỏ `--btn-danger-fg`; khi rê chuột `--err-fg` | `#b42318`; `#a20011` | 5.2:1 | `#ffa39c`; `#ffa39c` | 4.6:1 |
| Pill thành công `--ok-fg` | `#17612b` | 5.6:1 | `#6fe38f` | 4.6:1 |
| Pill cần chú ý `--warn-fg` | `#8a3e00` | 5.6:1 | `#ffc266` | 4.7:1 |
| Pill lỗi `--err-fg` | `#a20011` | 6.1:1 | `#ffa39c` | 4.5:1 |
| Pill tạm giữ `--hold-fg` | `#713790` | 5.9:1 | `#e0b3ff` | 4.6:1 |
| Pill đang chạy `--run-fg` | `#004e9f` | 6.0:1 | `#93ccff` | 4.6:1 |
| Pill trung tính `--chat-fg` | `#3f424b` | 7.5:1 | `#d3d7e2` | 5.2:1 |
| Chữ mục menu `--fg` trên viên đang chọn `--option-selected` | `#1d1d1f` | 12.6:1 | `#f5f5f7` | 8.5:1 |
| Chữ phụ và tên nhóm trong menu `--fg-muted` | `#484b55` | 6.5:1 | `#b6bbca` | 4.8:1 |
| Dấu tích `--accent` trên viên đang chọn (ngưỡng 3:1) | `#0055b3` | 5.3:1 | `#8ac9ff` | 5.2:1 |
| Vòng focus `--ring` | `#0071e3` | 3.2:1 | `#409cff` | 4.9:1 |
| Viền ô nhập `--control-border` | xám 62% | 3.0:1 | trắng 46% | 3.5:1 |

- **Màu hệ thống gốc và màu chữ là hai nhóm token khác nhau.** `--sys-blue` (`#007aff` / `#0a84ff`), `--sys-green` (`#248a3d` / `#30d158`), `--sys-orange` (`#b25000` / `#ff9f0a`), `--sys-red` (`#d70015` / `#ff453a`), `--sys-purple` (`#8944ab` / `#bf5af2`) là `Platform convention`, chỉ dùng cho chấm, vòng, mảng màu và sắc nền. `#007aff` trên nền trắng chỉ đạt khoảng 4.0:1 và `#248a3d` khoảng 4.4:1, nên **không dùng trực tiếp làm chữ nhỏ**. Chữ dùng `--accent`, `--link` và `--*-fg` đã hiệu chỉnh.
- **Hình trạng thái đặc** (chấm bước, thanh tiến độ) dùng `--s-ready`, `--s-need`, `--s-hold`, `--s-esc`, `--s-run`, `--s-chat`. Chữ hoặc số nằm trên đó luôn dùng `--on-status`, vì dark mode cần chữ tối trên màu sáng.
- **Sắc nền trạng thái ở light** (`--*-bg`) đã pha sẵn với trắng, alpha khoảng 80%, để pill không bị đục khi nằm trên nền xanh, tím hay mint. Dark giữ màu hệ thống với alpha thấp.
- **Màu nút chính khác mockup có chủ ý:** xanh `rgba(10, 132, 255, 0.88)` → `rgba(0, 113, 227, 0.94)` trong mockup chỉ cho chữ trắng 3.1–4.3:1. Token dùng xanh sâu hơn một chút để đạt 4.5:1 ở mọi điểm của gradient.
- **Viền pill trạng thái** (`--*-bd`) giảm còn khoảng 20% ở light và 25–30% ở dark, để pill không nặng hơn nút. Khi giảm trong suốt hoặc tăng tương phản, viền này đậm trở lại.
- **Ô chọn không có viền 3:1, và có chủ ý.** Người dùng nhận ra ô chọn nhờ chữ và mũi tên `--fg-muted`, cả hai đều ≥ 4.5:1. Ô gõ chữ thuần thì vẫn phải có viền `--control-border` ≥ 3:1. Bật tăng tương phản thì ô chọn có viền đặc.
- **Không truyền trạng thái chỉ bằng màu.** Pill luôn có chữ. Mục đang chọn có thêm mặt kính nổi và vạch đánh dấu. Bước tiến trình có số và nhãn.

---

## 4. Typography & Iconography

- **Quy tắc chữ thường và code (Owner bắt buộc):**
  - Mọi chữ giao diện dùng `--font-sans`: tiêu đề, metadata, nhãn `Phạm vi`, thời gian, tên người gửi, nội dung tin nhắn, email, số token, chi phí, tên tệp trong danh sách và tóm tắt trace. **Không ép sang font code.**
  - `--font-mono` **chỉ dùng** cho `<pre>`, `.agent-diff`, `#profiles-code` và lệnh hoặc token kỹ thuật trong `<code>`.
  - Số thẳng cột nhờ `font-variant-numeric: tabular-nums` trên `body`, không nhờ font mono. Khi cần đổi cỡ hay độ đậm, viết `font-size` và `font-weight` riêng. Viết tắt `font:` sẽ xoá mất `tabular-nums`.
- **Font stack:** `-apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", "Inter", "Segoe UI Variable Text", system-ui, sans-serif`. Không tải font từ ngoài. Máy không phải Apple dùng font hệ thống của máy đó.
- **Thang chữ (rem):** `--t-2xs` 11 · `--t-xs` 12 · `--t-sm` 14 · `--t-md` 16 · `--t-lg` 18 · `--t-xl` 20 · `--t-2xl` 24 · `--t-display` 22–30 co giãn. Không có chữ nào dưới 11px.
- **Tracking:** tiêu đề dùng `--track-display` (`-0.015em`). Nhãn viết hoa dùng `--track-caps` (`0.04em`).
- **Icon:** 100% SVG inline outline (`16×16px`, `stroke-width="1.75"`, `stroke="currentColor"`). Không dùng emoji làm icon. Icon trang trí có `aria-hidden="true"`; nút chỉ có icon phải có `aria-label`.

---

## 5. Hình học

- **Bo góc:** `--r-xs` 6 (code, ô nhỏ) · `--r-sm` 10 (ô nhập, mục sidebar) · `--select-radius` 12 (ô chọn, combobox, bộ chọn dự án) · `--r-md` 14 (giếng lớn, hộp lồng trong card) · `--menu-radius` 16 (mọi menu xổ) · `--r-lg` 18 (card, tile) · `--r-xl` 22 (dialog, login, drawer) · `--r-pill` 999 (nút, chip, pill, chấm).
- **Đồng tâm:** góc trong = góc ngoài − padding. Menu xổ bo 16 với padding 6 thì mục bên trong bo 10: `--option-radius` được tính từ hai token kia, không viết số riêng.
- **Nút là viên thuốc (Owner duyệt 2026-12-25):** nút hành động, nút toolbar, chip lọc và mục đang chọn trong nhóm phân đoạn dùng `--r-pill`. Card, tile, ô nhập, pane, dialog và menu giữ góc vuông mềm. Ngoại lệ: nút chứa câu dài xuống dòng (`.agent-picks`) dùng `--r-md`. Ô chọn không phải nút nên dùng `--select-radius`.
- **Phân biệt nút với pill trạng thái** khi cả hai đều là viên thuốc: nút cao từ `36px`, có mép kính, bóng và chữ 14px; pill thấp hơn, chữ 12px, có viền sắc nhạt và không có bóng.
- **Khoảng cách:** nhịp 4/8px: `--sp-1` 4 · `--sp-2` 8 · `--sp-3` 12 · `--sp-4` 16 · `--sp-5` 24 · `--sp-6` 32.
- **Vùng chạm:** ≥ `44px` ở `< 768px` và trên mọi thiết bị cảm ứng (`@media (pointer: coarse)`). Với chuột, nút cao tối thiểu `36px`.
- **Chiều cao màn hình:** viết `100vh` rồi `100dvh` trong cùng một rule. Không đặt chiều cao cố định cho khung chứa chữ.
- **Safe area:** shell, topbar, drawer, dialog và đáy pane trên điện thoại đều tôn trọng `env(safe-area-inset-*)`.
- **Phần dùng chung trong `app.js`:** nhãn trạng thái `statusBadge(text, tone)`, nút `actionButton`, thông báo `showNotice`, màn trống `emptyState`. Sáu mức màu là `idle`, `run`, `hold`, `need`, `ok` và `danger`, luôn có chữ. Lỗi được đọc thành cảnh báo.
- **Ngày giờ và số:** `dateTime` ghi ngày trước giờ, theo múi giờ trình duyệt; ngày có năm ghi `dd/mm/yyyy`. Số chưa có dữ liệu ghi `—`. `number`, `formatCompactTokens`, `formatUsd` và `formatCostShort` dùng chung một quy ước, giữ dấu ước tính.

---

## 6. Motion

- **Chỉ animate `transform` và `opacity`.** Đổi màu nền, viền và chữ là tức thì. Bóng và mặt khum khi rê chuột nằm sẵn trên `::before` và chỉ đổi `opacity`.
- **Đường cong và thời lượng:** `--ease-spring: cubic-bezier(0.22, 1, 0.36, 1)`; `--dur-fast` 120ms (nhấn, hover) · `--dur-base` 200ms (popover, vạch chọn) · `--dur-slow` 320ms (drawer, dialog).
- **Nút và chip kính lỏng:** nhấc `--lift-liquid` (`-0.5px`) khi rê chuột, co `--press-liquid` (`scale(0.97)`) khi nhấn, `--dur-liquid` 220ms với `--ease-spring`. Nút đang khoá không nhúc nhích.
- **Tương tác nhỏ khác:** tile tài nguyên nâng 2px và sáng lên khi rê chuột; tile, hàng danh sách và bộ chọn dự án co `scale(0.985)` khi nhấn, vì bề mặt rộng mà co 3% thì giật; popover và dialog bung từ `scale(0.985)`; drawer trượt bằng `translateX`.
- **Menu xổ:** bung bằng `panelExpand` 200ms như mọi popover. Viên sáng khi rê chuột nằm sẵn trên `::before` của từng mục và chỉ đổi `opacity` trong 120ms.
- Hiệu ứng rê chuột nằm trong `@media (hover: hover)`. Toàn bộ chuyển động nằm trong `@media (prefers-reduced-motion: no-preference)`.
- Animation vào màn hình dùng `backwards`, không dùng `both`/`forwards`, để không giữ lại stacking context (mục 2.2).
- Logic trạng thái không phụ thuộc `animationend` hay `transitionend`.

---

## 7. Fallback bắt buộc

| Điều kiện | Hành vi |
|---|---|
| `prefers-reduced-transparency: reduce` | Mọi vật liệu thành màu đặc, tắt blur, tắt lớp sáng và bóng khum, nền canvas một màu. `--rim-liquid` thành **viền đặc** `--border-glass`, viền pill đậm hơn |
| `prefers-contrast: more` | Kính gần như đặc, chữ và màu trạng thái đậm hơn (dark: sáng hơn), viền pill và ô nhập đậm, link luôn gạch chân. `--rim-liquid` và `--rim-primary` thành **viền đặc** 66–68%; mục đang chọn có viền `--active-border` |
| `prefers-reduced-motion: reduce` | Bỏ trượt, nâng, co giãn, nhịp đập và sọc chạy. Popover, dialog và drawer chỉ còn mờ dần 120ms |
| `forced-colors: active` | Gradient và bóng bị trình duyệt bỏ, nên nút, chip và tile có lại `border: 1px solid ButtonBorder`. Trả `<select>` về giao diện hệ thống (`appearance: auto`, bỏ mũi tên riêng), menu tự vẽ có viền `ButtonBorder`; mục đang chọn có viền `Highlight`; chấm và thanh tiến độ vẫn thấy được |
| Trình duyệt không hỗ trợ `backdrop-filter` | Pane dùng bậc kính dày hơn qua `@supports not`, chữ vẫn đọc được |
| Trình duyệt không hỗ trợ `appearance: base-select` | Ô đóng giữ nguyên hình dạng. Danh sách mở ra do trình duyệt vẽ, có nền đặc `--menu-solid` và chữ `--fg` theo đúng theme |

Ba điều kiện đầu được xử lý chủ yếu bằng cách **đổi giá trị token**, nên component mới tự có fallback nếu chỉ dùng token.

---

## 8. Kiến trúc Điều hướng & Quản lý Tài nguyên

- **Single Source of Truth Sidebar (`#app-sidebar`):**
  1. **Bộ chọn dự án (`#project-switcher`):** một combobox tìm được, dùng chung cho `Batch tin nhắn`, `Nhật ký lượt`, `Chi phí` và `Báo cáo Agent`. Bộ chọn này và ô **Dự án** trên bảng đọc cùng một danh mục: mã dự án, tên, kho mã, các giai đoạn và quyền quyết định. Tên dự án chính lấy từ phần cuối tên kho mã. Thiếu danh mục thì báo thiếu và cho tải lại. Mặc định gộp mọi dự án, mỗi dòng có `.proj-tag`. Khi lọc một dự án, Topbar hiện `#project-scope-pill` có nút `×`; tab trình duyệt ghi tên màn và dự án. Trên điện thoại, chọn xong thì đóng ngăn bên và trả focus về nút mở ngăn.
  2. **Nhóm Giám sát:** `Batch tin nhắn` (`#batches`), `Nhật ký lượt` (`#runs`), `Chi phí` (`#costs`), `Báo cáo Agent` (`#agent-reports`).
     - **Địa chỉ ticket** là `#agent-reports/<project_id>/<number>`, vì hai dự án có thể trùng số. Địa chỉ cũ chỉ có số mở ticket của dự án có quyền quyết định. Bấm số ticket mở trang trong Admin; **GitHub** mở issue trong thẻ mới. Số lượt hiện dạng ngắn (`#41`), địa chỉ giữ số đầy đủ.
     - **Số trên menu** (`.nav-count[data-tone="need"]`) đếm ticket **Cần bạn** trong dự án đang chọn. Bảng đang mở đọc lại mỗi 15 giây, số trên menu mỗi 60 giây khi ở trang khác; tab bị ẩn thì ngừng.
     - **Quay lại bảng** thì giữ dự án, vị trí cuộn và đưa focus về thẻ đã mở. Đổi dự án thì bỏ chi tiết ngoài phạm vi và cập nhật mọi số đếm. Liên kết **Quản lý dự án** mở `#secrets/projects`.
     - **Nhóm đã chuyển dự án:** lượt cũ thuộc dự án đang nhận tin. Chỉ nối lượt với ticket khi kho mã khớp; nếu không, ghi **Chưa xác định ticket** và vẫn tính chi phí vào dự án.
  3. **Nhóm Tài nguyên & Cài đặt:** `Tổng quan` (`#secrets` — giữ đủ DOM tương thích deep-link `#secret-card-*` & test E2E), `Dự án` (`#secrets/projects` — tự nạp dự án + nút tắt `Theo dõi`), `AI & Provider` (`#secrets/models` — gồm bảng `Model cho từng việc`, rồi danh sách `Hãng AI & tài khoản`; địa chỉ cũ `#secrets/accounts` mở trang này ở dòng Codex), `Key & Secrets` (`#secrets/keys`), `Lịch sử thay đổi` (`#secrets/history`).
     - **Làm mới** đọc các nguồn của màn đang mở, ghi giờ đọc riêng từng nguồn. Nguồn lỗi thì giữ giờ cũ và báo chưa đọc được.
     - **Mỗi dự án một dòng:** tên, kho mã, nhóm, trạng thái chạy, thao tác và ba ô giai đoạn. Trạng thái chạy của dự án chính lấy từ tiến trình bot, không suy ra từ chế độ ghi ticket. Chỉ vẽ công tắc khi máy chủ trả trạng thái bật hoặc tắt; còn lại ghi rõ không có giai đoạn, chưa cấu hình, chưa có công tắc, đang đọc hay đọc lỗi.
     - **Mật khẩu:** thay đổi cài đặt phải nói rõ phạm vi và hỏi mật khẩu từng lần. Thử model GĐ1 chỉ cần phiên đăng nhập.
     - **Lịch sử thay đổi** chỉ có key, tài khoản Codex và model GĐ1. Trang nói rõ chưa có lịch sử công tắc và model GĐ2, GĐ3.
  4. **Sidebar Footer:** một hàng gồm trạng thái Bot (`#sidebar-bot-state`, chữ ngắn; mã tiến trình nằm trong chú thích khi rê chuột và ở trang Tài nguyên) và nút icon `Đăng xuất` (`#logout`). Lỗi đăng xuất hiện ở dòng dưới (`#logout-error`).
- **Nút Sáng/Tối (`#theme-toggle`):** nút icon ngoài cùng bên phải Topbar. Icon là giao diện **đang dùng** (mặt trời: sáng, mặt trăng: tối); chú thích và `aria-label` nói bấm sẽ chuyển sang giao diện nào. Dưới `768px` nút giữ nguyên góc khi trạng thái realtime xuống hàng, và giờ cập nhật ẩn khi đang `Realtime` để đầu trang còn một hàng.
- **Global Slim Alert Strip (`#expiry-banner`):** full-bleed sát dưới Topbar (`display: block`), link `Xem Key & cấu hình` luôn nối đuôi inline ngay sau text ở mọi viewport.
- **Dedicated Runs Filter Bar (`#filters`):** sub-toolbar riêng ngay dưới Topbar/Alert, chỉ hiện ở `#runs`.

---

## 9. Responsive Matrix (4 Bậc + Container Queries)

| Bậc thiết bị | Breakpoint | Sidebar | Master-Detail | Tài nguyên & Bảng |
|---|---|---|---|---|
| **Desktop / MBP 13"** | `>= 1200px` (`1200–1320px`: `216px`; `> 1320px`: `228px`) | Cố định + nút thu gọn (`body.sidebar-collapsed`) | Master `256–340px` + Flat Detail full phần còn lại | 5 KPI 1 hàng · 2 cột Key/Model · Bảng 5 cột |
| **iPad Landscape / Cửa sổ hẹp** | `1024px – 1199px` | Drawer kính nổi (`body.sidebar-open` + lớp phủ blur) | Master `256–340px` + Flat Detail full phần còn lại | 5 KPI 1 hàng · 2 cột Key/Model · Bảng 5 cột |
| **iPad Portrait / Narrow** | `768px – 1023px` | Drawer kính nổi | Master `232–286px` + Flat Detail (tự xếp dòng qua `@container`) | KPI tài nguyên và chi phí 2 cột · `AI & Provider` xếp dọc · Bảng 5 cột |
| **Phone** | `< 768px` | Drawer kính nổi | Chuyển 2 màn hình List ⇄ Detail (`100%` width) | Tiêu đề + nút `Làm mới` cùng hàng 1 · KPI tài nguyên 2 cột (thẻ lẻ full hàng) · Bảng lịch sử và tài khoản → Card rows (`display: block`) |

- **CSS Container Query (`container-type: inline-size; container-name: detail`):** đặt trên `.batch-detail`, `.detail`, `.agent-detail` — khi cột chi tiết `≤ 560px`, mỗi hàng tin nhắn tự chuyển sang layout 2 hàng (Hàng 1: Giờ + Trạng thái; Hàng 2: Người gửi + Nội dung full-width), ngăn lỗi badge đè chữ hoặc bóp text.
- **Bảng chi phí** cuộn ngang trong chính khung của bảng (`.costs-table-wrap`), không làm trang bị tràn ngang.
- **Cỡ chữ 150–200%:** sidebar tính theo `rem` (tối đa 22% cửa sổ) nên nhãn không bị cụt; tile tài nguyên giảm còn 2 hoặc 1 cột để tên và badge không đè nhau. Ở cỡ chữ thường các rule này không kích hoạt.
- Breakpoint là `Project decision`, không phải breakpoint chính thức của Apple.

---

## 10. Quy tắc component

| Component | Quy tắc |
|---|---|
| **Nút thường** `.action-btn` | Viên thuốc, `border: 0`, thân `--btn-bg` (trắng 36% light, 8,5% dark), mép `--rim-liquid`, `--shadow-liquid`. Rê chuột: `--btn-hover` (54%, 15%) + `--shadow-liquid-hover` nằm **dưới** chữ |
| **Nút toolbar, chip lọc, link ticket** `.icon-btn`, `.theme-btn`, `.chip`, `.gd2-ticket-btn` | Cùng công thức với nút thường. Chip đang bật: nền `--active-bg`, chữ `--accent`, viền sắc xanh `--active-border` |
| **Nút kích hoạt** `[data-operation="use"]` | Sắc xanh lá `--btn-ok-bg`, chữ `--btn-ok-fg`, `--shadow-liquid-ok` |
| **Nút cần chú ý** `[data-tone="warn"]` | Sắc cam `--btn-warn-bg`, chữ `--warn-fg`: đăng nhập đã hết hạn |
| **Nút chính** `.action-btn.secret-primary`, `.delivery-primary`, `.agent-primary`, nút đăng nhập, `#project-add` | Xanh kính `--btn-primary-grad`, chữ trắng, mép `--rim-primary`, quầng `--shadow-primary`. Mỗi vùng tối đa một nút chính. `+ Thêm dự án` là nút chính theo mockup được duyệt |
| **Nút nguy hiểm** `.delivery-danger`, `[data-operation="remove"]` | Thân kính nhạt `--btn-danger-bg`, chữ đỏ `--btn-danger-fg`. Rê chuột mới lên sắc đỏ `--btn-danger-hover`. Luôn đi qua bước xác nhận |
| **Focus** | Ô nhập: viền 1px `--ring` đạt ≥ 3:1, cộng quầng `--focus-halo` mờ 22–28% (Owner yêu cầu nhẹ hơn, 2026-12-25). Nút, chip và mục điều hướng không có viền, nên **chính viền kính `::after` đổi thành `--ring` đặc**, cùng quầng đó. Link, hàng và nút nền xanh giữ vòng `--ring` 2px cách mép 2px, chỉ hiện khi dùng bàn phím. Khi bật tăng tương phản, quầng thành màu đặc |
| **Icon điều hướng** | Luôn có màu `--accent`. Trạng thái đang chọn nằm ở pill, vạch và độ đậm chữ, không nằm ở màu icon |
| **Mục điều hướng, mục danh sách đang chọn** | Mặt kính `--glass-pill` + `--rim-liquid` + `--shadow-liquid` + vạch đánh dấu `--accent` ở mép trái. Hàng trải hết bề ngang (`.row`) dùng nền `--active-bg` + vạch trái |
| **Nhóm phân đoạn** `.costs-filter-group`, `.delivery-tabs` | Giếng lõm bo tròn, mục đang chọn là viên kính `--glass-pill` với `--rim-liquid` |
| **Tile tài nguyên** `.secret-tile` | `--glass-tile` + `--sheen-tile`, không viền, mép `--rim-liquid`, `--shadow-tile`. Là link nên có hover và nhấn |
| **Tile chi phí** `.cost-kpi` | Cùng mặt kính với tile tài nguyên, **không** có hover vì không bấm được |
| **Card trong pane** `.card`, `.journey-card`, `.agent-block`, `.costs-card` | `--glass-card` + hairline + `--rim`. Không đổ bóng |
| **Ô nhập chữ** `.field` | Giếng `--well-field`, viền `--control-border` ≥ 3:1, focus: viền 1px `--ring` + quầng mờ `--focus-halo` 3px sát viền. Ô tích và nút radio gốc dùng `accent-color: var(--ring)` |
| **Ô chọn, combobox, menu xổ** | Xem mục 10.1 |
| **Dialog, drawer, login** | Dialog và drawer `--glass-popover`, login `--glass-pane`; cùng `--blur-popover` + `--sheen-overlay` + `--rim-glass` + `--shadow-overlay`. Dialog phải có `background-color` thật để đo tương phản |
| **Pill trạng thái** `.badge`, `.batch-pill`, `.delivery-tag`, `.cost-pill` | Nền và viền theo `--*-bg`, `--*-bd`; chữ `--*-fg`; `--rim-pill`; luôn có chữ |
| **Card trạng thái** `.delivery-next` | Viền theo `--*-bd`, sắc `--*-bg` mờ dần từ mép trên. Chữ hoặc số đếm luôn nêu trạng thái |
| **Dự án** `.project-details` | Mỗi dòng có **Theo dõi** và **Chi tiết**. Ba cột giai đoạn rộng bằng nhau, xếp dọc trên điện thoại. Giai đoạn thiếu ghi **Chưa có cho dự án này**. Nhãn cảnh báo và trạng thái dùng cùng kiểu, cùng tâm dọc. Vùng bấm cảnh báo cao tối thiểu 44px. Mỗi lần chỉ mở một phần **Chi tiết** dưới đúng dòng. Mở đưa focus tới tiêu đề, đóng trả về nút. Khi có thay đổi chưa lưu, làm mới giữ nội dung và chuyển dự án phải hỏi trước. Xem kho mã, nhóm Telegram kèm ID, nhóm Ops, chế độ GĐ1, thông tin giao hàng nếu có, rồi đến các thao tác được phép. Với dự án chính, Chủ chọn riêng **Đổi nhóm Telegram** hoặc **Đổi kho GitHub**. Danh sách nhóm dùng hàng chọn có tên, ID và trạng thái. Quyền quyết định cho nhóm mới mặc định tắt. Cùng một hộp thoại hiển thị trước và sau, tác động, thời gian khởi động, mật khẩu và xác nhận kho công khai. **Quay về lựa chọn trước** cũng qua bước này. Tiến độ và kết quả nằm ngay tại trang Dự án. Khi nghe tất cả nhóm, có bước **Xác nhận phạm vi nhóm** riêng. |
| **Giao hàng theo dự án** `.project-delivery` | Trong **Chi tiết** của dự án có GĐ3, hiện **Chế độ cho ticket mới** và **Cảnh báo Admin**. Trên điện thoại hai phần xếp dọc. Nút đếm cảnh báo trên dòng mở thẳng tới tiêu đề cảnh báo. Số ticket dẫn tới đúng dự án. Phân biệt dữ liệu chưa đọc được, dữ liệu cũ và danh sách trống. |
| **Hàng nhập liệu** `.profiles-fields`, `.project-credentials` | Ô nhập, ô chọn và nút bên cạnh cao 44px, cùng mép trên và dưới. Gợi ý và lỗi nằm dưới hàng, liên kết bằng `aria-describedby`. Trên điện thoại các ô và nút xếp dọc, rộng hết hàng. |
| **Ảnh hưởng tới ticket khác** `.board-impact`, `.impact` | Bấm dòng trùng tệp để tới thẻ liên quan. Thẻ đích có viền tạm thời. Khi rê chuột hoặc dùng bàn phím, các thẻ liên quan có viền nét đứt. Bộ lọc giữ sáu cột. Thông tin cùng thư mục và thiếu dữ liệu chỉ hiện khi xem chi tiết. |
| **Đường nối** `.board-links` | Một lớp SVG không nhận thao tác. Mũi tên xuất phát từ thẻ cần hoàn tất trước. Nét đứt cho **Dự kiến**, nét liền cho đề xuất hoặc bản vá. Ngoài vùng cuộn, dùng số ticket và mũi tên lên hoặc xuống. Trên điện thoại chỉ dùng dòng chữ trên thẻ. |
| **Bảng ticket** `.board`, `.board-column`, `.board-card` · 2026-12-26 | Sáu cột lần lượt là **Cần bạn · Đã xác nhận · Đang phân tích và sửa · PR và triển khai · Xong · Đã hủy**. Cột dùng giếng `--well`, thẻ dùng `--glass-card` + `--rim`. Cột đầu có viền `--warn-bd` và sắc cảnh báo khi có thẻ. Mọi thẻ và hàng trong danh sách ticket xếp theo cùng thứ tự (`cardHead`): **số ticket, tên dự án, thời gian** · **nhãn trạng thái** trên một dòng riêng, không ngắt dòng · **tiêu đề** tối đa 3 dòng · chân thẻ có **bước** bên trái, **việc cần làm** bên phải. Nút **⋯** tròn, 32px, trên màn hình cảm ứng 44px; chỗ của nút luôn được giữ. Lý do khóa hủy nằm trong menu **⋯**. Tiêu đề nêu việc cần làm hoặc lỗi chính trong tối đa 64 ký tự, bỏ nhãn loại và lời trò chuyện. Mở chi tiết để đối chiếu tiêu đề gốc. Hàng chờ sửa mã nằm trong **Đã xác nhận** đến khi GĐ3 bắt đầu. **Xong** hiện 8 thẻ mới nhất và nút **Xem thêm**. **Đang hủy** chờ GitHub xác nhận rồi mới đổi thành **Đã hủy**. |
| **Dự án trên bảng** `#board-project` | Chọn **Tất cả** để xem chung, mỗi thẻ ghi tên dự án. Chọn một dự án để lọc bảng, danh sách và số đếm. Bảng và bộ chọn luôn có, kể cả khi GĐ3 chưa cấu hình. Dự án chỉ có GĐ2 ghi **Chỉ xem GĐ2. Dự án này không có GĐ3, duyệt hoặc hủy ticket.**, giữ sáu cột, ghi **Không áp dụng** ở cột ngoài phạm vi và mở tới cột có ticket trên màn hẹp. Trạng thái GĐ3 kèm tên dự án khi đang xem **Tất cả**. Ô chọn tận dụng chỗ trống để hiện đủ tên như `telegram-agent` trên một dòng. Giá trị quá dài vẫn có dòng tên đầy đủ bên dưới. Từ 768 đến 1599px, chữ **Dự án** trước ô chọn ẩn đi để thanh trên còn một hàng |
| **Cần bạn và Cần kiểm tra** `.board-warnings` | **Cần bạn** chỉ đếm ticket mà Owner quyết định hoặc trả lời được ngay. Lỗi chỉ xem được nằm ở dải **Cần kiểm tra**, có liên kết tới ticket. Xếp hàng, mở PR để xem, kiểm tra lại và hủy tùy chọn không làm tăng số này |
| **Nguồn dữ liệu của bảng** | Khi chưa tải hết, ghi **Đang hiện x/y** riêng từng nguồn. GĐ3 trả tối đa 200 ticket, đủ 200 thì nói giới hạn. Nguồn lỗi thì ghi tên nguồn, giờ đọc thành công gần nhất và nút **Thử lại**; giữ dữ liệu đã đọc, khóa thao tác cần dữ liệu đó. Phân biệt không có tiến trình, không tìm thấy ticket và lỗi đọc |
| **Trạng thái và thao tác** | Nhãn chính là trạng thái hiện tại của ticket; kết quả phiên GĐ2, GĐ3 nằm trong phần tiến trình. Menu, kéo thẻ, nút và biểu mẫu cùng dựa vào thao tác máy chủ cho phép. Nút bị khóa ghi lý do ngay cạnh. Thả vào cột có nhiều lựa chọn thì mở menu để chọn |
| **Chi tiết ticket** | Cùng khung trên ba tab cho mọi dự án. Nút quay lại, số và tiêu đề có liên kết GitHub ngay sau, rồi tên dự án. Trạng thái ở thẻ **Việc tiếp theo**, liên kết với tiêu đề cho trình đọc màn hình. Từ 1100px, nội dung bên trái và thẻ quyết định bám bên phải. Màn hẹp đặt thẻ trước. Trên điện thoại, khi cuộn qua thẻ thì có nút đưa về thẻ, nhường chỗ cho bàn phím. |
| **Việc tiếp theo** | Hiện câu hỏi, lựa chọn, ô trả lời và các thao tác tại chỗ, tối đa một nút chính. Sau khi ghi nhận, báo việc sắp tới và cho phép mở ticket kế tiếp cần bạn. Giữ nội dung đang gõ, focus, phần mở và vị trí cuộn khi cập nhật. Yêu cầu gốc, kết luận, đề xuất và ảnh đứng trước tệp và lịch sử. **Chi tiết kỹ thuật** ở cuối, mặc định đóng. Ghi model từ phiên thực chạy, lựa chọn dự kiến chỉ hiện khi chưa chạy. Giữ lỗi và lý do chờ ở ngoài. |
| **Tiến trình** `.gd2-panel`, `.gd2-stepper` | Bảy bước cố định cho một ticket. Đường nối tô đến bước hiện tại, ký hiệu riêng cho xong, chạy, chờ bạn, chờ hệ thống, lỗi, bỏ qua và chưa tới. Bước có nội dung là nút mở đúng phần. Tab hoặc phím mũi tên để xem chú thích, Escape để đóng. Chỉ chạy vệt sáng khi Agent đang làm và dữ liệu còn mới. Nhấn nhẹ một lần khi cần bạn, tô đoạn vừa xong khoảng 400ms. Dùng transform và opacity, tắt chuyển động khi ẩn tab hoặc giảm chuyển động. Ở trang lượt chỉ hiện các bước phân tích. Giữ bộ lọc, vòng đang mở và focus, chỉ ghi đã đăng lên GitHub khi có bằng chứng. |
| **Màu trạng thái** | Đang chạy: lam. Chờ hệ thống, gồm **Chờ hạn mức**: tím, không chuyển động. Cần quyết định: cam. Lỗi: đỏ. Thành công: xanh lá. Trung tính: xám |
| **Chọn nhiều thẻ** | Bật **Chọn nhiều** hoặc giữ Ctrl/Cmd và bấm thẻ. Bấm, Enter hay Space để chọn hoặc bỏ từng thẻ. Thẻ được chọn có dấu tích, viền và `aria-pressed`. Nút **Thao tác** và thẻ đang kéo hiện số lượng. Kéo từ bất kỳ thẻ đã chọn, trên cảm ứng giữ trước khi kéo. Chỉ cho chạy bước chung, có lựa chọn tương đương qua menu. Trong cùng hàng chờ, vạch ngang chỉ nơi chèn cả nhóm theo thứ tự sẵn có. Esc hủy lượt kéo, Esc tiếp theo hoặc **Bỏ chọn** thoát chế độ chọn. |
| **Cuộn và chuyển trạng thái** | Giữ các cột cùng hàng. Khi thiếu chỗ, chỉ bảng cuộn ngang và dừng theo cột. Trong khung hẹp, mỗi cột rộng 86%, danh sách thẻ cuộn dọc riêng. Dải nút phía trên ôm sát nội dung, cuộn ngang khi thiếu chỗ, có số lượng, đánh dấu cột hiện tại và hỗ trợ bàn phím. Giữ vị trí cuộn khi cập nhật. Nút `⋯` mở **Chuyển trạng thái**, ghi tên cột, thao tác và lý do khóa, tiếp đến là thứ tự hàng chờ. Trên điện thoại, menu là hộp thoại sát đáy màn hình với vùng chạm 44px. Escape hoặc chạm bên ngoài đóng và trả focus về nút. |
| **Kéo thẻ** `.board-ghost`, `.board-drop`, `.board-dock` | Pointer Events, không dùng thư viện. Thẻ đang kéo ở lớp trên cùng (`popover`), nghiêng 1,5 độ; chỗ cũ là ô nét đứt `--accent`. Cột nhận được phủ `.board-drop` nét đứt, nhãn dính ở đầu cột nói việc sẽ làm; `data-state="no"` nêu lý do; cột không có bước thì mờ 45%. Khi đích bị khuất, thanh `.board-dock` ở đáy chỉ hiện các đích thả được. Rê chuột sát mép để cuộn ngang. Trên màn hình cảm ứng, vuốt để cuộn, nhấn giữ mới kéo. Thẻ lướt tới chỗ mới 220ms; `prefers-reduced-motion` thì không có chuyển động. Mọi việc kéo được đều có trong nút `⋯` của thẻ. Vị trí đặt bằng CSSOM, không có `style=""` trong HTML |
| **Xác nhận** | Phiên đăng nhập đủ cho quyết định trên ticket và dừng khẩn cấp. Duyệt, từ chối, hủy, gộp hoặc gửi mở một hộp ghi dự án, ticket, đích và tác động đến trang khách hàng. Trả lời GĐ2 và phân tích lại ngay tại thẻ. Đổi chính sách dự án và tiếp tục sau dừng khẩn cấp vẫn hỏi mật khẩu mỗi lần. |
| **Dòng batch** `.batch-item` | Tên nhóm và giờ; câu đầu tối đa hai dòng; pill kết quả, số tin, nhãn dự án. Tiêu đề ngày `.batch-day`. Ô tìm và ba chip lọc phía trên chỉ lọc danh sách |
| **Cập nhật trực tiếp** | Tạm dừng được ở màn đang xem; hiện giờ dừng và chỉ đếm thay đổi khớp bộ lọc. Chuyển màn hoặc đổi phạm vi thì tải lại từ đầu |
| **Chi phí** | Chi phí batch chỉ gồm GĐ1. **Chi phí ticket liên quan** tách riêng từng giai đoạn sau, không cộng vào batch. Chỉ lọc giai đoạn dự án có; trong bảng nhiều dự án, giai đoạn không có ghi **Không áp dụng**. Thiếu bảng giá ghi **Chưa có giá** và số lượt thiếu; trung bình chỉ tính lượt có giá. Chưa đủ dữ liệu ghi **Tạm tính** và bỏ tỷ trọng. Đổi dự án, kỳ hoặc giai đoạn thì ẩn số cũ ngay; làm mới cùng phạm vi mà lỗi thì giữ số cũ với nhãn **Dữ liệu cũ** |
| **Nhãn dự án** `.proj-tag` | `inline-block`, một dòng, tên dài kết thúc bằng dấu `…` |
| **Bảng** | Đầu bảng là giếng lõm; ngăn hàng bằng hairline; hàng đang rê dùng `--hover` |
| **Giá model và gói tháng** | Trong **AI & Provider**, nút **Giá model** dẫn tới các lượt thiếu giá, đề xuất, bảng giá rồi gói tháng. Giá theo giờ Việt Nam, số thẳng cột, đầu bảng dính khi cuộn, nhãn một dòng. Từ 900px trở xuống bảng chuyển thành thẻ. Lịch sử và nguồn mở theo yêu cầu. Hộp thoại dùng `.delivery-confirm`, xác nhận ảnh hưởng trước khi ghi và luôn hỏi mật khẩu. |

**Người dùng.** Trong Tài nguyên & Cài đặt, Chủ xem một dòng cho mỗi người, nút Sửa và menu `⋯`.
Trên điện thoại, tên và thao tác ở hàng đầu, dự án và lần đăng nhập ở dưới. Hộp mời dùng
`.filter-dialog`, ô chọn vai trò theo mục 10.1 và ô tích quyền merge riêng cho từng dự án.
Liên kết mời chỉ hiện một lần trong ô chỉ đọc. Tên và vai trò trên thanh đầu mở hộp đổi mật khẩu.

### 10.1 Select và Combobox

Một họ duy nhất cho mọi chỗ "bấm để chọn". Không component nào được có kiểu riêng.

| Phần | `<select>` | Bộ chọn dự án | Bộ chọn model |
|---|---|---|---|
| Ô đóng | `.control > select` | `.switcher-trigger` | `.switcher-trigger.model-trigger` |
| Menu mở | `select::picker(select)` | `.switcher-popover` | `.switcher-popover.model-pop` |
| Mục | `option` | `.switcher-opt` | `.switcher-opt.model-option` |

**Ô đóng**

- `border: 0`, bo `--select-radius` (12px), thân `--select-fill`, mép `--rim-liquid`, bóng `--shadow-liquid`, chữ `--font-sans` cỡ `--t-sm`, cao tối thiểu 44px. Rê chuột: `--select-hover`.
- **Một mũi tên duy nhất:** nét 2px, rộng khoảng 10px, tâm cách mép phải 22px, màu `--fg-muted`. `::picker-icon` của trình duyệt bị ẩn trong `.control`, nên không bao giờ có hai mũi tên.
- Đang mở hoặc đang focus: viền kính đổi thành 1px `--ring` cộng quầng `--focus-halo` 3px. Cảnh báo: viền `--s-need`. Sai: viền 2px `--s-esc`. Đang khoá: nền phẳng `--muted`, không bóng, viền và mũi tên mờ một nửa.
- Giá trị dài kết thúc bằng dấu `…`; `app.js` ghi lại đủ giá trị ở dòng `.control-full` bên dưới.

**Menu mở**

- `border: 0`, bo `--menu-radius` (16px), padding `--menu-pad` (6px), cách ô `--menu-gap` (6px), cao tối đa `--menu-max` (20rem) rồi cuộn. Mép và bóng: `--menu-shadow`. Nền có `--sheen-overlay` và `--blur-popover`.
- Chỉ **độ đặc của nền** khác nhau, vì lý do kỹ thuật ở mục 2.2: menu của `<select>` dùng `--glass-popover`, hai menu nằm trong pane dùng `--glass-menu`.
- Mục: cao tối thiểu `--option-min` (36px, thành 44px trên điện thoại và màn cảm ứng), padding `--option-pad` (8px 12px), bo `--option-radius` (10px), cách nhau 2px. Rê chuột: viên xám `--option-hover`. Đang chọn: viên xanh `--option-selected`, chữ đậm 600 và dấu tích `--accent` ở cuối hàng.
- **Dấu tích nghĩa là "đang chọn".** Trong bộ chọn model, hàng mà phím mũi tên đang đứng có viên xám, chỉ hàng đang chọn có viên xanh và dấu tích.
- Tên nhóm (`optgroup`): chữ `--t-xs` đậm 600, màu `--fg-muted`, thẳng hàng với chữ của mục.
- Menu của `<select>` mở xuống dưới. Không đủ chỗ thì mở lên trên. Cả hai phía đều chật thì co lại và cuộn. Menu cách mép phải màn hình ít nhất 8px.

**Giữ nguyên hành vi gốc:** `appearance: base-select` chỉ đổi cách vẽ. ID, `value`, sự kiện `change`, bàn phím và trình đọc màn hình vẫn là của `<select>` gốc. Không thay `<select>` bằng danh sách tự viết. Ngoại lệ duy nhất là bộ chọn model, theo yêu cầu của Owner ngày 2026-12-25.

**Bộ chọn model** (`createModelPicker`)

- Dùng cho **mọi** ô chọn model, kể cả khi chỉ có một vendor. Không làm ô chọn model kiểu khác. Thứ tự trong menu: ô tìm ở trên, cột biểu tượng vendor bên trái, danh sách bên phải, thanh trượt mức suy luận và nút **Xong** ở dưới cùng. Chiều cao cố định để không gì nhảy dưới con trỏ.
- Ô đóng hiện biểu tượng vendor, tên model, rồi vendor và mức. Dấu tích ở danh sách nghĩa là "đang chọn", như cả họ.
- Tìm theo tên model hoặc vendor, không phân biệt dấu. Tìm kiếm luôn quét mọi vendor. Danh sách vẽ tối đa 100 model và ghi rõ tổng số.
- Thanh trượt chỉ có các mức model hỗ trợ và ẩn khi chỉ có một mức. Model đã mất vẫn hiện tên, kèm "(không khả dụng)", và không lưu được.
- Luồng nhận ID tùy chỉnh thì gõ thẳng vào ô tìm: hàng **Dùng ID “…”** hiện khi ID hợp lệ.
- Từ 768px, menu rộng 30rem; ô bên phải mở sang trái. Dưới 768px, menu rộng bằng ô.
- Bàn phím: mũi tên để đi, Enter để chọn, Escape để đóng và trả focus về ô. Trên màn cảm ứng, ô tìm không tự nhận focus để bàn phím không che danh sách.
- Biểu tượng là SVG nằm sẵn trong `index.html` (`#vendor-icons`), một màu theo chữ, lấy từ `@lobehub/icons-static-svg` 1.107.0, giấy phép MIT. Vendor không có biểu tượng thì hiện chữ cái đầu.

### 10.2 Bảng model

Mọi model của bot và Agent nằm trong một bảng (`#models-board`, `createModelUnit`). Mỗi việc là một hàng, mỗi hàng hai ô chọn. Thêm việc mới thì thêm một hàng, không thêm thẻ hay form riêng.

- **Hàng:** tên việc, giai đoạn, một câu mô tả ở bên trái; hai ô chọn ở bên phải; dưới là kết quả, **Chạy thử** và **Quay về lần lưu trước**. Dưới 1024px, mô tả nằm trên hai ô. Dưới 768px, hai ô xếp dọc.
- **Thay đổi chưa lưu:** hàng có vạch `--accent` ở mép trái, ô đã đổi ghi "Đang dùng: …". Không đổi gì thì không có dấu hiệu nào.
- **Thanh lưu** (`.models-bar`): dính đáy, chỉ hiện khi có thay đổi, đang chạy hoặc vừa xong. Ghi số thay đổi, và lý do khi chưa lưu được. Thông báo thành công tự ẩn sau 8 giây.
- **Hộp xác nhận** (`#models-confirm`): liệt kê từng thay đổi "cũ → mới", một ô mật khẩu cho tất cả. Sai mật khẩu thì hộp và lựa chọn còn nguyên. GĐ1 thử trước rồi lưu. GĐ2, GĐ3 lưu trước rồi thử model vừa chọn; thử lỗi thì nói rõ lựa chọn đã lưu vẫn có hiệu lực. Quay về cấu hình cũ thì nêu dự án đổi phạm vi và ô dự phòng sẽ mất.
- **Lưu lần lượt từng hàng.** Hàng hỏng giữ lựa chọn và nêu lý do tại chỗ, hàng khác vẫn lưu. Nếu phải dừng, phân biệt nhóm lỗi, nhóm chưa rõ kết quả và nhóm chưa gửi. Nhóm chưa đọc được thì khóa gửi và cho thử lại.
- **Chạy thử:** hộp liệt kê việc, ô, model và mức suy luận, nhắc việc dùng hạn mức. GĐ2, GĐ3 cần mật khẩu. Vừa thử xong thì nút đếm ngược số giây còn chờ theo máy chủ.
- Lựa chọn chưa lưu còn nguyên khi bấm **Làm mới** hoặc sang trang khác. Mật khẩu thì không được giữ. Đăng xuất hoặc tải lại trang thì bỏ cả hai.

---

## 11. Bất biến bảo mật & test

- **Zero-Build & Strict CSP:** chỉ 3 file tĩnh trong `listener/src/tg_triage/admin_static/` (`index.html`, `app.css`, `app.js`); không inline `<style>` / `style=""` / `<script>` / `on*` / URL `http(s)://` / `innerHTML` / `<textarea>` trong HTML.
- Giữ selector `.action-btn.secret-primary {` (không dùng bare `.secret-primary {`).
- Giữ `#secret-panel` `position: static` inline trong card.
- Giữ nguyên mọi ID, nhãn và hành vi `@container detail (max-width: 560px)`.

---

## 12. Quy trình thay đổi

1. Sửa [tokens.css](tokens.css), rồi cập nhật bảng ở mục 2, 3 và 10 nếu giá trị hoặc quy tắc đổi.
2. Chép nguyên khối từ `TOKENS START` đến `TOKENS END` sang đầu `app.css`. Hai khối phải **giống nhau từng ký tự**. Không chỉnh giá trị token riêng trong `app.css`.
3. Sửa component trong `app.css`, chỉ gọi token. Không viết thẳng mã màu mới vào component.
4. Cập nhật SHA-256 của file đã đổi trong `Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md`, rồi chạy `python scripts/check-telegram-triage-policy.py` cho đến khi `PASS`.
5. Chạy `listener/tests/test_admin_static.py`, cả phần cần trình duyệt (`TG_TRIAGE_TEST_HEADLESS`).
6. Mở trang thật ở 375, 768, 1024 và 1440px, Light và Dark: không tràn ngang, không lỗi console, chữ đọc được.

---

## 13. Giả định còn mở

- `Assumption`: giá trị màu hệ thống ở mục 3 lấy theo yêu cầu của bản nâng cấp này, chưa đối chiếu lại với trang Apple HIG hiện hành.
- `Assumption`: người dùng Admin chạy trình duyệt evergreen có `:has()`, container query và `dvh` (đã là yêu cầu từ v2.0.0).
- `Assumption`: các điểm của macOS 27 ở mục 2.5 lấy từ trang giới thiệu của Apple và báo công nghệ, chưa so trên máy Mac thật.
- Trên card gần trắng ở light, nút thường và ô chọn chỉ tách khỏi nền nhờ mép sáng và bóng nhạt, đúng như mockup được duyệt. Chữ nút luôn đạt mục 3; mép nút không đạt 3:1 và WCAG không bắt buộc khi nút đã có chữ.
- Nút xác nhận trong hộp GĐ3 luôn là nút chính màu xanh, kể cả khi thao tác nguy hiểm như `Dừng ngay`. Muốn đổi sang đỏ thì `app.js` phải gắn class theo loại thao tác.
- Bản Chromium 158 và Edge 159 đã vẽ menu kính cho `<select>`. `Assumption`: Safari 27.2 cũng vậy; bản WebKit 27.2 trên Windows vẽ đúng hình dạng nhưng không vẽ blur ở bất kỳ đâu, nên chưa kết luận được cho máy Mac.
- Chưa kiểm trên Safari iOS thật và chưa thử với VoiceOver. Hai mục này cần thiết bị thật trước khi coi là đạt.
