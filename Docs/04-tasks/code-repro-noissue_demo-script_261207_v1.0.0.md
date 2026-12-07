# Kịch bản demo: Bot tái hiện bug bằng source code Nexora

**noissue · v1.0.0 · 07/12/2026 · Người trình bày: Owner · Thời lượng gợi ý 12–15 phút**

Runbook kỹ thuật: [demo deploy](code-repro-noissue_demo-deploy-runbook_261206_v1.0.0.md). Đường demo chính là **router** sau khi bước A6 có kết quả trên `gw-01`. **Owner chốt 07/12 08:45: demo bằng Luồng A; S4 + App Server deploy SAU demo.** Phần App Server và trang tài khoản Codex trình bày bằng ảnh chụp từ code thật đã review (§4), nói rõ "đã review xong, deploy sau buổi demo".

> **Tổng duyệt 07/12 09:02–09:03 trên gw-01 (bản đang chạy, chưa có App Server, `code_repro.enabled = true`, router `cx/gpt-6.1-sol`, `board.enabled = false`):** tin mẫu #1 (Thẻ quà tặng) ⇒ 8 lượt `router role=repro outcome=ok` (2,4–8,6 s/lượt) ⇒ bot báo group xử lý 09:03 và tạo ticket https://github.com/personalprojectjob/telegram-agent/issues/221. Board tắt ⇒ khi demo bỏ ý Status Todo/Define.

## 0. Chuẩn bị (trước giờ demo 30 phút)

| Việc | Kiểm |
|---|---|
| Bot chạy | `systemctl is-active tg-triage` = `active`; journal 30 phút gần nhất không có `Traceback` |
| Transport đang dùng | `check-config` → `code_repro.transport` đúng đường định demo |
| Đường lùi sẵn | Tab trình duyệt mở sẵn issue và ảnh Evidence từ lượt tổng duyệt A6 |
| Tin mẫu | Copy sẵn 2 tin ở §2 vào ghi chú, chọn tin đã ra "Khớp code" khi tổng duyệt |
| Màn hình chia | Trái: Telegram (group nguồn QA + group xử lý). Phải: GitHub repo ticket (tab Issues, lọc mới nhất) |
| Gửi trước 1 ca dự phòng | 15 phút trước demo gửi tin mẫu #2 → có sẵn một issue mới để mở nếu ca trực tiếp chậm |

## 1. Mở đầu — vấn đề (1 phút)

- Bug báo trong Telegram thường chỉ là một câu mô tả. Dev phải tự tìm màn hình, module, đoạn code liên quan trước khi bắt tay sửa.
- Bot hiện tại đã tự tạo ticket từ chat. Phần mới: **trước khi tạo ticket, bot tự đọc source code Nexora** (chỉ đọc), chỉ ra luồng code, nguyên nhân khả dĩ và chỗ cần sửa, rồi gắn vào ticket dưới dạng **Evidence**.

## 2. Demo trực tiếp (5–6 phút)

**Tin mẫu** (chọn tin đã ra "Khớp code" khi tổng duyệt; nội dung giả lập, không dữ liệu khách thật):

1. *Webapp POS — Thẻ quà tặng*: "Trên Webapp, mục POS > Thẻ quà tặng: bán thẻ 50$ cho khách xong, số dư thẻ vẫn hiện 0$, phải tải lại trang mới thấy 50$. Mong đợi: số dư cập nhật ngay sau khi bán."
2. *Webapp POS — Bảng lượt*: "Webapp POS > Bảng lượt phục vụ: thợ vừa chấm công vào không hiện trong bảng lượt cho tới khi F5. Mong đợi: thợ xuất hiện ngay khi chấm công."

**Thao tác và lời dẫn:**

| Bước | Làm | Nói |
|---|---|---|
| 1 | Gửi tin mẫu vào group nguồn QA | "Đây là cách một bạn QA hay merchant support báo bug." |
| 2 | Chỉ reaction của bot ở group nguồn | "Group nguồn chỉ nhận reaction, không bị bot spam chữ." |
| 3 | Chuyển sang group xử lý | "Mọi trao đổi của bot nằm ở group xử lý." |
| 4 | Trong lúc chờ (thường 1–2 phút) | Nói §3 "Bên trong bot làm gì" |
| 5 | Mở issue mới trên GitHub | Đi qua mục Evidence (§2.1) |

### 2.1 Đọc mục Evidence trên issue

