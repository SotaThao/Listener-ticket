---
type: doc
title: "Master GĐ2 · Từ yêu cầu đến ticket"
status: draft
area: platform
created: 2026-12-04
owner: AlexChu
updated: 2026-12-17
version: "1.0.21"
plan_status: active
approved_baseline: "1.0.6"
approved_on: 2026-12-04
approved_by: "Owner AlexChu"
---

# Master GĐ2 · Từ yêu cầu đến ticket

## Metadata
- **Feature ID**: noissue
- **Branch Name**: đối chiếu [#72](https://github.com/SotaThao/Listener-ticket/pull/72) và [#73](https://github.com/SotaThao/Listener-ticket/pull/73). Kho công cụ QA trên [#76](https://github.com/SotaThao/Listener-ticket/pull/76).
- **File Naming Convention**: `code-repro-runtime-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-04 10:12
- **Last Updated**: 2026-12-17 10:01 ICT
- **Current Version**: v1.0.21
- **Author**: Claude (harness AlexChu)
- **Status** — Đang chuẩn bị kho công cụ và skill QA trên gw-01. Chưa nghiệm thu hoặc GO cho thay đổi này.
- **Approved By**: Owner AlexChu (04/12/2026, xác nhận lại 13/12/2026 cho v1.0.6)
- **Kế thừa**: Master Doc GĐ1 `code-repro-noissue_master_261202_v1.0.0.md` (dòng "GĐ2 — Tái hiện bằng chạy app thật với tài khoản test: định hướng, chưa thiết kế")

[Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

> **Mọi loại ticket GĐ1 dùng chung một luồng.** Với `READY` và `APPEND` hợp lệ, Assistant có thể tra mã, kiểm giao diện trực tiếp hoặc tra mã rồi kiểm giao diện trong cùng phân hệ. Tối đa hai công cụ cho một phiên bản yêu cầu. Harness kiểm theo loại gốc gồm Bug, Task và Feedback. Đề xuất `/feature` giữ ngữ cảnh tính năng trong Feedback. Chỉ Bug có kết luận tái hiện. [Việc kế tiếp](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md#assistant-qa) · [Nghiệm thu](../02-engineering/code-repro-runtime/plan.md#accept-bug).

> **Mốc lịch sử ngày 13/12/2026** — Hướng B giữ SQLite và quyền điều phối ở Listener. Mọi job chạy trên `gw-01`. T3.P đã thử POS ngoại tuyến. Owner đã duyệt hồ sơ và P01–P08. Tiếp tục xác minh C2–C6 trước T3.C. Chưa bật chạy thật, đăng GitHub hay pilot.
>
> **Nghiệm thu chung** — Owner xác nhận [Tasks GĐ1, dòng 186–191](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs/04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md#L186-L191). P3 cho cả hai giai đoạn đặt trước go-live. Các điều kiện pilot thuộc giai đoạn phát hành. Lượt tích hợp cách ly theo Tasks §1 không yêu cầu quyền pilot.

**Trước T5 · 15/12** — [Bản 18](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/18-Listener-Pre-T5.patch) đã kiểm đường tạo ticket tái diễn, phản hồi có ảnh, giới hạn tệp, dừng tiến trình và [nhật ký chỉ đọc](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md) trên gw-01. Còn các điều kiện vận hành tại [Tasks mục 3.3](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md). Chưa cấp GO. Không thay đổi cách tiếp nhận bug, công việc, đề xuất tính năng và góp ý từ GĐ1.

**T4.B · bản 19** — [Diễn tập phục hồi](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Supervisor/README.md) đã xác minh không tải lại ảnh hoặc gửi lại bài chưa rõ kết quả khi Listener, trình giám sát và trình duyệt cùng dừng. [Tasks mục 3.3](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) tách phần đã kiểm khỏi các quyền vận hành còn thiếu. Giữ kết quả tại thời điểm đo và quyết định NO-GO.

## 1. Feature Overview

### Problem Statement

GĐ1 đã xác định loại ticket. Assistant có thể tra mã, kiểm giao diện trực tiếp hoặc tra mã rồi kiểm giao diện trong cùng phân hệ. Tối đa hai công cụ cho một phiên bản yêu cầu. Harness chọn cách kiểm theo mục tiêu, giữ nguồn và trả đúng mẫu.

### Business Context

Owner (04/12/2026): *"Feedback trên môi trường Production, nếu chạy trên test/staging thì không tái hiện đúng yêu cầu."* Ticket có ảnh chụp từng bước, chỗ lỗi được khoanh đỏ, kèm request/response và lỗi console giúp team xử lý ngay, và phân biệt rõ "đã thấy lỗi thật" với "chỉ nghi ngờ từ code".

### Goals & Objectives
- **G1** — Nhận đúng loại, chủ đề và phiên bản từ GĐ1. Lập kế hoạch theo mục tiêu, chỉ tạo ca giao diện khi cần quan sát.
- **G2** — Đưa đúng nội dung và căn cứ cho dev, QA và PM theo loại gốc. Cập nhật phần bị tác động khi có bổ sung.
- **G3** — Trên Production chỉ **xem và thao tác giao diện**; không bao giờ thực hiện thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn hay thao tác ghi tương tự — chặn bằng code, không dựa vào lời dặn. Các luồng đó tái hiện trên **Staging** (mặc định) hoặc **Test** theo yêu cầu.
- **G4** — Phân biệt đã quan sát, chưa thấy và chưa đủ bằng chứng. Mỗi tin có kết quả hoặc lý do chờ truy được bằng mã lượt.

## 2. Scope

### Phạm vi Webapp khi go-live

- **Tiếp nhận và thực hiện** — Mọi module Webapp và mọi loại ticket hợp lệ. GĐ1 quyết định loại, chủ đề, trạng thái và đích. `APPEND` kế thừa loại gốc và chỉ kiểm phần thay đổi. Không chờ thử hết 95 mã.
- **Trách nhiệm** — Assistant gọi `code_repro` hoặc `process_case` theo mục tiêu. Harness tra căn cứ, nạp skill theo nhu cầu, phân tích hoặc quan sát rồi tổng hợp theo loại. Listener quản lý biên nhận và là bên duy nhất quyết định công bố.
- **Công bố** — Chỉ cập nhật phần tương ứng với mẫu gốc trên cùng issue được phép. Dùng Playwright, đính bằng chứng đúng lượt khi cần và đọc lại qua phiên QA riêng. Giữ nguyên phần của người dùng, không tạo issue hay comment GĐ2 trùng. Không dùng GitHub Release.

### Luồng ưu tiên

Telegram → GĐ1 xác nhận loại và nguồn → Assistant chọn tối đa hai công cụ → Harness kiểm theo mục tiêu → Listener giữ kết quả, cập nhật đúng issue nếu đủ quyền → QA đọc lại → Admin tra cứu.

[Plan §8.1](../02-engineering/code-repro-runtime/plan.md#qa-tester) mô tả hợp đồng. [Plan §10](../02-engineering/code-repro-runtime/plan.md#accept-bug) kiểm Bug ngoài POS, Task, Feedback, Feature và tin bổ sung. Thử cách ly trước khi thử trên đích được cấp phép.

### Nhánh kiểm giao diện và công bố khi đủ điều kiện

Các yêu cầu về phiên, môi trường, ảnh và trạng thái tái hiện chỉ áp dụng cho bước có chạy thực tế. Các luồng ghi trong môi trường thử và App là phạm vi mở rộng, cần quyền riêng.
- **Chọn môi trường** (R4, R8): lỗi thao tác / vị trí UI/UX / hiển thị ⇒ **Production**. Luồng có thao tác ghi bị cấm trên Prod (thanh toán, chuyển tiền, tạo đơn, lịch hẹn…) ⇒ **Staging** (mặc định) hoặc **Test** nếu case/yêu cầu chỉ rõ. Một case có thể chạy hai chặng: xem trên Prod, phần ghi trên Staging/Test; Evidence ghi rõ chặng nào chạy ở đâu. Chỉ các môi trường có cấu hình và tài khoản trong `.env`.
- **Tài khoản theo môi trường × vai**: một file `.env` root-owned trên gw-01 (Owner tạo, tài khoản Prod do Owner cấp riêng), ví dụ `PROD_MERCHANT_*`, `STAGING_CUSTOMER_*`, `TEST_ADMIN_*`. Runner chỉ nạp đúng bộ của môi trường đang chạy. Mật khẩu không vào prompt, ticket, comment hay log.
- **Runner** — Kiểm Playwright bằng `e2e-setup` khi cần. Harness cung cấp thao tác trình duyệt và dùng `evidence` cho mốc chụp đã chọn. Nếu dùng flow JSON thì sinh từ ca của lượt đó, kiểm quyền từng bước và giữ dữ liệu nhạy cảm trong sandbox. Ghi rõ khi công cụ còn thiếu.
- **Webapp**: chạy trực tiếp bằng trình duyệt. **App (Capacitor)**: chạy bản web của app ở khung mobile (vd 390×844, user agent mobile); phần native ghi "cần kiểm trên thiết bị".
- **Công cụ** — Dùng lại Knowledge, CodeGraph, Git, skill QA, Playwright và kho bằng chứng. Giữ ngân sách P01–P03.
- **Bàn giao** — Mọi kế hoạch có quyết định GĐ1 làm gốc. Chỉ gắn `code_repro/v2` với nhánh có biên nhận tương ứng. Nội dung phân tích dùng đúng mẫu hiện có.
- **Status** — Chỉ áp quy tắc tái hiện cho bug. Task và feedback giữ cách xác định trạng thái của GĐ1.
- **Ghi phiên bản**: commit bot đọc + dòng "chưa xác định bản đang chạy". So sánh với bản deploy để phase sau (Q2 — Nexora chưa có endpoint phiên bản).

### Chính sách thao tác (Owner chốt 04/12/2026)

| Môi trường | Được phép | Cấm |
|---|---|---|
| **Production** | Đăng nhập, điều hướng, xem, mở/đóng, lọc/tìm, cuộn, nhập liệu không gửi, tái hiện lỗi **thao tác** và lỗi **vị trí UI/UX**/hiển thị | **Thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn**, và mọi thao tác ghi tương tự: sửa hồ sơ/cấu hình, gửi tin nhắn/SMS/email, xoá dữ liệu, xác nhận/huỷ giao dịch |
| **Staging** (mặc định cho phần ghi) / **Test** (khi yêu cầu chỉ rõ) | Như Prod **cộng** các luồng ghi để tái hiện: thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn… bằng tài khoản và dữ liệu của môi trường đó | Thao tác ra ngoài hệ thống thật (cổng thanh toán thật, SMS/email tới người thật) — Staging: đã có sandbox, thao tác như người dùng (Q7). Test: chưa xác nhận sandbox ⇒ luồng tiền trên Test bị chặn |

Cưỡng chế bằng code trong runner (Engineering Doc chốt chi tiết): trên Prod chặn mọi request API **không có trong danh sách API được phép** (Q5; đăng nhập có tên trong danh sách) và denylist phần tử/nhãn hành động (thanh toán, chuyển, xác nhận, đặt lịch, tạo đơn…); allowlist domain theo từng môi trường; inject state bằng `page.evaluate` không tính là tái hiện. Trên Prod gặp bước bị chặn ⇒ dừng chặng Prod, chuyển phần còn lại sang Staging (hoặc Test theo yêu cầu); môi trường đó không cấu hình được ⇒ "Không chạy được — thao tác bị cấm trên Prod", Evidence ghi các bước để người tái hiện.

### Admin UI · đối chiếu một yêu cầu từ đầu đến cuối

Trong [T4.UI](../02-engineering/code-repro-runtime/plan.md#admin-history), tra theo tin hoặc batch để đối chiếu quyết định GĐ1, ngữ cảnh Feature nếu có, công cụ, kết quả và biên nhận. Giữ dữ liệu cũ và chế độ chỉ đọc.

### Out-of-Scope
- Thao tác ghi trên **Production** (bảng trên); thao tác chạm hệ thống thật bên ngoài từ Staging/Test.
- Tính năng chỉ native (camera, push OneSignal, chia sẻ/chọn file hệ thống, cảm giác chạm trên máy thật); emulator Android/iOS — xét sau.
- Lách OTP/2FA/captcha (hiện Prod chưa có; nếu thêm sau ⇒ "Không chạy được — đăng nhập").
- Đo hiệu năng/tải; quét bảo mật.

## 3. Key Personas (Summary)

### Primary Users
- **Team dev/QA nhận ticket**: cần ảnh lỗi thật, bước tái hiện, request/response để sửa ngay.
- **Owner/người vận hành**: xem Status Todo/Define đáng tin hơn vì dựa trên lỗi thấy thật.

### Secondary Users
- **Người báo lỗi (khách/nhân viên qua Telegram)**: được xử lý nhanh hơn; không phải mô tả lại nhiều lần.
- **Assistant** — xác định nhu cầu từ GĐ1 và gọi đúng công cụ bằng mã hồ sơ được cấp.

## 4. Success Metrics (KPIs)
- **Điều kiện nghiệm thu** — Đối chiếu cả ba loại ticket với Plan §10 và QA §6, gồm hai phương pháp kiểm. Các trạng thái chưa đủ điều kiện giữ tuyến GĐ1. Kiểm điều kiện an toàn và GO tại Plan §8.5.
- **K1** — Giữ mục tiêu ≥ 60% riêng cho bug UI đủ điều kiện có kết luận đã thấy hoặc chưa thấy sau hai tuần. Đo riêng số Bug đã lập kế hoạch, đã tổng hợp và còn thiếu căn cứ.
- **K2** — **0** request ghi bị lọt trên Production (đo từ log chặn của runner; diễn tập có chủ đích ở cổng P3 GĐ2).
- **K3** — 100% ticket có phần chạy thật ghi môi trường, commit bot đọc + dòng chưa xác định bản đang chạy (Q2), vai tài khoản; 0 mật khẩu/token trong ticket/log.
- **K4** — Không đính trùng trong một lần công bố và không lấy ảnh sai lượt. So SHA-256, lượt, bước và biên nhận. Hai lần chụp độc lập có byte giống nhau cần đối chiếu nguồn gốc trước khi kết luận.
- **K5** — Thời gian chạy thật mỗi case ≤ 5 phút, tối đa 2 lần thử lại (Q3).

## 5. High-Level Timeline

**Mốc tiếp theo ngày 17/12** — [Tasks §1](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md#assistant-qa) nối công cụ với hồ sơ đã xác minh, kiểm chọn đúng cách xử lý và mẫu theo loại.

**Mốc lịch sử ngày 15/12** — [Bản 20 và biên nhận](../../.agent-tasks/evidence/gd2-bug-e2e-gw-01-20261215/handoff/README.md) nối GĐ1 với tái hiện, một issue và một comment mô phỏng trên cùng DB ở gw-01. Chưa thử xuyên suốt trên đích thật. Ưu tiên riêng Bug của đợt đó đã hết hiệu lực ngày 17/12.

| Mốc | Giá trị bàn giao | Trạng thái ngày 15/12 |
|---|---|---|
| T1 | Nền [`4c4c33a`](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs) và hồ sơ vận hành | Đã đối chiếu SHA. Còn kiểm gói, quyền và P3 |
| T2 | Đính tệp vào issue và comment | Đã thử PNG riêng trên #232. Còn phạm vi tệp khác và T4 |
| T3.P | Kiểm mẫu POS | Dùng làm hồi quy |
| T3.C | Hàng đợi, bằng chứng và phục hồi | Đã kiểm từng phần cách ly. Còn tích hợp nhiều ticket cùng kho |
| T3.M | Nhận bàn giao, tạo và cập nhật kế hoạch theo chủ đề | Đã diễn tập M1–M3 trên gw-01, chưa vận hành |
| T4.A | Biên nhận và chống gửi trùng | Đã kiểm cách ly trên gw-01 |
| T4.B | Chuyển đường ghi và đối soát | [35 ca editor cách ly](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/matrix8.log), chưa ghép dịch vụ |
| T4.UI | Lịch sử Admin | [Bốn kích thước](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Admin/FEATURE.md), còn kiểm quyền thực trong TC-33 |
| T5 | Gói, vận hành, khôi phục, P3 chung | Chờ kiểm vận hành T3.C, T3.M, T4.B, T4.UI, GATE 0b, reviewer độc lập và GO của Owner. Cần xác minh sau bật |

Đo K1–K5 trong 14 ngày sau khi bật. Tách kết quả từng loại. Tính Feature trong nhóm Feedback và theo dõi riêng theo ngữ cảnh. Chỉ tính K1 trên Bug đủ điều kiện.

## 6. Stakeholders & Responsibilities
- **Owner (quyết định, cấp tài khoản Prod, cài đặt sudo trên gw-01)**: Owner AlexChu.
- **Điều phối và quản lý hồ sơ** — AlexChu. Giao việc theo vai. Người kiểm độc lập với người thực hiện.
- **Executor**: chọn theo `ROLES.json`, hỏi Owner executor · model · effort trước mỗi lần gọi.
- **Reviewer GATE 0b**: `nx-reviewer` — bắt buộc (Production, credential, chặn thao tác tiền).
- **Kiểm bằng chứng**: `nx-evidence-auditor`.
- **Committer**: người.

## 7. Related Documents

Đợt 17/12 đồng bộ Plan 1.0.25, Tasks 1.0.17, Product 1.0.12, Engineering 1.0.12, QA 1.0.15, danh mục 1.0.4 và kho công cụ v2. Bằng chứng dưới `.agent-tasks` thuộc các gói bàn giao lịch sử.
- [Danh mục tra cứu Webapp](../04-tasks/code-repro-runtime-noissue_webapp-coverage_261214_v1.0.0.md) · [Plan §8.5](../02-engineering/code-repro-runtime/plan.md#webapp-go-live) · [Tasks T3.M và T5.M](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md)
- **Master Doc GĐ1**: `code-repro-noissue_master_261202_v1.0.0.md`
- **Engineering Doc GĐ1**: `../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md`
- **Tasks Doc GĐ1**: `../04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md` (O10 + cập nhật 04/12 về repo public)
- **Knowledge MCP**: `skill-repo-vlink/docs/knowledge-mcp/00-master/knowledge-mcp-noissue_master_261204_v1.0.0.md`
- **Skill và quy tắc tái dùng** — `qa-tester`, `test-generator`, `evidence`, `e2e-setup`, `harness/rules/evidence-discipline.mdc`
[Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

## 8. Changelog
| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---------|------|--------------|--------|-------------|-------------|--------|
| v1.0.21 | 2026-12-17 | 19:50 | AlexChu | T4. Cho phép tra mã rồi kiểm giao diện cùng phân hệ. Lưu kết quả từng bước và chỉ cập nhật một lần cho mỗi phiên bản. | Duyệt phạm vi T4 | Chờ nghiệm thu |
| v1.0.20 | 2026-12-17 | 19:02 | AlexChu | T3. Đăng ký hai công cụ QA từ mã, giữ nguyên quyền và giới hạn. | Owner duyệt T3 | Kiểm trước phát hành |
| v1.0.19 | 2026-12-17 | 10:01 | Codex · AlexChu | Mở luồng chung cho mọi loại ticket. Giữ loại gốc và ngữ cảnh khi bổ sung. | Chờ duyệt | Chưa GO |
| v1.0.18 | 2026-12-17 | 09:48 | Codex · AlexChu | Thu gọn vai trò Assistant vào xác định nhu cầu và gọi công cụ QA. Harness giữ các bước thực thi. | Chờ duyệt | Chưa GO |
| v1.0.17 | 2026-12-17 | 08:47 | Codex · AlexChu | Phân vai QA và Harness, gắn nghiệm thu ngoài POS với Plan 1.0.23 và Tasks 1.0.15. | Chờ duyệt | Chưa GO |
| v1.0.16 | 2026-12-15 | 13:02 | Codex · AlexChu | Bản 20 đã nối một Bug văn bản tới editor mô phỏng. Đích thật chưa mở. | Chờ duyệt | Chưa GO |
| v1.0.15 | 2026-12-15 | 12:25 | Codex · AlexChu | Tiếp tục với Bug end-to-end. Đồng bộ Product 1.0.11, Engineering 1.0.10, QA và Tasks 1.0.13, Plan 1.0.21 và danh mục 1.0.3. | Owner chốt phạm vi | Chưa GO |
| v1.0.14 | 2026-12-15 | 11:33 | Codex · AlexChu | Bản 19. Kiểm supervisor Playwright và phục hồi đồng thời trên gw-01. Chưa GO. | Chờ duyệt |
| v1.0.13 | 2026-12-15 | 10:56 | Codex · AlexChu | Điều kiện trước T5. Kiểm luồng bổ sung, trạng thái tệp, giới hạn và bằng chứng trên gw-01. | Chờ duyệt |
| v1.0.12 | 2026-12-15 | 10:22 | Codex · AlexChu | Bản thử T4.B và T4.UI, bằng chứng và phần điều kiện trước T5. | Chờ duyệt |
| v1.0.11 | 2026-12-15 | 08:52 | Codex · AlexChu | Bổ sung phạm vi Admin theo dõi GĐ1 và GĐ2. | Chờ duyệt | Đề xuất |
| v1.0.10 | 2026-12-15 | 00:10 | Codex · AlexChu | Mở phạm vi lập kịch bản theo quyết định GĐ1. | Chờ duyệt | Đề xuất |
| v1.0.9 | 2026-12-14 | 23:56 | Codex · AlexChu | Chuyển nghiệm thu sang hành vi xử lý ticket. | Chờ duyệt | Đề xuất |
| v1.0.8 | 2026-12-14 | 10:27 | Codex · AlexChu | Tạm dừng T3.C2 theo yêu cầu. Bổ sung T3.M và T5.M, chặn go-live nếu thiếu module Webapp. Đồng bộ hồ sơ và bảng nghiệm thu. | Yêu cầu Owner | Tạm dừng triển khai |
| v1.0.7 | 2026-12-13 | 14:28 | Codex · AlexChu | Ghi nhận Owner duyệt hồ sơ và thông số thử. Giữ P3 trước go-live. | Owner duyệt v1.0.6 | Đang chuẩn bị |
| v1.0.6 | 2026-12-13 | 02:53 | Codex · AlexChu | Đồng bộ B, gw-01, editor, Status v2, T3.P và các mốc duyệt. | — | Chờ rà soát |
| v1.0.5 | 2026-12-13 | 01:12 | Codex · AlexChu | Đồng bộ mốc nghiệm thu chung theo Tasks GĐ1 và xác nhận của Owner ngày 13/12. Giữ các điều kiện khác. | Owner AlexChu | Mốc P3 đã chốt |
| v1.0.0 | 2026-12-04 | 10:12 | Claude (AlexChu) | Bản nháp đầu theo quyết định Owner 04/12/2026 | — | Draft |
| v1.0.1 | 2026-12-04 | 10:20 | Claude (AlexChu) | R8 (phần ghi chạy Staging mặc định / Test); chốt Q1, Q3, Q4, Q5, Q7 (Staging), Q8; Q2, Q6 còn mở | — | Draft |
| v1.0.2 | 2026-12-04 | 10:26 | Claude (AlexChu) | Chốt Q2 (so phiên bản để phase sau) và Q6 (Status v2, tách UI/UX vs logic khi chỉ dựa vào code); chuyển Review chờ duyệt | — | Review |
| v1.0.3 | 2026-12-04 | 10:29 | Claude (AlexChu) | Owner duyệt ("Duyệt cả hai"); plan_status accepted | Owner AlexChu | Approved |
| v1.0.4 | 2026-12-04 | 10:39 | Claude (AlexChu) | Đồng bộ chữ với quyết định Owner đã chốt (Q2 phiên bản để phase sau, Q3 trần, Q5 allowlist API, Q7 sandbox Staging/Test, Status v2 đã chốt); link Product Doc. Không có quyết định mới | — | Approved |

## 9. Approval & Sign-off
- [x] **Owner**: Owner AlexChu - Date: 2026-12-04
- [x] **Owner ngày 13/12/2026** — “tôi duyệt và tiếp tục thực hiện theo workflow”. Áp dụng cho Master 1.0.6, Product 1.0.2, Engineering, QA và Tasks 1.0.0, Plan 1.0.11.
- [x] **Giới hạn kiểm thử đã duyệt** — Một suất Nexora, một suất GitHub độc lập, tối đa 15 phút chờ runtime, 5 phút chạy gồm tối đa 2 lần thử lại. Ảnh hợp lệ lưu 7 ngày sau đối soát cuối. Giữ riêng các ca chưa rõ.
- [x] **Lịch sử ngày 15/12/2026** — Từng ưu tiên riêng Bug. Phạm vi này được thay thế ngày 17/12.
- [x] **Phạm vi ngày 17/12/2026** — Owner yêu cầu áp dụng cùng luồng cho các phân loại khác. Không tự cấp quyền chạy hoặc ghi thật.
- [ ] **Go-live Webapp** — Kiểm quy trình, cấu hình thực nạp, P3 chung, GATE 0b và GO riêng cho đúng gói. Dừng nhận GĐ2 nếu sai quyền hoặc không thể đối soát.
- [ ] **Quyền thật** — Phê duyệt tài liệu không thay GATE 0b, cấp quyền thử GitHub, mở Production hay GO pilot.
- [ ] **Reviewer GATE 0b**: `nx-reviewer` - Date: —

## 10. Notes & Assumptions

### Quyết định Owner (04/12/2026)

| # | Nội dung | Owner chốt |
|---|---|---|
| R1 | Môi trường tái hiện | "Feedback trên môi trường Production, nếu chạy trên test/staging thì không tái hiện đúng yêu cầu." ⇒ chạy đúng môi trường của feedback, mặc định Prod |
| R2 | Tài khoản | "Tài khoản trên các môi trường Prod/Staging/Test sẽ được lấy ra từ .env và đúng với từng môi trường"; "Tài khoản prod sẽ được cung cấp riêng" |
| R3 | Runner | "Runner sẽ chạy theo đúng môi trường cần tái hiện và chạy playwright dùng nguyên kit evidence" ⇒ gw-01 cần node |
| R4 | Thao tác trên Prod | "Trên prod chỉ xem và tái hiện các task như thao tác, lỗi vị trí UI/UX, không thực hiện các phần thanh toán, chuyển tiền, tạo đơn hay lịch hẹn,..." |
| R5 | Ảnh có dữ liệu thật | "Dữ liệu thật trong ảnh cho phép upload lên repo hiện tại vì sẽ đóng repo khi deploy lên repo Prod" |
| R6 | Repo ticket | "Repo hiện tại cứ public, sau khi chuyển deploy sẽ tự động chuyển private" |
| R7 | Đăng nhập Prod | "Hiện tại chưa có OTP hay 2FA hoặc captcha" |
| R8 | Phần không làm trên Prod | "Các phần khác sẽ được tái hiện ở Staging hoặc Test tùy yêu cầu (default là Staging)" |

**Giới hạn R5** — Quyết định ngày 04/12 ghi nhận mức chấp nhận rủi ro. Trước mỗi lần chọn tệp cần kiểm repo, quyền xem và quyền đăng. Tệp có thể đã rời máy khi vừa chọn. Chuyển repo sang private sau đó không thu hồi được bản đã lưu. Đề xuất tắt `allow_public_media` mặc định, giảm quyền tài khoản, che dữ liệu trước khi lưu, chặn ảnh chưa đạt. Tệp bắt buộc bị chặn phải giữ ca để xử lý.

### Trả lời của Owner ngày 04/12 và giới hạn áp dụng

| # | Câu hỏi | Trạng thái (04/12/2026) |
|---|---|---|
| Q1 | URL Webapp, App (bản web), API của từng môi trường | **Chốt:** Owner đưa URL vào `.env` chung với tài khoản; runner lấy allowlist domain từ đó |
| Q2 | Cách biết phiên bản đang deploy trên môi trường chạy | **Chốt:** "Sẽ có verified ở phase sau. Phase hiện tại là nhận yêu cầu và tái hiện đúng." ⇒ GĐ2 ghi commit bot đọc + "chưa xác định bản đang chạy"; so phiên bản để phase sau (kiểm nhanh 04/12: BE/FE Nexora chưa có endpoint/biến version) |
| Q3 | Trần thời gian, số lần chạy lại | **Chốt:** 5 phút mỗi case, chạy lại tối đa 2 lần |
| Q4 | Báo đội vận hành Nexora về tài khoản bot | **Chốt:** đã báo |
| Q5 | Cách chặn trên Prod | **Chốt: theo danh sách API** được phép (allowlist từng endpoint, không chỉ theo method); request ngoài danh sách bị chặn. Danh sách dựng từ controller BE trong danh mục module, Owner duyệt |
| Q6 | Status v2 | **Chốt** — bảng "Status v2" dưới đây |
| Q7 | Sandbox | **Chốt Staging:** "Staging đã có sẵn sandbox nên cứ thao tác như người dùng". **Test chưa xác nhận** ⇒ luồng tiền trên Test bị chặn như Prod cho tới khi Owner xác nhận |
| Q8 | Dọn dữ liệu bot tạo | **Chốt:** không dọn, để verify dễ; dữ liệu bot tạo đánh dấu bằng tiền tố trong tên/ghi chú |

### Status v2 (Owner chốt 04/12/2026)

| Chạy thật | Đọc code | Status |
|---|---|---|
| **Tái hiện được** | bất kỳ | **Todo** |
| Không tái hiện được | Khớp/Đã định vị, tin cậy ≥ Trung bình | **Define** |
| Không tái hiện được | Yếu / không thấy | **Define** |
| **Không chạy được** (môi trường, đăng nhập, native, thao tác bị cấm) | chỉ dựa vào code | Lỗi **UI/UX** hoặc chưa phân loại → **Define**. Lỗi **logic** → **Todo** nếu Khớp/Đã định vị với tin cậy ≥ Trung bình, còn lại **Define** |

Phạm vi: **chỉ GĐ2**. Owner 04/12/2026: "GĐ1 tạm thời không sửa gì cả, tập trung triển khai giai đoạn 2 để golive." ⇒ luật Status GĐ1 (Khớp/Đã định vị, tin cậy ≥ Trung bình ⇒ Todo) giữ nguyên; `status_target` của GĐ1 không đổi.

Owner: "Như 4 đề xuất của bạn không cần thay đổi. Nếu chỉ dựa vào code thì Define cho các tính năng UI/UX, nếu về logic có thể Todo." Phân loại UI/UX hay logic phải do host kiểm được (vd trường `issue_kind: ui|logic` trong contract, đối chiếu với file/dòng đã chứng minh: component/style FE ⇒ ui; handler/service/API BE hoặc logic FE ⇒ logic) — Engineering Doc chốt.

### Rủi ro
- **Lọt thao tác ghi trên Prod**: allowlist API từng endpoint (Q5) + denylist nhãn thao tác + diễn tập bắt buộc ở T5; reviewer GATE 0b.
- **Lệch phiên bản**: chưa đọc được bản deploy (Q2) ⇒ Evidence ghi commit bot đọc + "chưa xác định bản đang chạy"; người đọc ticket không coi kết luận code là chắc chắn cho bản đang chạy.
- **UI chập chờn** ⇒ "Không tái hiện được" giả: chạy lại có giới hạn, tách "chưa chạy được" khỏi "không có lỗi".
- **Ảnh dữ liệu thật trên repo public** (R5): xem ghi chú ở trên.
- **Đăng nhập tự động bị coi là bất thường**: Q4.
- **Gói chạy trên gw-01** — Đã smoke trong môi trường thử. Cần kiểm bản cài, user riêng, quyền mạng, lưu trữ và phục hồi trước pilot.

### Giả định
- Tài khoản Prod của bot là tài khoản riêng do Owner cấp, không phải tài khoản của nhân viên hay khách.
- `.env` chỉ root và user sandbox runner đọc được; bot/agent nhận kết quả, không nhận mật khẩu.
- Ảnh và log đã lọc lưu theo lượt trên gw-01. Chỉ các tệp được phép mới đi qua Playwright sau khi đối chiếu nguồn và quyền.
