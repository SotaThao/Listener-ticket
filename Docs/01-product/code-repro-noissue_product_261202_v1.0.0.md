# Bot tái hiện ticket bằng source code Nexora

**noissue · v1.0.0 · 02/12/2026 · Owner AlexChu · Trạng thái: Owner đã chốt §8 ngày 02/12/2026, chờ duyệt bản doc**

Tài liệu này mô tả phần người dùng nhìn thấy khi bot tự tái hiện một ticket bằng source code. Phần kỹ thuật (tool mới, hàng đợi chạy nền, quyền đọc repo, cập nhật `master`) sẽ viết trong Engineering Doc sau khi Owner chốt §8.

- Master Doc: [tái hiện bằng source code](../00-master/code-repro-noissue_master_261202_v1.0.0.md) (thuộc [Overview Telegram triage](../00-master/telegram-triage-noissue_overview_261027_v1.0.0.md))
- Business Doc: [telegram-triage business](telegram-triage-noissue_business_261015_v1.0.0.md)
- Cơ chế tool hiện có: [recent-ticket-context-3018 engineering](../02-engineering/recent-ticket-context-3018_engineering_261123_v1.0.0.md)

## 1. Persona

| Vai | Ai | Cần gì |
|---|---|---|
| **Chính: Dev Nexora (FE/BE)** | Người được giao ticket bug hoặc task | Mở ticket là thấy ngay luồng code liên quan, file và dòng cụ thể, nguyên nhân khả dĩ. Không phải đọc lại cả đoạn chat và tự lần code từ đầu. |
| **Phụ: PM / QA** | Người phân loại và theo dõi ticket | Biết ticket đã được kiểm trên code chưa, kết luận và độ tin cậy ra sao, còn thiếu thông tin gì để hỏi lại người báo. |
| **Phụ: Owner** | Người vận hành bot | Biết bot đã đọc code ở commit `master` nào, tốn bao nhiêu lượt gọi model, và tắt được tính năng khi cần. |

## 2. Tình huống

| | Mô tả |
|---|---|
| **Hiện tại** | Bot đọc tin Telegram và tạo ticket bug, task hoặc feedback. Nội dung ticket chỉ có những gì người báo nói trong chat. Bot không đọc source code. Dev nhận ticket phải tự đọc chat, tự đoán màn hình và API liên quan, rồi tự lần code FE/BE. Ticket thiếu thông tin thường bị hỏi lại sau vài giờ. |
| **Mong muốn** | Khi assistant phân loại tin là **bug** hoặc **task**, bot cập nhật `master` của hai repo Nexora (FE và BE) đã clone trên gw-01, rồi dùng tool chỉ-đọc (get_tool) để lần theo code **trước khi tạo ticket**. Ticket được tạo với đầy đủ thông tin, gồm luôn mục **Evidence** trong body: kết luận, luồng FE → API → BE, vị trí code `owner/repo@commit path:dòng`, nguyên nhân khả dĩ hoặc vùng cần sửa, độ tin cậy, và những gì còn thiếu. Khi có tin bổ sung cho ticket đã tạo, bot tái hiện lại và thêm **comment** Evidence cập nhật. |
| **Tác động** | Dev bắt đầu từ đúng chỗ trong code thay vì từ đoạn chat. Ticket thiếu thông tin được phát hiện sớm. Mọi kết luận đều ghi rõ commit `master` đã đọc nên kiểm lại được. Đây là nền cho GĐ2: chạy app thật để tái hiện. |

## 3. Phân tích

- **Tái hiện ở GĐ1 là lần theo code, không chạy app** (Owner chốt 02/12/2026). Kết luận là "khả năng cao", không phải "đã tái hiện bằng chạy thật". Comment phải ghi rõ giới hạn này để không ai hiểu nhầm.
- **Code lấy từ nhánh gốc, đồng bộ theo lịch.** Theo quyết định Owner O12 (03/12/2026), code được đồng bộ **8 tiếng một lần** bằng lịch chạy nền, không cập nhật trước mỗi lần tái hiện, để giảm số lần gọi GitHub. Bot đọc commit đã có và mục Evidence ghi commit cùng **thời điểm đồng bộ gần nhất**; code có thể cũ hơn `master` tối đa khoảng 8 tiếng. Lần đồng bộ gần nhất lỗi hoặc quá cũ thì Evidence ghi cảnh báo "code có thể cũ". Nhánh gốc gồm:
  - BE `vlink-nexora`: `master`.
  - FE `vlink-nexora-fe` có **hai nhánh gốc**: `master` là **Webapp** (chạy trên trình duyệt), `app-master` là **App** mobile iOS/Android (Capacitor). Hai nhánh dùng chung phần lớn code nhưng lệch nhau hàng trăm commit: App có thêm lớp native (thông báo đẩy, cập nhật app, camera), Webapp có tính năng mới chưa sang App.
