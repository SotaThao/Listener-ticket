---
type: doc
title: "Master Document: Bot tái hiện ticket bằng source code Nexora"
status: current
area: platform
created: 2026-12-02
owner: AlexChu
plan_status: accepted
approved_on:
approved_by:
---

# Master Document: Bot tái hiện ticket bằng source code Nexora

## Metadata
- **Feature ID**: noissue
- **Branch Name**: `feat/noissue_code-repro`
- **File Naming Convention**: `code-repro-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-02 14:30
- **Last Updated**: 2026-12-02 14:30
- **Current Version**: v1.0.0
- **Author**: Claude (harness AlexChu)
- **Status**: Review, chờ Owner duyệt
- **Approved By**: chưa duyệt

Tính năng con của Listener Telegram triage. Bối cảnh chung của bot (luồng triage, thuật ngữ, vai trò) nằm ở [Overview Telegram triage](telegram-triage-noissue_overview_261027_v1.0.0.md). Tài liệu này là điểm vào cho riêng phần tái hiện bằng source code.

## 1. Feature Overview

### Problem Statement
Bot đang tạo ticket bug/task chỉ từ những gì người báo nói trong chat Telegram. Dev nhận ticket phải tự đọc lại chat, tự đoán màn hình và API, rồi tự lần code trong hai repo Nexora lớn: BE khoảng 6.900 file, FE khoảng 4.000 file trên hai nhánh Webapp và App. Ticket thiếu thông tin thường chỉ được phát hiện sau vài giờ.

### Business Context
- Thời gian dev bắt đầu xử lý một ticket phần lớn dành cho việc định vị code, không phải sửa.
- Ticket có sẵn luồng code, vị trí file:dòng và câu hỏi còn thiếu thì PM hỏi lại người báo ngay, dev vào việc nhanh hơn.
- Đây là bước đầu cho GĐ2: tái hiện bằng chạy app thật với tài khoản test.

### Goals & Objectives
- Khi assistant kết luận một case là **bug** hoặc **task**, bot cập nhật code Nexora mới nhất, lần theo code bằng tool chỉ-đọc, rồi **tạo ticket kèm mục Evidence** trong body.
- Bot tìm theo **danh mục module** (tính năng) thay vì cả repo, trên đúng nền tảng (BE, FE Webapp, FE App).
- Khi có tin bổ sung cho ticket đã tạo, bot tái hiện lại và **comment** khi có điểm mới.
- Không bao giờ làm mất ticket, không lộ secret, không sửa code Nexora.

## 2. Scope

### In-Scope (GĐ1: lần theo code)
- **Service sync** cập nhật ba nhánh gốc trước mỗi lần tái hiện: BE `vlink-nexora` `master`, FE `vlink-nexora-fe` `master` (Webapp) và `app-master` (App).
- **Danh mục module Nexora:**
  - Khảo sát xong: 70 module BE, 76 module FE Webapp, 77 module FE App, nối với nhau qua API.
  - Có script sinh lại danh mục.
- **Tool chỉ-đọc cho assistant:**
  - tra module;
  - tìm code;
  - đọc file theo khoảng dòng;
  - liệt kê thư mục;
  - xem lịch sử commit của file.
  - Các tool chặn file `.env*` và chuỗi giống secret.
- **Bước tái hiện trước khi tạo ticket bug/task:**
  - Mục Evidence nằm trong body ticket.
  - Tái hiện lỗi thì vẫn tạo ticket, Evidence ghi "Chưa tái hiện được trên code".
- **Tin bổ sung cho ticket:** tái hiện lại và thêm comment Evidence khi có điểm mới, không bao giờ trùng.
- **Status trên Project board**, chạy trên board thử nghiệm của repo `PersonalProjectJob/telegram-agent` trước, chuyển sang NEXORA Touch (#51) khi Owner GO:
  - Tái hiện được ("Khớp code" / "Đã định vị", độ tin cậy từ Trung bình) → **Todo**.
  - Còn lại → **Define**, thay cho label `needs-human` với ticket bug/task.
  - Khi có tin bổ sung, bot chỉ chuyển Define → Todo, không chuyển ngược và không đụng trạng thái do người đặt.
- **Nhật ký:** commit đã đọc, module đã chọn, số tool call, thời gian, độ trễ tới lúc tạo ticket.
- **Cấu hình:** bật/tắt tính năng; repo ticket và danh sách repo code là hai cấu hình riêng.

### Out-of-Scope
- Chạy app, chạy test hay gọi API thật. Phần này để GĐ2, dùng tài khoản test cấp qua `.env` riêng.
- Sửa code, tạo branch hay PR trên repo Nexora.
- Ticket feedback và ticket tạo tay ngoài bot.
- Sửa lại mục Evidence trong body sau khi tạo, đổi assignee, chuyển Status nào khác ngoài Define → Todo.
- Tự động sinh lại danh mục module khi Nexora đổi code. GĐ1 làm tay bằng script.
- Giao diện Admin để xem hoặc chạy lại tái hiện.
- Báo vào nhóm Telegram khi có Evidence.

## 3. Key Personas (Summary)

### Primary Users
- **Dev Nexora (FE/BE):** mở ticket là thấy luồng code FE → API → BE, vị trí `owner/repo@commit path:dòng`, nguyên nhân khả dĩ hoặc vùng cần sửa.

### Secondary Users
- **PM / QA:** biết ticket đã được kiểm trên code chưa, kết luận và độ tin cậy, câu hỏi cần hỏi lại người báo.
- **Owner (AlexChu):** biết commit đã đọc, chi phí model, độ trễ; bật/tắt tính năng; duyệt danh mục module.
- **Người báo lỗi trong nhóm Telegram:** không phải làm gì thêm. Họ thấy link ticket muộn hơn hiện nay vài phút.

## 4. Success Metrics (KPIs)
- **≥ 90%** ticket bug/task mới có mục Evidence với kết luận thật (không phải "Chưa tái hiện được").
- **≥ 70%** kết luận "Khớp code" hoặc "Đã định vị" được dev đánh giá là trỏ đúng chỗ, đo qua reaction 👍/👎 trong 2 tuần đầu.
- **≥ 80%** case tìm được kết quả trong các module đã chọn, không phải mở rộng ra cả repo.
- **0** ticket bị mất vì tái hiện lỗi.
- **0** giá trị trong file `.env*` hay secret xuất hiện trong prompt, ticket, comment hay nhật ký.
- **0** comment Evidence trùng.
- Độ trễ từ lúc phân loại xong tới lúc tạo ticket được ghi cho mọi case. Owner chọn không giới hạn thời gian, nên chỉ số này để theo dõi, không có ngưỡng cắt.

## 5. High-Level Timeline

Không có ngày cố định; mỗi giai đoạn bắt đầu khi giai đoạn trước được Owner duyệt.

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| **P0. Tài liệu** | Master Doc (tài liệu này), Product Doc, danh mục module | Product Doc và danh mục: xong, chờ duyệt. Master Doc: chờ duyệt |
| **P1. Engineering Doc** | Thiết kế service sync, tool đọc code, chặn secret, chỗ chèn bước tái hiện vào pipeline, hàng tái hiện, template Evidence, chốt chống vòng lặp hỏng, lưu dữ liệu | Chưa bắt đầu |
| **P2. Code + test** | Code theo Engineering Doc, test đơn vị và test với repo Nexora giả | Chưa bắt đầu |
| **P3. QA chạy thử** | Chạy dry-run trên các case cũ (không tạo ticket thật), dev chấm Evidence | Chưa bắt đầu |
| **P4. Deploy gw-01** | Cài service sync, cài bản bot mới, bật tính năng sau khi Owner GO | Chưa bắt đầu |
| **P5. Đo 2 tuần** | Theo dõi KPI §4 trên repo và board thử nghiệm, chỉnh danh mục module và prompt | Chưa bắt đầu |
| **P6. Chuyển sang NEXORA** | Owner GO: đổi cấu hình sang board NEXORA Touch (#51), thường cùng lúc chuyển repo ticket về chung repo với code | Chưa bắt đầu |
| **GĐ2** | Tái hiện bằng chạy app thật với tài khoản test | Định hướng, chưa thiết kế |

## 6. Stakeholders & Responsibilities
- **Owner / Product:** AlexChu. Duyệt tài liệu, chốt quyết định, cấp GO deploy, chạy các bước sudo trên gw-01, commit/merge.
- **Điều phối (harness):** Claude. Viết tài liệu, giao việc, kiểm kết quả, chuẩn bị bộ deploy. Không tự commit, push hay deploy.
- **Development:** Codex là executor như các giai đoạn trước. Model và effort được hỏi Owner trước mỗi lần giao.
- **Review / Verify:** reviewer khác agent đã viết code (`nx-reviewer`), verifier chạy test (`nx-verifier`). Task đụng production và quyền đọc code nên đi qua GATE 0b.
- **QA:** dev Nexora chấm Evidence ở P3 và P5.

## 7. Related Documents
- **Overview Telegram triage:** [telegram-triage-noissue_overview_261027_v1.0.0.md](telegram-triage-noissue_overview_261027_v1.0.0.md)
- **Product Doc:** [code-repro-noissue_product_261202_v1.0.0.md](../01-product/code-repro-noissue_product_261202_v1.0.0.md)
- **Business doc luồng gọi tool, các tool và module:** [tiếng Việt](../01-product/code-repro-noissue_tool-flow-vi_261202_v1.0.0.md) · [tiếng Anh](../01-product/code-repro-noissue_tool-flow_261202_v1.0.0.md)
- **Danh mục module Nexora:**
  - [Bản đọc](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md)
  - [JSON cho bot](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.json)
  - Script sinh lại: [`scripts/nexora-modules/`](../../scripts/nexora-modules/README.md)
- **Engineering Doc:** [code-repro-noissue_engineering_261202_v1.0.0.md](../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md) (review vòng 3 APPROVED, Owner đã chốt O1–O8; §10 là checklist bắt buộc khi code)
- **QA Doc:** chưa tạo (P3)
- **Tasks Doc:** [code-repro-noissue_tasks_261203_v1.0.0.md](../04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md) (kế hoạch P2 từ `nx-planner`, chờ duyệt)
- **GitHub Issue / Pull Request:** chưa có

## 8. Cách triển khai (bên làm)

### 8.1 Luồng khi chạy

```mermaid
flowchart TD
    A["Tin Telegram"] --> B["Assistant phân loại case"]
    B -->|"Feedback hoặc chat"| Z["Như hiện nay"]
    B -->|"Bug hoặc Task"| C["Hàng tái hiện, từng case một"]
    C --> D["Service sync cập nhật BE master, FE master, FE app-master"]
    D --> E["Chọn nền tảng FE từ chat: App, Webapp hoặc cả hai"]
    E --> F["Chọn 1 đến 3 module từ danh mục"]
    F --> G["Tool chỉ-đọc: tìm code, đọc file, xem lịch sử trong module"]
    G -->|"Không thấy trong module"| H["Mở rộng ra cả repo, ghi rõ"]
    G --> I["Soạn mục Evidence"]
    H --> I
    G -->|"Lỗi model hoặc hạ tầng"| J["Evidence: Chưa tái hiện được trên code"]
    I --> K["Tạo ticket kèm Evidence, báo nhóm như hiện nay"]
    J --> K
    K --> S{"Khớp code hoặc Đã định vị, tin cậy từ Trung bình?"}
    S -->|"Có"| S1["Project board: Todo"]
    S -->|"Không"| S2["Project board: Define"]
    S1 --> L{"Có tin bổ sung?"}
    S2 --> L
    L -->|"Có"| M["Tái hiện lại, comment khi có điểm mới; Define chuyển Todo nếu đạt"]
