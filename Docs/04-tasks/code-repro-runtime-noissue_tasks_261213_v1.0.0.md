---
type: doc
title: "Tasks GĐ2 · Luồng chung từ Telegram đến ticket"
status: draft
area: platform
owner: AlexChu
created: 2026-12-13
updated: 2026-12-17
version: "1.0.24"
review: workflow_revision
revision_scope: "QA-4 · Kịch bản theo ticket và dữ liệu QA"
approved_baseline: "1.0.0"
approved_on: 2026-12-13
approved_by: AlexChu
---

# Tasks GĐ2 · Luồng chung từ Telegram đến ticket

**noissue · v1.0.24 · 2026-12-17 19:50 ICT · AlexChu · Đã duyệt phạm vi thử khi qua kiểm tra**

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

Đối chiếu [#72](https://github.com/SotaThao/Listener-ticket/pull/72) và [#73](https://github.com/SotaThao/Listener-ticket/pull/73) trước khi sửa. Mã `noissue` áp dụng cho phần QA mới đến khi có issue triển khai được xác nhận.

<a id="assistant-qa"></a>

## 1. Làm tiếp trên gw-01

GĐ1 tạo issue trước. GĐ2 giao hồ sơ đã xác thực cho Assistant. Mọi loại ticket được dùng chung kho, gồm tra nguồn và quan sát bằng Playwright khi có thao tác khớp. Chỉ ghi trên issue gốc. Không phát lại tin cũ.

**QA-3** — Kiểm từng loại với đường tra nguồn và đường có ảnh. Thiếu quyền quan sát vẫn có thể phân tích nguồn. Kiểm bổ sung đến khi chờ biên nhận, sai nhãn, ảnh thừa và sửa ngoài phần được quản lý. Không thay quyền tài khoản bằng thông tin trong ticket. Xem Plan §8.

**Hồ sơ chụp Bug trong [PR #74](https://github.com/SotaThao/Listener-ticket/pull/74)** — Khi nghiệm thu QA-2, [tra mã lượt và hai tệp nội bộ](code-repro-runtime-noissue_handoff_261216_v1.0.0.md#2-tìm-đúng-cặp-ảnh). Lần đọc lại sau mất phản hồi phải giữ mã lượt. Lần chụp mới có mã riêng. Kiểm Task, Feedback và Bug bị chặn trước bước chụp không tạo hồ sơ ảnh. Giữ quyền đăng ảnh và lưu chữ riêng cho từng luồng.

**QA-4 · Đã duyệt phạm vi** — Kiểm tra kịch bản chọn từ danh mục cho Bug, Task, Feedback và phần bổ sung. Kiểm trang ngoài POS với đúng phiên, đúng cửa hàng. Thử tạo và đổi tên bằng dữ liệu giả, sai chủ, mất biên nhận, trùng tên, bản ghi chưa do QA tạo, lệnh xóa và yêu cầu gửi ra ngoài. Kiểm lại cặp ảnh đã che và khả năng đối soát trước khi triển khai. Chỉ chạy ghi dữ liệu thật khi ticket yêu cầu đúng phạm vi.

### Việc cần làm theo thứ tự

Các mốc giờ là ước lượng sơ bộ, chưa tính thời gian chờ phiên, dữ liệu hoặc quyền. Mọi job chạy trên `gw-01`.

- [x] **QA-1 · Kho cách ly · Vận hành và QA** — Mã `526ba7f`, một lệnh, ba mẫu, bốn skill đã ghim. Gói thử tại `/home/startechai/Listener-ticket-docs/526ba7f-tools-1.0.25.y7Zjdz`. Xem `receipts/SKILLS.sha256`. Chỉ áp dụng cho bản cách ly.
- [x] **T4 · Nối công cụ** — Assistant có thể tra mã, kiểm giao diện trực tiếp hoặc tra mã rồi kiểm giao diện trong cùng phân hệ. Tối đa hai công cụ cho một phiên bản yêu cầu. Đã kiểm phục hồi trong môi trường cách ly. Nghiệm thu thật theo ticket mới.
- [ ] **QA-2 · Kết nối · Listener và Harness · Sau QA-1** — Cấp `case_ref` cho cả ba loại và giữ ngữ cảnh Feature. Nối `process_case` với nguồn, bộ sinh ca, kiểm quyền theo loại, kết quả UI khi cần, mẫu hiển thị và biên nhận bền vững. Đối chiếu Admin. Không bỏ kiểm quyền khi thay điều kiện nhận riêng Bug.
- [ ] **QA-3 · QA độc lập · Sau QA-2** — Thử bốn ví dụ Plan §10 trên cùng gói, gồm Bug ngoài POS chưa có mẫu. Phân biệt ca chỉ phân tích, ca có UI và ca bị chặn. Kiểm `APPEND`, gọi lặp, sai đích và đọc lại đúng mẫu trên đích có quyền. Không dùng lại quyền T2.G.
- [ ] **T5 · Deployment · Vận hành và Owner · 2–4 giờ · Sau QA-3** — Kiểm [Plan §8.5](../02-engineering/code-repro-runtime/plan.md#webapp-go-live), dừng và phục hồi đường mới độc lập với GĐ1. Chỉ phát hành gói đã nghiệm thu và có GO riêng.

**Điểm chặn** — Nếu chưa có phiên đúng vai, dữ liệu phân biệt được kết quả, công cụ đã kiểm hoặc đích được phép, ghi rõ bước bị chặn và tiếp tục phần cách ly độc lập. Không lấy danh mục module, số lượt tối đa hoặc kết quả mô phỏng để xác nhận đã chạy thật.

### Mốc thử trước khi kho công cụ QA

[Bản 20 và biên nhận](../../.agent-tasks/evidence/gd2-bug-e2e-gw-01-20261215/handoff/README.md) gồm 20 ca, 26 lần phát lại. Ba mục sau chỉ áp dụng cho mô phỏng ngày 15/12. Đường tạo issue và comment của mô phỏng được giữ để tra lịch sử.

- [x] **T3.M → T3.C · Listener và QA** — Phát một tin thử tại đầu vào Telegram của Listener cách ly. Kiểm quyết định GĐ1, SHA, kịch bản động, lượt Playwright, kết luận và ảnh theo cùng chủ đề. Không chèn kết quả trực tiếp vào DB.
- [x] **T4.B · Listener và QA** — Dùng chính kết quả trên để tạo một issue có ảnh ở editor mô phỏng. Bổ sung dữ kiện qua Telegram, kiểm đúng một comment mới khi có thay đổi, đọc lại bằng phiên riêng. Không gọi hệ thống ngoài.
- [x] **T4.UI · QA · kiểm cách ly** — Đối chiếu trong Admin. Phát lại tin, thử thiếu quyền, thiếu đối chứng và mất phản hồi. Kiểm số lượt ghi, tình trạng tệp và lý do chờ.

[Plan §9–10](../02-engineering/code-repro-runtime/plan.md#bug-e2e) · [QA §6](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Bộ đăng ký công cụ](../../listener/src/tg_triage/gd2_assessment.py) · [95 mã tra cứu](code-repro-runtime-noissue_webapp-coverage_261214_v1.0.0.md).

**Hoãn** — Mở rộng supervisor, systemd, phục hồi nhiều lần, tối ưu tải và màn hình Admin mới. Phần tối thiểu để chạy an toàn vẫn cần hoàn tất trước khi dùng dịch vụ thật. Các mục §2–6 là hồ sơ thành phần và điều kiện phát hành, không thay thứ tự ở trên.

### Hạng mục đã thử và giới hạn

**Biên nhận** — “tôi duyệt và tiếp tục thực hiện theo workflow”. Áp dụng cho Master 1.0.6, Product 1.0.2, Engineering, QA và Tasks 1.0.0, Plan 1.0.11. Lượt `gd2-t3c-ready-20261213` ghi nhận phê duyệt và kết quả kiểm mới. Bản cập nhật sau duyệt giữ riêng các mục chưa được nghiệm thu.

| Mốc | Trạng thái | Căn cứ |
|---|---|---|
| Nền GĐ1 | Đã xác minh SHA, còn P3 | [`4c4c33a184e2275898510c642122cf169087b3c3`](https://github.com/SotaThao/Listener-ticket/commit/4c4c33a184e2275898510c642122cf169087b3c3), [PR nền #61](https://github.com/SotaThao/Listener-ticket/pull/61) và hồ sơ T1 ở bản lưu Plan v1.0.20 |
| T2 mô phỏng | Đã kiểm hai editor giả | `try3` đạt 26/26 và 36/36. Không có biên nhận GitHub thật |
| T2.G | Đã kiểm PNG riêng | Issue và comment trên PersonalProjectJob/telegram-agent#232. Một lượt tải trước đó thiếu URL được giữ riêng. Không tái sử dụng quyền cũ |
| T3.P | Hoàn thành phạm vi ngoại tuyến | Lô `pos-261213-a1` đạt kỳ vọng 20/20 trên fixture. Không phải xác nhận POS thật |
| T3.C | Đã kiểm từng phần | Ba UID cách ly, ảnh và bản xem trước. Cần nhiều job cùng DB qua đủ các bước |
| T3.M | M1–M3 đạt phạm vi diễn tập, vận hành còn mở | [Ảnh và phạm vi](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA/FEATURE.md) và [Harness](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m3-verify.json) trên gw-01. Tùy chọn mặc định tắt. |
| T4.A | Đạt cách ly | [Biên nhận](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/bao-cao.md) và [Harness](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/verify.json) |
| T4.B | Đã thử cách ly, chưa GO | Đổi tất cả các điểm ghi, đối soát v1/v2 và kiểm quyền từng đích |
| T4.UI | Đã thử cách ly | [Nhật ký lượt và chi tiết batch](../02-engineering/code-repro-runtime/plan.md#admin-history), TC-31–33 |
| T5 và T5.M | NO-GO | TC-21–33, gói, P3 chung, GATE 0b, duyệt GO và xác minh sau bật |

```mermaid
flowchart TD
    A["QA-1 · Chuẩn bị kho công cụ và skill"] --> B["QA-2 · Nối công cụ với quy trình QA"]
    B --> C["QA-3 · Kiểm ba mẫu, ngữ cảnh Feature và các ca dừng"]
    C --> D{"Đủ bằng chứng trên đích được phép?"}
    D -->|Chưa| E["Giữ lý do và kết quả từng phần"]
    D -->|Có| F["T5 · Kiểm điều kiện phát hành và GO riêng"]
```

## 2. Phase 1 · Setup và duyệt đầu vào

Các dấu đã kiểm dưới đây ghi phạm vi từng lượt trước. Đợt này kiểm cả ba loại theo §1, không dùng kết quả cũ để miễn thử.

- [x] **T1.A · Lead** — Xác minh nền tích hợp, tài liệu và quyết định P3. Ghi tại T1 trong bản lưu Plan v1.0.20. Giữ nguyên SHA của Listener chạy thử.
- [x] **T2.M · QA** — Ma trận editor giả, đối chứng mất phản hồi và kiểm quyền trước chọn tệp. Xem QA §1.
- [x] **T3.P · Runner và QA** — Mẫu POS 13 bước, bộ đọc và kiểm mạng giả trên gw-01. Xem QA §1.1, POS-A và POS-C.
- [x] **DOC · Điều phối** — Đồng bộ mốc P3 vào Master và Product. Lập bản nháp Engineering, QA, Tasks, liên kết plan. Tách khỏi duyệt nội dung.
- [x] **DOC.2 · Owner** — Duyệt nội dung và P01–P08 ngày 13/12. Xem §2.2.
- [x] **QA ngoại tuyến** — 6/6 ca component POS, 18/18 kiểm mạng giả, 20/20 ca chạy nền, 121/121 kiểm thử nền, 60/60 lượt tranh cấp suất, 10 cặp kiểm thời điểm lấy khóa. Chi tiết QA §1.3.
- [ ] **T2.G · QA và vận hành** — Giữ biên nhận PNG. Xác định phần tệp còn thiếu theo §8.3. Mọi lượt ghi mới cần quyền phù hợp. Đối soát lượt 204 riêng, không thử lại.

- [x] **T3.M1 · Listener và QA** — Chốt tín hiệu GĐ1 trước khi tách luồng `should_park` và feedback. Cố định chủ đề, loại, nguồn, trạng thái, phiên bản và chủ thể ghi. Bảo toàn biên nhận APPEND. Kiểm không yêu cầu v1 ở đầu vào.
- [x] **T3.M1 · Assistant và QA** — Lập bản ban đầu ngay từ dữ kiện GĐ1. Đối chiếu từng mục tiêu với nguồn và tiêu chí trả kết quả. Đi được cả ba loại, cả khi chỉ có proposal hoặc chỉ có problem. TC-27 và TC-28.

**Giới hạn hai mục đã đánh dấu.** GĐ1 chuyển quyết định đã kiểm, mỗi mục tiêu gắn đúng nguồn. Gói thử nạp được skill và gọi công cụ đọc, chưa điều phối mô hình hay trình duyệt thật. Kiểm ảnh ở mức nguồn tin có cờ ảnh. [Kiểm T3.M1](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m1-verify.json). M2 đã kiểm ràng buộc phiên bản nguồn, gói hướng dẫn, quyền và từng mục tiêu trước khi nhận kết quả.

### 2.1 Điều kiện trước khi sửa Listener cho T3.C

Bảng C1–C6 là ảnh chụp mốc chuẩn bị 13/12. Đối chiếu quyền và điều kiện hiện hành mỗi lượt. Không dùng kết quả cũ làm giấy phép.

| Mã | Người chốt | Hồ sơ cần có | Hiện trạng |
|---|---|---|---|
| C1 | Owner | Duyệt Product §9 P01–P08. Ghi rõ mục hoãn và phạm vi Webapp chỉ đọc | **Đã duyệt** ngày 13/12/2026. P06 tại thời điểm đó giữ Task ở GĐ1. Mốc 17/12 tại bảng dưới đã thay quyết định này. P04 và P08 chỉ áp dụng khi mở rộng |
| C2 | Lead, QA | Duyệt mẫu 13 bước, dữ liệu đối chứng, bốn cách chấm, tín hiệu hoàn tất trên UI thật và cách bổ sung bộ đọc theo R3 | **Một phần**. Đã kiểm 6 ca trên component dùng hooks giả. Còn phiên và dữ liệu cùng cửa hàng, tín hiệu hoàn tất thật và xác nhận cách dùng R3 |
| C3 | Vận hành, Owner, reviewer | Danh sách origin, path, method, tham số và quyền theo vai cho từng request thật. Có kiểm chặn trước gửi, redaction, giới hạn dung lượng, hạn lưu và tệp bắt buộc | **Một phần**. Engineering §2.3 có danh sách đề nghị từ source. Còn xác minh từng origin, đường đăng nhập, tài nguyên, che dữ liệu trước lưu và giới hạn đĩa |
| C4 | Vận hành | Gói trên gw-01, user sandbox riêng, thư mục, quyền tối thiểu, phiên Nexora đúng vai và cửa hàng thử. Chạy lại bốn ca fixture khi Windows tắt, ghi mã lượt và bằng chứng máy chạy | **Chưa đủ**. Lô `pos-c4-dry-261213` qua systemd đạt 20/20 trên fixture. Đã kiểm tách mạng và Linger. Chưa xác nhận user pilot riêng, tài khoản owner kèm cửa hàng hoặc thử khi Windows tắt |
| C5 | Lead và vận hành | Chốt cấu hình thí điểm và quy tắc hết hạn trước khi triển khai hàng đợi. Kiểm hợp đồng hai transport, checkpoint và khôi phục, không giữ khóa trong lúc chạy browser | **Đã chốt thông số, còn kiểm tích hợp**. Mô hình tạm đạt 60/60. Phải đọc giờ sau khi có khóa. Kiểm atomic v1/runtime và cả bốn điểm mở ghi khi tích hợp |
| C6 | Owner, Lead, QA | Duyệt theo thứ tự Product → Engineering → QA → Tasks và lưu quyết định từng vai. Kiểm quyền triển khai theo Harness trước khi chuyển sang code | **Owner đã duyệt hồ sơ**. Hai lượt review độc lập theo văn bản đã ghi giới hạn. Còn xác nhận theo vai và Harness trả `await-human` do thiếu planner |

C5 trước khi sửa Listener chốt thiết kế, ranh giới thời gian và bài kiểm cần chạy. Xác minh đường tích hợp trên chính mã mới là điều kiện hoàn thành T3.C. Chỉ ghi đã xong khi có người chịu trách nhiệm, thời điểm và đường dẫn bằng chứng. C1–C6 cụ thể hóa các mục 1–2 của Plan cũ, không bao gồm quyền đăng lên GitHub. Kiểm gói và mạng không cấp phép thử Production. T2.G có thể chuẩn bị riêng trong khi chờ T3.C.

### 2.2 Phiếu duyệt của Owner và các vai

| Nội dung | Đề xuất hoặc quyết định đã ghi | Tình trạng |
|---|---|---|
| D1, nơi chạy, đính tệp | B, chỉ gw-01, Playwright qua editor và bỏ upload Release trong cùng đợt | Owner đã chốt |
| P3 | [Tasks GĐ1](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs/04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md#L186-L191), Owner xác nhận lại ngày 13/12. Nghiệm thu chung trước go-live | Đã chốt mốc, chưa nghiệm thu |
| P01–P03 | Lỗi nhất thời mới thử lại, lấy lần hoàn tất đầu tiên, tối đa hai lần thử lại trong tổng 5 phút | Owner duyệt 13/12/2026 |
| P04–P05 | Kết quả riêng theo môi trường, chỉ thông tin mạng tối thiểu đã lọc | Owner duyệt 13/12/2026 |
| P06–P08 | P06 cũ chỉ áp dụng cho đợt trước. Từ 17/12, Task dùng luồng chung. Giữ quyền ghi và cấp môi trường tách riêng | Đã chốt phạm vi, chưa GO |
| Ảnh và dung lượng | Che trước lưu, kiểm lại trước xuất. Giữ ảnh hợp lệ 7 ngày sau đối soát, tách lượt chưa rõ. Giới hạn đĩa chờ vận hành | Owner duyệt thời hạn, chưa áp cấu hình |
| Suất và hạn | 1 Nexora và 1 GitHub. Hạn chờ 15 phút. Đồng hồ lấy lại sau khóa. Tối đa 2 lần thử lại trong 5 phút chạy | Owner duyệt thông số. Chờ đo tải thực |
| T2.G | Thử PNG giới hạn ở #232. Lượt thiếu xác nhận vẫn giữ riêng | Không còn quyền thử mới từ đợt này |
| Pilot | P3, GATE 0b và GO bằng văn bản, nêu rõ môi trường, phạm vi và cách dừng | Chưa cấp phép |
| Go-live Webapp | Kiểm quy trình và đúng gói trước GO. Sau bật đối chiếu TC-26 | Chưa cấp |

## 3. Phase 2 · Implementation

Các ước lượng dưới đây là thời gian kỹ thuật dự kiến theo plan, chưa tính chờ duyệt, chuẩn bị tài khoản và xử lý lỗi. Chỉ định vai tại thời điểm giao việc. Mỗi lượt giữ một người viết và người kiểm độc lập.

| ID · phụ trách | Ước lượng | Việc và điều kiện xong | Phụ thuộc |
|---|---:|---|---|
| T3.C1 · BE | 0,5 ngày | Migration tương thích v1, hai đường transport, chốt v1 và quyết định cùng một giao dịch. Không tạo hai hàng runtime khi phát lại | C1–C6 tại thời điểm thiết kế, chạy cách ly theo §1 |
| T3.C2 · Runner | 0,5 ngày | Nhận việc theo epoch, tài khoản và ngân sách. Lưu quan sát, kết luận cuối và manifest đúng lượt. Có kiểm chặn trước gửi và lỗi đúng lý do | T3.C1 |
| T3.C3 · BE và QA | 0,5–1 ngày | Áp cùng cổng cho chờ tạo, tạo mới, delta và board. Chứng minh ba ca, hai kết nối và khôi phục. Giữ hợp đồng T4 đã review | T3.C2 |
| T3.M2 · Listener và Runner | Đạt bản xem trước cách ly | Nối nguồn khi có, cập nhật đúng phiên bản, kiểm từng bước, chọn phân tích hoặc UI và tổng hợp đúng mẫu. Không phát sinh lượt ghi thứ hai | T3.M1, T3.C cho nhánh UI |
| T3.M3 · QA, Runner và vận hành | Đạt diễn tập trên gw-01 | TC-21–24, TC-27–30. Thử không có v1, nhiều mục tiêu, APPEND khác phiên, đường chạy chung và phục hồi khi có UI | T3.M2 |
| T4.A · BE | Đã kiểm cách ly | Giữ chỗ, xác minh actor, đích và hash. Callback chạy ngoài giao dịch SQLite. Kiểm khóa Pipeline thực tế ở T4.B | T2.G và hợp đồng T3.C |
| T4.B · BE và QA | [35 ca ngoại tuyến](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/matrix8.log) | Chuyển một đợt mọi tuyến có tệp, gồm tạo, APPEND, N9, feedback và tệp Telegram. Render v2, board, refresh, phục hồi v1/v2, không còn upload Release | T4.A, đối soát cũ |
| T4.UI · Admin, BE và QA | Đã chạy thử | Lịch sử GĐ1, công cụ, quyết định, từng mục tiêu, bằng chứng và ticket. Chỉ đọc. [Plan §8.6](../02-engineering/code-repro-runtime/plan.md#admin-history) | T4.A, ghép biên nhận T4.B trước T5 |

**Hợp đồng giao việc theo /feature** — Ghi mã, SHA nền, vùng tệp được sửa, đầu vào, điều cấm, điều kiện đạt, ca QA, người kiểm và đầu ra vào hồ sơ lượt chạy trước khi giao. Người viết trả diff, kết quả test và phần còn thiếu. Hai lượt kiểm độc lập đối chiếu chức năng và an toàn/bằng chứng, nêu lỗi theo file và dòng. Điều phối viên cập nhật trạng thái và lưu biên nhận. Không để người viết tự ký duyệt. Không commit, push hoặc đổi dịch vụ trong lượt tài liệu.

### 3.1 Bàn giao T3.M2

- [x] Gắn từng mục tiêu với dữ kiện, quyền, phiên bản, SHA và nguồn đã kiểm. Dùng lại Knowledge, CaseTools, CodeGraph và Git.
- [x] Kiểm kết quả Code Repro nếu có. Phân biệt chưa tra, chưa đủ căn cứ và đã tra chưa thấy. Kiểm lại quyền khi phiên thay đổi.
- [x] Giữ lịch sử và mục tiêu không đổi khi có bổ sung. Chốt một bản xem trước đúng mẫu. [TC-29](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-29.json) và [TC-30](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-30.json).
- [x] Chuyển ca đủ điều kiện sang bản nháp QA. Không cấp quyền thực thi từ bản xem trước.
- [x] T3.M3 kiểm ca chưa có mẫu, phân tích và giao diện với bằng chứng thật trong phạm vi đã duyệt. Chưa mở đăng ticket.

### 3.2 Bàn giao T3.M3

- [x] Chốt gói trước khi nhận bốn đề bài độc lập với dữ liệu giả lập. Kiểm đổi thẻ, lọc tại chỗ, câu mơ hồ, đối chứng sai, vai và quyền. [Dấu vết gọi công cụ](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-22.json).
- [x] Diễn tập ba UID thật, ba việc mỗi lô gồm APPEND và ba lần ngắt. [Ảnh](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA/FEATURE.md) và [kiểm biên nhận](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/audit.log).
- [x] Kiểm riêng phục hồi khi mất tiến trình ở các bước, có hoặc chưa có biên nhận. [Kết quả](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/crash.log).
- [ ] Trước vận hành xác minh adapter lấy tham chiếu từ nguồn Webapp đúng gói, quyền hiện hành, ngân sách model xuyên phiên, mất toàn bộ điều phối và kiểm lại trên môi trường được cấp riêng. Bài này còn dùng người chuyển lời gọi mô hình và nguồn thử. T4.A giữ quyền ghi đóng đến khi được duyệt.

### 3.3 T4.A, T4.B và T4.UI

- [x] T4.A cách ly. Giữ chỗ từng tệp và lần gửi. Kiểm SHA, actor, đích, nội dung, hai kết nối, phiên cũ, URL và kết quả hiển thị. [Ma trận 26 tổ hợp](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/matrix.json).
- [x] T4.B cách ly. Gỡ ghi Release. Đã ghép trình soạn thảo, quyền, hạn mức, các caller và lịch sử cũ. Kiểm callback ngoài khóa, phiên hết hạn và chống gửi lặp. Đã thử đường T3.C tới hai editor. [Bản vá 17](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/17-Listener-Editor-Admin.patch).
- [x] [Trước T5 · bản 18](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/18-Listener-Pre-T5.patch) trên gw-01. N9, bổ sung bình luận và mở lần tái diễn qua Chromium giả lập. Giữ ảnh đúng nguồn, khóa sai đích, kiểm quota, tranh chấp và khôi phục nhiều tiến trình. [Kết quả](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/pre-t5/routes-final.log).
- [x] T4.B supervisor cách ly. [Bản 19](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/19-Editor-Supervisor.patch) và [biên bản](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Supervisor/README.md). Kiểm vòng đời unit thật, khóa theo DB, 8 lượt tranh phục hồi, ngắt cả nhóm khi chờ HTTP, dừng lần hai ở QA và từ chối biên nhận cũ. Hai ticket khác đích trên cùng DB vẫn xử lý độc lập sau khi nhả suất.
- [x] T4.B kiểm tài khoản dịch vụ trong môi trường tạm. [UID 994 trên gw-01](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Service/README.md) đã đạt 14 ca, 2 bài bổ sung và kiểm giữ suất khi thiếu manager. Chỉ thử đích mô phỏng.
- [ ] **Trước khi bật dịch vụ** — [Đối chứng trực tiếp](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/service/plain.log) cho thấy UID 994 thiếu bus. Xác minh khả năng chạy dưới quyền tối thiểu và dừng an toàn của phương án được duyệt. Không tự cấp thêm quyền. Hoãn nghiên cứu vòng đời chuyên biệt trong khi nối luồng thử.

- [x] T4.B tích hợp bản 20. Nối editor mô phỏng qua Pipeline, kiểm cùng DB, tin gốc và phiên QA. Không mở factory live cho supervisor diễn tập. Đích chưa có biên nhận phải lấy từ nguồn tin cậy hoặc giữ đối soát.
- [ ] T4.B vận hành. Kiểm quyền, quota và loại tệp trên đích thật và chạy lại bài phục hồi trên bản cài được duyệt. Cần ghi có điều kiện trước khi cho sửa mô tả và biên nhận công bố v2 trước khi chuyển board. Giữ riêng lần tải thiếu URL. Chưa bật dịch vụ.
- [x] T4.UI.1 cách ly · BE — Bản đọc theo khóa ổn định, kiểm quyền phía máy chủ, dữ liệu cũ và trạng thái thiếu. Không suy luận lại.
- [x] T4.UI.2 cách ly · Admin — Mở từ batch và Nhật ký lượt. Tách code, trợ lý, quyết định, phiên bản, nhận việc, kết quả, tệp và ticket. So sánh APPEND.
- [x] T4.UI cách ly. [28 ảnh và bốn bộ kiểm](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Admin/FEATURE.md). Phiên Admin và DB thử, kiểm soát truy cập, liên kết theo nguồn.
- [x] T4.UI.3 cách ly. [TC-31 và phần đã kiểm TC-32–33](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md). 20 lượt Chromium, 96 ảnh. Đối chiếu hai APPEND, phân trang, tải lại, phiên, tình trạng ảnh và board.
- [ ] T4.UI.3 vận hành. Còn kiểm phạm vi sai vai, quyền tệp đã bị thu hồi, hết hạn, board thật và gói ứng viên.

## 4. Phase 3 · Testing & QA

- [x] QA.T4 phục hồi editor ngoại tuyến. [Ma trận và ảnh](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Supervisor/README.md) đối chiếu số lần gửi ở đích, biên nhận, đường đọc và tranh chấp. Tình trạng mới của A-2, A-4, T-1 và P-1 được ghi riêng tại đây.

- [x] [T3.M3 kiểm lại](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/UID/receipts.json). 9 lượt, 3 ca âm, ngắt Listener tại ba chặng, ba UID tạm. Gói tác nhân khớp từng tệp với bản đã thử. Đây là môi trường diễn tập.
- [x] [T4 ngoại tuyến](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md). Kiểm lại 35 ca editor và 3 tuyến từ Pipeline. Kiểm trước và sau khi đọc lại, hai lần mở lại SQLite, chặn board sai đích.
- [ ] Khi chuẩn bị T5, phân loại [11 phát hiện](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md) theo ảnh hưởng tới luồng chung. Ghi bằng chứng và lý do với phần hoãn.

- [x] **QA.T3.M · diễn tập trên gw-01** — TC-21–24 và TC-27–30. Đổi loại trên cùng màn, thay mục tiêu, bổ sung một phần. Kiểm ca chưa từng gặp sau khi khóa gói. Không thay đổi gói để đạt ca kín.
- [ ] **QA.T5.M** — TC-25 và diễn tập TC-26, thử rút quyền, thiếu công cụ, lệch gói, phục hồi đúng đích. Không cho qua chỉ vì số mã đầy đủ.

- [ ] **QA.T3** — Hai transport trên DB tạm, bài âm trước khi có kết quả cuối, lỗi thiếu hàng, tranh chấp sát hạn, epoch cũ, khôi phục sau restart. TC-01–03, 05–06, 08, 12, 18–20 và POS-A–D.
- [ ] **QA.T4** — TC-04, 08–11, 13, 15–19. Bảo toàn byte v1/v2, kiểm cả tệp bắt buộc và tùy chọn. APPEND chỉ đổi kết luận chạy thật phải tạo đúng một Evidence mới nếu đủ quyền. Mất phản hồi sau gửi thì đối soát trước.
- [ ] **QA.T4.UI** — Đối chiếu TC-31–33 với API và DB nguồn. Chỉ chuyển T5 sau khi có kết quả.
- [ ] **QA.T5** — Chạy toàn bộ TC-01–20 theo phạm vi được phép, gồm TC-07 ở môi trường giả và TC-14 bằng bàn phím trên GitHub thật. Lưu chứng cứ từng ca, P1 có kết quả hoặc ngoại lệ. Thử thêm lượt thứ tư tại ranh giới chờ.
- [ ] **Review độc lập** — Chốt 11 phát hiện Plan. A-1/2, T-1/3, P-1/2 thuộc hàng đợi và POS. A-3, Q-1/2, T-2 thuộc đường ghi. A-4 thuộc đóng gói. Không đóng phát hiện chỉ nhờ mô phỏng.

## 5. Phase 4 · Deployment và P3 chung

T5 do QA và vận hành phụ trách sau nghiệm thu Plan §10. Kiểm cả ba loại, ngữ cảnh Feature và các tuyến GĐ1 còn lại. Phân quyền theo từng môi trường và mục đích.

- [ ] **T5.M trước GO** — Đối chiếu bản phát hành, phiên bản tool, quyền thực và các biên nhận độc lập. Bất kỳ P0 bắt buộc nào chưa đạt đều chặn phát hành.
- [ ] Ghim SHA, wheel, Node, Playwright, Chromium, hash kit và cấu hình đã lọc. Rà TG-24, TG-27, TG-30 đến TG-34, template, policy checker và gói cài. Smoke bằng tài khoản đúng quyền trên gw-01 độc lập với máy cá nhân.
- [ ] GĐ1 đối chiếu [tám mục P3](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs/03-qa/code-repro-noissue_qa_261205_v1.0.0.md#L341-L359), kết quả P0, bảng chấm dev, quyền đọc SHA mới, ba cây source, B5, pack dự phòng, canary có quyền và rollback.
- [ ] GĐ2 đối chiếu QA §6, xác minh không ghi nghiệp vụ Prod, thử mất phản hồi ở ranh giới chọn tệp, gửi bài và đổi board. Đọc lại từ QA, xác nhận không lộ dữ liệu và không gửi lặp.
- [ ] Diễn tập tắt tiếp nhận runtime, dừng chọn tệp, giữ đối soát đang dở. Khôi phục bằng bản đọc v1/v2. Nếu lỗi quyền, gửi trùng hoặc lộ dữ liệu thì dừng khâu liên quan, giữ biên nhận và báo Owner.
- [ ] **Quyết định phát hành** — Reviewer xác nhận GATE 0b và P3 chung trên đúng gói. Owner cấp GO riêng.
- [ ] **T5.M sau GO** — Hoàn tất TC-26. Lệch gói hoặc quyền phải dừng nhận GĐ2 và giữ đối soát.
- [ ] **Theo dõi 14 ngày** — Đo K1–K5, lý do dừng và số tin chưa ánh xạ. Nhóm theo module khi có dữ liệu.

## 6. Dependencies & Blockers

Ưu tiên [§1](#assistant-qa) cho kho công cụ QA. Giữ §2.1–2.2 để tra mốc cũ. Trước khi ghi thật cần phạm vi riêng cho đích, tài khoản, phiên, dữ liệu và giới hạn. Các lần điều phối dưới đây là lịch sử của mốc chuẩn bị.

**Mẫu ghi nhận** — Mã việc · ngày giờ ICT · vai và người quyết định · phiên bản tài liệu hoặc SHA/wheel · kết quả · đường dẫn bằng chứng · điểm còn mở. Bổ sung theo từng lượt, giữ nguyên lịch sử.


## 7. Phê duyệt và lịch sử

Owner duyệt bộ hồ sơ ngày 13/12. Rà soát độc lập phát hiện hai điểm cần kiểm ở T3.C gồm tránh dùng DOM giả và đọc giờ sau khóa. Chưa ký nghiệm thu hoặc mở quyền mới cho kho công cụ QA.

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

| Phiên bản | Ngày | Giờ VN | Người soạn | Thay đổi | Duyệt |
|---|---|---|---|---|---|
| v1.0.19 | 2026-12-17 | 11:22 | Codex · AlexChu | Bổ sung kiểm nhật ký từng lượt chụp Bug vào QA-2 của PR #74. | Chờ nghiệm thu trên bản cài |
| v1.0.24 | 2026-12-17 | 19:50 | AlexChu | T4. Cho phép tra mã rồi kiểm giao diện cùng phân hệ. Lưu kết quả từng bước và chỉ cập nhật một lần cho mỗi phiên bản. | Chờ nghiệm thu |
| v1.0.23 | 2026-12-17 | 19:02 | AlexChu | T3. Đăng ký hai công cụ QA từ mã, giữ nguyên quyền và giới hạn. | Kiểm schema, mã lượt, tài liệu và đối soát. |
| v1.0.22 | 2026-12-17 | 18:34 | AlexChu | T1–T2. Dùng hướng dẫn theo bước và một danh mục đã kiểm. | Giữ điều kiện kiểm quyền và biên nhận. |
| v1.0.21 | 2026-12-17 | 14:04 | Codex · AlexChu | Kiểm kịch bản Webapp, quyền chuẩn bị dữ liệu và đối soát. | Duyệt thực hiện khi đạt kiểm tra |
| v1.0.20 | 2026-12-17 | 11:42 | Codex · AlexChu | Một lượt chọn công cụ theo yêu cầu sau GĐ1. | Duyệt triển khai sau kiểm tra |
| v1.0.18 | 2026-12-17 | 10:56 | Codex · AlexChu | Phạm vi QA-2 cho chủ đề mới. | Duyệt thử sau kiểm tra |
| v1.0.17 | 2026-12-17 | 10:01 | Codex · AlexChu | Thay phạm vi riêng Bug bằng một lần gọi cho mọi loại ticket GĐ1. | Chưa GO |
| v1.0.16 | 2026-12-17 | 09:49 | Codex · AlexChu | Bàn giao kho riêng và hợp đồng gọi bằng mã hồ sơ. Phân biệt chuẩn bị, kết nối và nghiệm thu. | Chưa GO |
| v1.0.15 | 2026-12-17 | 08:51 | Codex · AlexChu | Chia việc theo Plan 1.0.23, từ kiểm kê công cụ đến thử Bug ngoài POS và đối soát cùng issue. | Chưa GO |
| v1.0.14 | 2026-12-15 | 13:02 | Codex · AlexChu | Chốt bước mô phỏng của Bug. Giữ lại nghiệm thu có quyền và điều kiện phát hành. | Chưa GO |
| v1.0.13 | 2026-12-15 | 12:25 | Codex · AlexChu | Đặt kiểm một Bug đầu cuối lên trước hạ tầng mở rộng. Chỉ bắt đầu Feature và Feedback sau khi nghiệm thu Bug. | Chưa GO |
| v1.0.12 | 2026-12-15 | 11:59 | Codex · AlexChu | Kiểm UID dịch vụ với bản 19. Phân biệt cấu hình hiện tại và phiên tạm, giữ NO-GO. | Chờ duyệt |
| v1.0.11 | 2026-12-15 | 11:33 | Codex · AlexChu | Bản 19. Kiểm supervisor Playwright và phục hồi đồng thời trên gw-01. Chưa GO. | Chờ duyệt |
| v1.0.10 | 2026-12-15 | 10:56 | Codex · AlexChu | Điều kiện trước T5. Kiểm luồng bổ sung, trạng thái tệp, giới hạn và bằng chứng trên gw-01. | Chờ duyệt |
| v1.0.9 | 2026-12-15 | 10:22 | Codex · AlexChu | Bản thử T4.B và T4.UI, bằng chứng và phần điều kiện trước T5. | Chờ duyệt |
| v1.0.8 | 2026-12-15 | 08:52 | Codex · AlexChu | Ghi phạm vi T4.A cách ly. Phân việc T4.UI và phụ thuộc T5. | Chờ duyệt |
| v1.0.7 | 2026-12-15 | 02:09 | Codex · AlexChu | Ghi kết quả M3, giới hạn diễn tập và việc còn mở khi vận hành. | Chưa GO |
| v1.0.6 | 2026-12-15 | 01:29 | Codex · AlexChu | Hoàn tất M2 phạm vi tích hợp và xem trước. M3 còn kiểm vận hành. | Chưa GO |
| v1.0.5 | 2026-12-15 | 00:55 | Codex · AlexChu | Hoàn tất hai đầu việc T3.M1 trên bản cách ly. Giữ trạng thái chưa bật. | Chưa GO |
| v1.0.4 | 2026-12-15 | 00:12 | Codex · AlexChu | T3.M nhận phân loại GĐ1, lập kế hoạch theo từng mục tiêu, một chủ thể ghi. | Chờ duyệt |
| v1.0.3 | 2026-12-14 | 23:57 | Codex · AlexChu | Ưu tiên hợp đồng công cụ và kiểm quy trình bằng ticket chưa có mẫu. | Chờ duyệt |
| v1.0.2 | 2026-12-14 | 10:27 | Codex · AlexChu | Ghi mốc dừng. Thêm T3.M1–M3 và T5.M với trách nhiệm, phụ thuộc, NO-GO và điều kiện xác nhận sau bật. | Chờ kiểm trên bản ứng viên |
| v1.0.1 | 2026-12-13 | 14:28 | Codex · AlexChu | Ghi nhận quyết định Owner, cập nhật C1–C6 và công việc còn lại. | Ghi nhận sau duyệt, chưa nghiệm thu |
| v1.0.0 | 2026-12-13 | 03:02 | Codex · AlexChu | Phân rã T2.G, T3.P, T3.C, T4, T5. Gắn phụ thuộc, người chốt, ca QA và điểm dừng. | Chờ duyệt |