- **Chọn đúng nền tảng FE.** Assistant xác định case xảy ra trên App hay Webapp từ nội dung chat (ví dụ "trên app", "iPhone", "Android", "trên web", "trình duyệt"). Nếu chưa rõ, bot đọc cả hai nhánh và ghi khác biệt nếu có. Mục Evidence luôn ghi nền tảng và nhánh đã đọc.
- **Repo có file nhạy cảm.** Cả hai repo đều có file `.env.*` được commit (ví dụ `frontend/.env.production`). Tool đọc code phải chặn các file này và mọi chuỗi trông giống secret, không bao giờ đưa vào prompt hay comment.
- **Repo ticket và repo code: tạm tách, hướng tới chung.** Code ở `vlink-group/vlink-nexora` (BE, chủ yếu C#) và `vlink-group/vlink-nexora-fe` (FE, React/TS). Trong giai đoạn test, ticket vẫn được tạo ở repo ticket riêng của bot. Đích cuối là ticket nằm chung repo với code Nexora. Vì vậy repo ticket và danh sách repo code phải là cấu hình riêng, đổi được mà không sửa code. Vị trí code luôn ghi đầy đủ `owner/repo@commit path:dòng` để đọc đúng ở cả hai giai đoạn. Giới hạn trích dẫn (§8 câu 2) áp dụng cho cả hai giai đoạn.
- **Tái hiện nằm trước bước tạo ticket** (Owner chốt 02/12/2026). Ticket bug/task chỉ được tạo sau khi tái hiện xong, nên ticket và tin báo trong nhóm Telegram sẽ đến chậm hơn hiện nay, có thể vài phút. Mỗi lần có thể cần vài chục lượt đọc code. Việc tái hiện chạy lần lượt từng case trên một hàng riêng, không được chặn việc đọc tin và phân loại các case khác. Owner chọn không giới hạn ngân sách (§8 câu 4), nên chi phí model cần theo dõi qua nhật ký.
- **Lỗi tái hiện không được làm mất ticket.** Nếu tái hiện lỗi do model, repo hay hạ tầng, bot vẫn tạo ticket như hiện nay, kèm một dòng "Chưa tái hiện được trên code" trong mục Evidence.
- **Tin bổ sung dùng comment.** Sau khi ticket đã tạo, bot không sửa lại mục Evidence trong body. Mỗi lần có tin bổ sung được gắn vào ticket, bot tái hiện lại và thêm một comment Evidence mới, chỉ khi kết quả có điểm mới so với lần trước.
- **Tìm theo module, không tìm cả repo** (Owner chốt 02/12/2026). Hai repo có khoảng 6.900 (BE) và 4.000 (FE) file. Bot dùng một **danh mục module** của Nexora: mỗi module là một tính năng (ví dụ POS, tip, đặt lịch, TaxIQ), có tên tiếng Việt, từ khoá người dùng hay gõ, đường dẫn code FE và BE, route màn hình và API. Assistant chọn 1–3 module khớp với case trước, rồi chỉ tìm code trong đường dẫn của các module đó. Chỉ khi không khớp module nào, hoặc đã tìm trong module mà không thấy, mới mở rộng ra cả repo, và mục Evidence ghi rõ điều này. Danh mục được khảo sát từ `master` và phải cập nhật khi Nexora thêm tính năng. Bản khảo sát đầu: [danh mục module Nexora](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md), gồm 70 module BE, 76 module FE Webapp và 77 module FE App, nối với nhau qua API.
- **Chỉ đọc.** Bot không sửa code, không tạo branch hay PR, không chạy lệnh build hay test trong GĐ1.

## 4. Giải pháp

### 4.1 Mục tiêu và phạm vi

| Trong phạm vi (GĐ1) | Ngoài phạm vi |
|---|---|
| Chạy khi assistant kết luận **bug** hoặc **task**, trước khi tạo ticket | Ticket feedback; ticket tạo tay ngoài bot |
| Cập nhật nhánh gốc trên gw-01 trước mỗi lần chạy: BE `master`, FE `master` (Webapp) và `app-master` (App) | Đọc branch tính năng, PR đang mở |
| Tool chỉ-đọc: tìm code, đọc file theo khoảng dòng, liệt kê thư mục, xem lịch sử commit của file | Chạy app, chạy test, gọi API thật (để GĐ2) |
| Danh mục module Nexora (FE + BE) và tool tra module; mục Evidence ghi module đã chọn | Tự động sinh lại danh mục khi Nexora đổi code (làm tay ở GĐ1) |
| Mục **Evidence** tiếng Việt nằm trong body ticket ngay khi tạo | Sửa lại mục Evidence trong body sau khi tạo |
| Tin bổ sung cho ticket đã tạo: tái hiện lại, thêm **comment** Evidence khi có điểm mới, không bao giờ trùng | Đổi assignee, chuyển Status khác ngoài Define → Todo |
| Đặt **Status** trên Project board: Todo khi tái hiện được, Define khi không (§4.3) | |
| Ghi commit SHA, số lượt gọi tool, thời gian chạy vào nhật ký của bot | Sửa code, mở PR |
| Bật/tắt bằng config | Giao diện Admin để xem hoặc chạy lại (có thể làm sau) |

**GĐ2 (định hướng, chưa thiết kế):** chạy app thật với tài khoản test được cấp qua `.env` riêng để tái hiện bằng thao tác. Kết quả sẽ thêm ảnh, log, request/response vào mục Evidence.

### 4.2 Kết luận trong mục Evidence

| Kết luận | Khi nào |
|---|---|
| **Khớp code** (bug) | Tìm được luồng code giải thích đúng hiện tượng người báo mô tả |
| **Đã định vị** (task) | Tìm được vùng code cần sửa hoặc thêm cho yêu cầu |
| **Chưa đủ thông tin** | Ticket thiếu màn hình, bước, dữ liệu… để lần code. Liệt kê câu hỏi cần hỏi lại |
| **Không tìm thấy** | Đã tìm đủ các hướng hợp lý mà không thấy code liên quan. Ghi đã tìm những gì |
| **Chưa tái hiện được** | Lỗi hạ tầng (model, repo, cập nhật `master`). Ticket mới vẫn được tạo, mục Evidence chỉ ghi một dòng này. Với tin bổ sung thì không comment, chỉ ghi nhật ký |

### 4.3 Status trên Project board (Owner chốt 02/12/2026)

Sau khi tạo ticket bug/task, bot thêm ticket vào Project board đã cấu hình và đặt field **Status** theo kết luận. Board đích là **NEXORA Touch** (`vlink-group` project #51), nhưng chạy trên board thử nghiệm trước (xem cuối mục này).

| Kết luận | Độ tin cậy | Status |
|---|---|---|
| Khớp code / Đã định vị | Trung bình hoặc Cao | **Todo**: đã có Evidence, dev vào việc được |
| Khớp code / Đã định vị | Thấp | **Define**: cần làm rõ thêm |
| Chưa đủ thông tin, Không tìm thấy, Chưa tái hiện được | Bất kỳ | **Define** |

- **Khi bug/task chưa đủ điều kiện vào Todo**, bot đặt Status = Define. Luồng dùng bộ quy tắc hiện đã tạo bug/task mà không gắn nhãn `needs-human`. Ticket feedback giữ cách làm hiện nay.
- **Khi có tin bổ sung:** nếu lần tái hiện mới đạt mức Todo và ticket **vẫn đang ở Define**, bot chuyển sang Todo và nêu trong comment Evidence. Bot không bao giờ chuyển ngược về Define và không đụng tới ticket đã được người chuyển sang trạng thái khác (Confirmed, In Progress…).
- **Không đặt được Status** (lỗi quyền hoặc API): ticket vẫn được tạo và giữ nguyên Evidence; bot ghi nhật ký để Owner đặt tay, không thử lại mù.
- Project board, tên field và hai giá trị Status là cấu hình, đổi được khi chuyển repo ticket.
- **Thử trên board thử nghiệm trước** (Owner chốt 02/12/2026):
  1. **Giai đoạn test:** ticket ở repo thử nghiệm `PersonalProjectJob/telegram-agent` được thêm vào board thử nghiệm [**Telegram Agent – thử nghiệm**](https://github.com/users/SotaThao/projects/1) (tài khoản `SotaThao`, project #1, private, tạo ngày 02/12/2026).
     - Field Status có đủ 14 giá trị cùng màu như NEXORA Touch, gồm `Define` và `Todo`.
     - Board không "nối" (link) được với repo, vì GitHub chỉ cho nối repo cùng chủ sở hữu. Tuy vậy, ticket của repo vẫn thêm được vào board dưới dạng item, vì `SotaThao` có quyền ghi trên repo.
     - Token bot dùng để đặt Status phải có quyền `project` trên board của `SotaThao`.
     - Board **Job360** của `PersonalProjectJob` không dùng.
  2. **Chuyển sang NEXORA Touch (#51):** chỉ khi Owner GO sau khi chạy ổn trên board thử nghiệm. Chỉ đổi cấu hình (board, field, giá trị), không đổi code. Thường làm cùng lúc chuyển repo ticket về chung repo với code.

### 4.4 Chỉ số thành công

- **≥ 90%** ticket bug/task mới có mục Evidence với kết luận thật (không phải "Chưa tái hiện được").
- **≥ 70%** kết luận "Khớp code" hoặc "Đã định vị" được dev đánh giá là trỏ đúng chỗ, đo qua reaction 👍/👎 trên ticket hoặc comment trong 2 tuần đầu.
- Thời gian từ lúc phân loại xong tới lúc tạo ticket được ghi nhật ký cho mọi case, để Owner theo dõi độ trễ.
- **0** giá trị trong file `.env*` hoặc chuỗi giống secret xuất hiện trong prompt, ticket, comment hay nhật ký.
- **0** ticket bị mất vì tái hiện lỗi; **0** comment Evidence trùng cho cùng một lần bổ sung.

## 5. Luồng người dùng

```mermaid
flowchart TD
    A["Assistant phân loại case từ chat Telegram"] --> B{"Kết quả phân loại?"}
    B -->|Feedback| Z["Tạo ticket như hiện nay, không tái hiện"]
    B -->|Bug hoặc Task| C["Xếp case vào hàng tái hiện"]
    C --> D{"Tính năng đang bật?"}
    D -->|Không| Y["Tạo ticket như hiện nay"]
    D -->|Có| E["Service sync cập nhật BE master, FE master và FE app-master"]
    E --> F{"Cập nhật được?"}
    F -->|Có| G["Ghi commit SHA mới"]
    F -->|Không| H["Dùng commit đang có, đánh dấu code có thể cũ"]
    G --> I["Assistant đọc case và chat gốc"]
    H --> I
    I --> M1{"Khớp module trong danh mục?"}
    M1 -->|Có| M2["Chọn 1 đến 3 module, giới hạn tìm trong đường dẫn của module"]
    M1 -->|Không| M3["Tìm trong cả repo, ghi rõ trong Evidence"]
    M2 --> J["Gọi tool tìm code, đọc file, xem lịch sử"]
    M3 --> J
    J --> K{"Đủ bằng chứng để kết luận?"}
    K -->|Chưa| J
    K -->|Rồi| L["Soạn mục Evidence: kết luận, luồng, vị trí code"]
    J -->|Lỗi model hoặc hạ tầng| X["Mục Evidence ghi Chưa tái hiện được trên code"]
    L --> T["Tạo ticket với đầy đủ thông tin và mục Evidence"]
    X --> T
    T --> ST{"Khớp code hoặc Đã định vị, tin cậy từ Trung bình?"}
    ST -->|Có| ST1["Status trên Project board: Todo"]
    ST -->|Không| ST2["Status trên Project board: Define"]
    T --> U["Báo nhóm Telegram như hiện nay"]
    U --> V{"Có tin bổ sung gắn vào ticket?"}
    V -->|Không| W["Kết thúc"]
    V -->|Có| R["Tái hiện lại với thông tin mới"]
    R --> S{"Kết quả có điểm mới?"}
    S -->|Có| Q["Thêm comment Evidence cập nhật"]
    S -->|Không hoặc lỗi| P["Không comment, ghi nhật ký"]
```

## 6. Wireframe

Tính năng không có màn hình mới. "Giao diện" là mục Evidence trong body ticket GitHub và các comment cập nhật, hiển thị như nhau trên mọi thiết bị.

### 6.1 Mục Evidence trong body ticket bug

Mục này nằm ở cuối body, sau các phần hiện có của template bug (mô tả, bước, kỳ vọng, thực tế, bằng chứng từ chat).

Ví dụ minh hoạ: id module lấy từ [danh mục module](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md); tên file, số dòng và nội dung là giả định, không lấy từ code thật.

```text
## 🔎 Evidence từ source code (bot)

**Kết luận:** Khớp code · **Độ tin cậy:** Cao
**Nền tảng:** Webapp · **Module:** FE pos-tickets-checkout → BE pos-front-desk-tickets
Đã đọc: vlink-nexora-fe@a0e7fa8 (master) · vlink-nexora@526448c (master), 02/12/2026 10:15 UTC

### Luồng liên quan
1. FE `src/components/dashboard/pos/.../TipSplitDialog.tsx:142` gọi `POST /api/v1/merchant/pos/{businessId}/orders/{id}/tips`
2. BE `backend/src/Web/Controllers/Merchant/PosOrdersController.cs:58` → `SplitOrderTipCommand`
3. BE `backend/src/Application/Features/Pos/Orders/.../SplitOrderTipCommandHandler.cs:211` làm tròn từng phần trước khi cộng

### Nguyên nhân khả dĩ
Khi chia tip cho 3 thợ, mỗi phần được làm tròn riêng nên tổng lệch 1 cent so với tip khách trả.

### Trích dẫn (tối đa 15 dòng mỗi đoạn, 3 đoạn)
    backend/src/Application/Features/Pos/Orders/.../SplitOrderTipCommandHandler.cs:209-213
    ...

### Còn thiếu / cần kiểm
- Chưa rõ số tiền tip và số thợ trong ticket người báo gặp.

> Kết luận dựa trên đọc code, chưa chạy app. 12 lượt tool · 3 phút 40 giây.
```

### 6.2 Mục Evidence trong body ticket task

Giống 6.1, nhưng thay "Nguyên nhân khả dĩ" bằng:

- **Vùng code cần sửa:** danh sách `repo path:dòng` kèm một câu cho mỗi điểm.
- **Ảnh hưởng:** màn hình, API hoặc module khác dùng chung code này.

### 6.3 Comment Evidence khi có tin bổ sung

Ví dụ minh hoạ, nội dung giả định.

```text
## 🔎 Evidence cập nhật (bot) — sau tin bổ sung lúc 14:20

**Kết luận:** Khớp code · **Độ tin cậy:** Cao (trước: Trung bình)
Đã đọc: vlink-nexora-fe@1a2b3c4 · vlink-nexora@5d6e7f8 (master, 02/12/2026 14:22 UTC)

### Điểm mới so với lần trước
- Người báo gửi ảnh ticket: tip $10 chia 3 thợ, tổng các phần là $9,99, khớp luồng 2–3 của mục Evidence trong ticket.
- Thêm vị trí: BE `.../PosOrderStaffTip.cs:77` lưu từng phần sau khi đã làm tròn.

> Kết luận dựa trên đọc code, chưa chạy app. 7 lượt tool · 1 phút 50 giây.
```

Comment chỉ nêu phần khác với lần trước, không chép lại toàn bộ mục Evidence.

### 6.4 Breakpoints

| Breakpoint | Layout | Ghi chú |
|---|---|---|
| Mobile (< 768px) | GitHub tự xuống dòng | Mỗi vị trí code một dòng riêng, không dùng bảng rộng |
| Tablet (768px - 1024px) | Như mobile | |
| Desktop (> 1024px) | Như mobile | Vị trí code là link tới đúng dòng trên GitHub, cố định theo commit SHA |

## 7. Design System Audit

### Audit Date: 2026-12-02
### Status: ✅ Pass (không áp dụng)

Không có UI web mới. Mục Evidence và comment dùng Markdown của GitHub, theo cùng quy ước với các template ticket và comment hiện có (`listener/templates/github-ticket/`). Không có token hay giá trị hardcode nào cần kiểm.

## 8. Quyết định của Owner (02/12/2026)

1. **Cập nhật `master`:** dùng một **service sync riêng** chạy bằng user `startechai` (chủ của clone ở `/data/repos`, đã đăng nhập GitHub). Service chỉ làm đúng việc `git fetch` cập nhật nhánh theo dõi từ remote của ba nhánh gốc: BE `master`, FE `master` (Webapp) và FE `app-master` (App). Service không fast-forward branch local và không đụng thư mục làm việc của clone (Owner chốt O6 trong Engineering Doc). Bot gọi service này trước mỗi lần tái hiện. Bot (`tglistener`) chỉ có quyền đọc code, không có credential GitHub cho repo Nexora.
2. **Trích code vào ticket và comment:** tối đa **15 dòng mỗi đoạn, tối đa 3 đoạn**, mỗi đoạn kèm link tới đúng dòng, cố định theo commit SHA.
3. **Ticket needs-human hoặc thiếu thông tin:** **vẫn tái hiện**. Nếu thiếu thì kết luận "Chưa đủ thông tin" kèm câu hỏi cần hỏi lại.
4. **Ngân sách:** **chạy đầy đủ, không giới hạn** số lượt tool, thời gian mỗi ticket hay số ticket mỗi ngày. Mỗi lần vẫn chạy 1 ticket để không tranh model với luồng triage. Engineering Doc chỉ được thêm chốt an toàn chống vòng lặp hỏng (ví dụ model gọi lặp đúng một tool với cùng tham số), không được đặt hạn mức cắt ngang một lần chạy bình thường. Thứ tự model: `cx/gpt-6.1-sol` trước, `gemini` dự phòng.
5. **Báo Telegram:** **không** báo vào nhóm. Dev xem Evidence trên ticket.
6. **Status trên Project board:** tái hiện được ("Khớp code" / "Đã định vị", độ tin cậy từ Trung bình) → **Todo**; còn lại → **Define**, thay cho label `needs-human` với ticket bug/task (§4.3).

## 9. Changelog

| Thời gian | Phiên bản | Thay đổi |
|---|---|---|
| 02/12/2026 10:30 | v1.0.0 | Bản nháp đầu. Owner đã chốt: GĐ1 lần theo code (GĐ2 chạy app thật với tài khoản trong `.env`), assistant của bot chạy vòng get_tool, 1 comment cho bug và task, code ở clone local trên gw-01 và phải cập nhật `master` trước khi tái hiện. |
| 02/12/2026 10:50 | v1.0.0 | Ghi 5 quyết định §8: service sync riêng chạy bằng `startechai`, trích ≤15 dòng × 3 đoạn, chạy cả ticket needs-human, không giới hạn ngân sách (chỉ chốt chống vòng lặp hỏng), không báo Telegram. |
| 02/12/2026 11:05 | v1.0.0 | §3: Owner làm rõ ticket chỉ tách repo trong giai đoạn test, đích cuối là chung repo với code. Repo ticket và repo code là cấu hình riêng, vị trí code luôn ghi đủ `owner/repo@commit`. |
| 02/12/2026 11:20 | v1.0.0 | Owner đổi thời điểm: khi assistant kết luận bug/task thì tái hiện **trước**, rồi tạo ticket với mục Evidence trong body; tin bổ sung sau đó mới thêm comment Evidence (chỉ khi có điểm mới). Tái hiện lỗi vẫn tạo ticket kèm dòng "Chưa tái hiện được". Cập nhật §2, §3, §4, §5, §6. |
| 02/12/2026 12:40 | v1.0.0 | Thêm bước chọn module từ danh mục module Nexora trước khi tìm code (§3, §4.1, §5). Đổi ví dụ §6 sang chia tip POS với id module thật, vì khảo sát cho thấy Nexora không có logic đặt cọc. |
| 02/12/2026 13:30 | v1.0.0 | FE tách hai nhánh gốc: `master` = Webapp, `app-master` = App (Capacitor iOS/Android). Service sync cập nhật cả ba nhánh gốc; assistant chọn nền tảng theo chat, chưa rõ thì đọc cả hai; Evidence ghi nền tảng và nhánh (§3, §4.1, §5, §6). |
| 02/12/2026 15:10 | v1.0.0 | Thêm Status trên Project board NEXORA Touch (#51): tái hiện được ("Khớp code"/"Đã định vị", tin cậy từ Trung bình) → Todo, còn lại → Define, thay cho label `needs-human` với bug/task; tin bổ sung chỉ chuyển Define → Todo (§4.1, §4.3, §5, §6, §8). |
| 02/12/2026 15:30 | v1.0.0 | §4.3: chạy Status trên board thử nghiệm riêng của `PersonalProjectJob` (nối repo `telegram-agent`) trước; chỉ chuyển sang NEXORA Touch (#51) khi Owner GO, bằng đổi cấu hình. |
| 02/12/2026 15:50 | v1.0.0 | Đã tạo board thử nghiệm `SotaThao` project #1 "Telegram Agent – thử nghiệm" (private), Status chép đủ 14 giá trị và màu của #51. Không link được repo khác chủ sở hữu; thêm item vẫn được. |
| 04/12/2026 12:19 | v1.0.0 | Làm rõ Q5 ở §4.3. Luồng dùng bộ quy tắc vốn tạo bug/task mà không gắn nhãn `needs-human`. |