```

### 8.2 Thành phần sẽ xây

| Thành phần | Chạy ở đâu, bằng quyền gì | Việc |
|---|---|---|
| Service sync | gw-01, user `startechai` (chủ clone `/data/repos`) | `git fetch` cập nhật nhánh theo dõi từ remote của ba nhánh gốc (`origin/master` BE, `origin/master` và `origin/app-master` FE); không đụng branch local hay thư mục làm việc của clone (Owner chốt O6). Bot đọc code bằng git tại đúng commit, nên không cần thư mục làm việc riêng cho Webapp và App |
| Danh mục module | File JSON trong repo Listener, cài kèm bot | Nguồn để assistant chọn module và giới hạn đường dẫn |
| Tool đọc code | Trong bot (`tglistener`), chỉ đọc | Tra module, tìm code, đọc file theo dòng, liệt kê thư mục, lịch sử commit; chặn `.env*` và secret |
| Bước tái hiện | Pipeline của bot, trước `create_issue` cho bug/task | Gọi assistant với tool mới, dựng mục Evidence, ghi nhật ký |
| Comment khi bổ sung | Luồng follow-up hiện có | Tái hiện lại, so với lần trước, comment khi có điểm mới; đặt chỗ trước khi ghi để không trùng |
| Đặt Status | Bot, qua GitHub Projects API, token phải có quyền ghi project | Thêm ticket vào board NEXORA Touch (#51), đặt Todo hoặc Define; lỗi thì ghi nhật ký, ticket vẫn giữ |

### 8.3 Cách làm từng giai đoạn
1. **P1:** Claude viết Engineering Doc dựa trên Product Doc và danh mục. Owner duyệt.
2. **P2:**
   - Giao Codex code theo Engineering Doc, trên nhánh riêng.
   - Reviewer và verifier kiểm. Policy checker phải PASS.
   - Test chạy trên gw-01 (non-root, và root nếu có phần cần root).
3. **P3:**
   - Chạy dry-run trên các case cũ.
   - Gom Evidence thành bảng để dev chấm, đối chiếu với KPI §4.
4. **P4:**
   - Owner commit và merge.
   - Claude chuẩn bị bộ deploy kèm precheck trên bản sao DB live.
   - Owner chạy các bước sudo: cài service sync, cài bản bot mới, bật tính năng.
5. **P5:**
   - Theo dõi nhật ký và reaction 👍/👎.
   - Chỉnh từ khoá, đường dẫn module, prompt.
   - Sinh lại danh mục khi Nexora thêm tính năng.

## 9. Cách người dùng sử dụng

### 9.1 Người báo lỗi trong nhóm Telegram
Không đổi cách dùng. Vẫn nhắn như hiện nay. Nên nói rõ **trên App hay trên web**, màn hình nào, thao tác gì, để bot chọn đúng nền tảng và module. Link ticket sẽ được trả muộn hơn hiện nay vài phút vì bot tái hiện trên code trước khi tạo ticket.

### 9.2 Dev Nexora nhận ticket
1. Mở ticket, đọc mục **Evidence** ở cuối body. Mục này có:
   - kết luận và độ tin cậy;
   - nền tảng và module;
   - commit đã đọc;
   - luồng FE → API → BE;
   - vị trí code (link tới đúng dòng, cố định theo commit);
   - nguyên nhân khả dĩ (bug) hoặc vùng cần sửa (task);
   - phần còn thiếu.
2. Bấm link vị trí code để vào thẳng dòng liên quan. Nếu `master` đã đổi từ commit đó, so với code hiện tại.
3. Trên board NEXORA Touch, ticket ở cột **Todo** là đã tái hiện được trên code, nhận việc được ngay. Ticket ở **Define** là còn thiếu thông tin hoặc chưa định vị được.
4. Thả **👍** nếu Evidence trỏ đúng chỗ, **👎** nếu sai. Đây là số đo KPI, không cần viết thêm.
5. Kết luận "Chưa đủ thông tin" hoặc "Không tìm thấy" là gợi ý điều tra, không phải kết luận cuối. Evidence ở GĐ1 dựa trên đọc code, chưa chạy app.

### 9.3 PM / QA
- Theo dõi cột **Define** trên board NEXORA Touch: đó là các ticket cần làm rõ (thay cho label `needs-human` trước đây).
- Dùng mục "Còn thiếu / cần kiểm" để hỏi lại người báo ngay. Khi người báo trả lời và bot tái hiện được, ticket tự chuyển Define → Todo.
- Khi người báo trả lời trong nhóm, bot tự tái hiện lại và comment phần mới vào ticket. Không cần thao tác gì.
- Ticket ghi "Chưa tái hiện được trên code" là do lỗi hạ tầng. Ticket vẫn hợp lệ, xử lý như ticket bình thường.

### 9.4 Owner
- Bật/tắt tính năng bằng config của bot, restart bot theo quy trình hiện có.
- Xem nhật ký: commit đã đọc, module, số tool call, thời gian, độ trễ.
- Khi Nexora thêm tính năng lớn: chạy lại script trong `scripts/nexora-modules/` cho ba nhánh, review diff, commit danh mục mới.
- Khi App đồng bộ tính năng từ Webapp: đổi trường `platforms` của module đó trong spec FE.

## 10. Changelog
| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---------|------|--------------|--------|-------------|-------------|--------|
| v1.0.0 | 2026-12-02 | 14:30 | Claude (harness AlexChu) | Tạo Master Doc: ráp Product Doc và danh mục module đã khảo sát xong; thêm cách triển khai (§8) và cách người dùng sử dụng (§9) | AlexChu | Review |
| v1.0.0 | 2026-12-02 | 15:50 | Claude (harness AlexChu) | Đã tạo board thử nghiệm `SotaThao` project #1 (private, Status như #51) (§12) | AlexChu | Review |
| v1.0.0 | 2026-12-02 | 15:30 | Claude (harness AlexChu) | Status chạy trên board thử nghiệm của repo `PersonalProjectJob/telegram-agent` trước; thêm P6 chuyển sang NEXORA Touch (#51) khi Owner GO (§2, §5, §12) | AlexChu | Review |
| v1.0.0 | 2026-12-02 | 15:15 | Claude (harness AlexChu) | Owner chốt Status trên Project board NEXORA Touch (#51): tái hiện được → Todo, còn lại → Define thay cho `needs-human` (§2, §8, §9, §12) | AlexChu | Review |

## 11. Approval & Sign-off
- [ ] **Owner / Product Lead**: AlexChu — Date:
- [ ] **Tech Lead**: AlexChu — Date:
- [ ] **QA Lead**: — Date:

## 12. Notes & Assumptions
- **Quyết định Owner đã chốt ngày 02/12/2026:**
  - GĐ1 chỉ lần theo code.
  - Assistant của bot chạy vòng get_tool.
  - Tái hiện trước khi tạo ticket; tin bổ sung thì comment.
  - Service sync riêng chạy bằng `startechai`.
  - Trích code tối đa 15 dòng × 3 đoạn.
  - Chạy cả ticket needs-human.
  - Không giới hạn ngân sách, chỉ có chốt chống vòng lặp hỏng.
  - Không báo Telegram.
  - Repo ticket tạm tách khỏi repo code, hướng tới dùng chung.
  - FE có hai nhánh gốc: `master` = Webapp, `app-master` = App.
  - Status trên Project board: Todo khi "Khớp code" / "Đã định vị" với độ tin cậy từ Trung bình; còn lại là Define, thay cho label `needs-human` với bug/task.
- **Board thử nghiệm:** đã tạo [Telegram Agent – thử nghiệm](https://github.com/users/SotaThao/projects/1).
  - Tài khoản `SotaThao`, project #1, private, Status có đủ 14 giá trị như NEXORA Touch.
  - Repo ticket thử nghiệm là `PersonalProjectJob/telegram-agent`, nơi có các ticket bot tạo gần đây, ví dụ #212–#216.
  - Board không link được với repo khác chủ sở hữu. Ticket vẫn được thêm vào board dưới dạng item.
- **Cần kiểm ở Engineering Doc:** token ghi GitHub của bot trên gw-01 có quyền `project` với board của `SotaThao`, và sau này với board NEXORA Touch, không.
- **Giả định:**
  - Clone ở `/data/repos` trên gw-01 vẫn là nơi đặt code.
  - `startechai` có quyền GitHub đọc cả hai repo.
  - User bot `tglistener` đọc được các thư mục này.
- **Câu hỏi để Engineering Doc trả lời:**
  - Danh mục cài kèm bot hay để trong repo Nexora.
  - Cách bot gọi service sync và đợi kết quả.
  - Cách lưu Evidence lần trước để so điểm mới.
- **Rủi ro:**
  - Chi phí model tăng do không giới hạn ngân sách.
  - Ticket đến chậm hơn.
  - Danh mục cũ dần khi Nexora đổi cấu trúc.
  - App và Webapp lệch nhau.