- **Nền tảng + module đã chọn** (Webapp/App/BE, 1–3 module trong danh mục 223 module Nexora) và lý do chọn.
- **Kết luận + độ tin cậy**: Khớp code / Đã định vị / Cần thêm thông tin / Không tìm thấy.
- **Luồng code**: các điểm `file:dòng` bot đã đọc để đi từ màn hình tới logic.
- **Nguyên nhân khả dĩ** và **chỗ cần sửa** — gợi ý cho dev, không phải bản vá.
- **Commit đã ghim**: bot đọc đúng phiên bản code tại commit SHA ghi trong Evidence, nên dev mở đúng chỗ.
- Ticket **không chứa trích đoạn code** (code Nexora không bị dán lên GitHub); chỉ có đường dẫn và mô tả.
- Status trên board: "Khớp code"/"Đã định vị" tin cậy từ Trung bình ⇒ **Todo**; còn lại ⇒ **Define** (nếu board đang bật).

## 3. Bên trong bot làm gì (2–3 phút, nói trong lúc chờ)

1. Bộ lọc + rules quyết định tin có phải việc cần ticket không (rules đã ACTIVE từ 11/2026).
2. Nếu là bug/task: bot lấy danh mục module + tri thức qua **Knowledge MCP**, chọn module.
3. Model gọi các **tool chỉ đọc** do bot thực thi (tìm module, đọc file, tìm code, lịch sử commit) trên bản code Nexora đã đồng bộ và ghim SHA. Model không tự chạy lệnh, không ghi gì.
4. Kết luận của model bị **kiểm hai lần** với bằng chứng thật đã đọc; chỗ nào không có bằng chứng là bị loại.
5. Mới tạo ticket (đặt chỗ trước khi gọi GitHub, không tạo trùng khi khởi động lại).

## 4. Bảo mật & vận hành (1–2 phút) — App Server + UI đổi tài khoản: đã xong và review, deploy sau demo

Ảnh để chiếu (chụp từ code thật, trùng byte với ảnh thiết kế đã duyệt): `D:\Listener\evidence\T-261206-s4-codex-auth\prompts\02-fe-code\` — mở theo thứ tự `…actual--chua-cau-hinh--desktop.png` → `…actual--da-cau-hinh--desktop.png` → `…actual--doi-thanh-cong--desktop.png`.

- **Codex App Server** chạy dưới user riêng; một **relay** ép cấu hình phía server: chỉ 4 lệnh, sandbox chỉ đọc, tắt mọi tool có sẵn (shell, web search…). Kể cả bot bị chiếm cũng không bật lại được shell hay lấy được token.
- Chỉ bot vào được socket (group riêng); admin web và tiến trình đồng bộ code không vào được.
- **Đổi tài khoản OAuth trên UI admin** (nếu S4 đã lên): dán `auth.json` → verify với OpenAI → đổi; có bản trước để quay về; mọi lần đổi có audit + báo group ops; token không bao giờ hiện trên UI/log.
- Dữ liệu gửi tới OpenAI được ghi rõ trong Business DOCS (TG-30/TG-34): tin của ca (đã che email/số điện thoại), ticket, subject commit, code đã đọc, ảnh (chỉ khi bật đồng ý ảnh).
- Chất lượng: 3.283 test tự động; review bảo mật độc lập 3 lượt (lượt đầu bắt lỗ credential qua socket, đã sửa bằng relay + group riêng, hai lượt sau APPROVED).

## 5. Tiếp theo (1 phút)

- Chạy dài hạn 2 tuần, đo: tỉ lệ ticket có Evidence, tỉ lệ "Khớp code", thời gian từ tin tới ticket, dev chấm Evidence.
- Chuyển sang board NEXORA Touch (#51) khi đạt.
- Giai đoạn 2: tự tái hiện trên app chạy thật bằng tài khoản test và chụp evidence.

## 6. Đường lùi khi demo

| Hiện tượng | Làm ngay | Câu nói |
|---|---|---|
| Sau 3 phút chưa có issue | Mở issue dự phòng gửi 15 phút trước (§0) | "Ca này đang chạy, đây là một ca cùng loại vừa chạy lúc nãy." |
| Bot hỏi lại "Cần thêm thông tin" | Trả lời trong group xử lý bằng chi tiết còn thiếu | "Thiếu dữ kiện thì bot hỏi lại thay vì đoán — đúng thiết kế." |
| Evidence "Chưa tái hiện được" / Define | Vẫn mở issue, chỉ mục Evidence + Status Define | "Bot không bịa: không đủ bằng chứng thì để dev Define." |
| Bị hỏi "App Server chạy chưa?" | Chiếu ảnh §4 | "Code và review bảo mật đã xong; deploy ngay sau buổi này theo runbook, có smoke trên máy thật trước." |
| Bot không phản hồi | Mở ảnh chụp và issue từ lượt tổng duyệt | Chuyển sang §3–§5, xử lý sau buổi demo |

Không chạy lệnh sửa máy chạy (restart, đổi config) trong lúc trình bày trừ khi đã tập trước; rollback theo runbook sau buổi demo.

## Changelog

| Version | Date | Time | Author | Description |
|---|---|---|---|---|
| v1.0.0 | 2026-12-07 | 00:30 | Claude (harness AlexChu) | Kịch bản demo + đường lùi |
