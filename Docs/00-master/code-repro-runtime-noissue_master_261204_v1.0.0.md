---
type: doc
title: "Master Document: Code-repro GĐ2 — tự tái hiện trên app chạy thật và chụp evidence"
status: current
area: platform
created: 2026-12-04
owner: AlexChu
plan_status: accepted
approved_on: 2026-12-04
approved_by: "Owner AlexChu"
---

# Master Document: Code-repro GĐ2 — tự tái hiện trên app chạy thật và chụp evidence

## Metadata
- **Feature ID**: noissue
- **Branch Name**: chưa tạo (code GĐ2 bắt đầu sau khi GĐ1 qua P3)
- **File Naming Convention**: `code-repro-runtime-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-04 10:12
- **Last Updated**: 2026-12-04 10:39
- **Current Version**: v1.0.4
- **Author**: Claude (harness AlexChu)
- **Status**: Approved
- **Approved By**: Owner AlexChu (2026-12-04)
- **Kế thừa**: Master Doc GĐ1 `code-repro-noissue_master_261202_v1.0.0.md` (dòng "GĐ2 — Tái hiện bằng chạy app thật với tài khoản test: định hướng, chưa thiết kế")

## 1. Feature Overview

### Problem Statement

GĐ1 chỉ lần theo source code: Evidence nói "code có thể gây lỗi ở file X dòng Y" nhưng chưa ai thấy lỗi xảy ra thật. Feedback của khách và nhân viên đến từ **Production**; lỗi thao tác, lỗi vị trí UI/UX, lỗi hiển thị thường chỉ thấy khi mở đúng màn hình, đúng tài khoản, đúng môi trường. Dev nhận ticket vẫn phải tự mở app để xem lại, mất thời gian và dễ không tái hiện được vì sai môi trường.

### Business Context

Owner (04/12/2026): *"Feedback trên môi trường Production, nếu chạy trên test/staging thì không tái hiện đúng yêu cầu."* Ticket có ảnh chụp từng bước, chỗ lỗi được khoanh đỏ, kèm request/response và lỗi console giúp team xử lý ngay, và phân biệt rõ "đã thấy lỗi thật" với "chỉ nghi ngờ từ code".

### Goals & Objectives
- **G1** — Với case bug/task READY, agent tự tái hiện trên **đúng môi trường của feedback** (mặc định Production) bằng tài khoản của môi trường đó.
- **G2** — Evidence trên ticket gồm cả phần code (GĐ1) và phần chạy thật: các bước, ảnh từng bước, ảnh khoanh đỏ, network/console, môi trường và phiên bản đang deploy.
- **G3** — Trên Production chỉ **xem và thao tác giao diện**; không bao giờ thực hiện thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn hay thao tác ghi tương tự — chặn bằng code, không dựa vào lời dặn. Các luồng đó tái hiện trên **Staging** (mặc định) hoặc **Test** theo yêu cầu.
- **G4** — Kết luận trung thực: "Tái hiện được" / "Không tái hiện được" / "Không chạy được" (môi trường, tài khoản, tính năng native, thao tác bị cấm) — không biến "chưa chạy được" thành "không có lỗi".

## 2. Scope

### Luồng end-to-end

```
Telegram case (bug/task READY) ─► bot giữ case (GĐ1 W2-B) ─► job tái hiện trên gw-01
   0. Knowledge MCP: route(vai "repro")                      rule, cách viết Evidence, danh mục module
   1. Đọc code (GĐ1): module → luồng FE→API→BE → nghi vấn     file/dòng, route màn hình, API
   2. Dựng kịch bản flow JSON từ code vừa đọc                 màn hình, thao tác, API mong đợi (expectRequest)
   3. Chạy thật: Playwright + kit evidence
        lỗi thao tác / UI/UX  → Production (chỉ xem, chặn thao tác ghi)
        luồng ghi (thanh toán, chuyển tiền, đơn, lịch hẹn…) → Staging (mặc định) hoặc Test theo yêu cầu
        tài khoản đúng môi trường × vai lấy từ .env
        chụp từng bước, khoanh đỏ chỗ lỗi, gom network/console
   4. Kết luận gộp code + chạy thật ─► ticket (Evidence v2 + ảnh) ─► Status ─► comment khi có tin mới
```

### In-Scope
- **Chọn môi trường** (R4, R8): lỗi thao tác / vị trí UI/UX / hiển thị ⇒ **Production**. Luồng có thao tác ghi bị cấm trên Prod (thanh toán, chuyển tiền, tạo đơn, lịch hẹn…) ⇒ **Staging** (mặc định) hoặc **Test** nếu case/yêu cầu chỉ rõ. Một case có thể chạy hai chặng: xem trên Prod, phần ghi trên Staging/Test; Evidence ghi rõ chặng nào chạy ở đâu. Chỉ các môi trường có cấu hình và tài khoản trong `.env`.
- **Tài khoản theo môi trường × vai**: một file `.env` root-owned trên gw-01 (Owner tạo, tài khoản Prod do Owner cấp riêng), ví dụ `PROD_MERCHANT_*`, `STAGING_CUSTOMER_*`, `TEST_ADMIN_*`. Runner chỉ nạp đúng bộ của môi trường đang chạy. Mật khẩu không vào prompt, ticket, comment hay log.
- **Runner**: Playwright dùng **nguyên kit `evidence`** (flow JSON Mode 1, tự khoanh đỏ, `expectRequest`, gom network/console khi FAIL); dựng và chứng minh READY bằng skill `e2e-setup` (ảnh chụp thật trên gw-01). Chạy dưới user sandbox riêng, mạng chỉ ra domain của các môi trường đã cấu hình.
- **Webapp**: chạy trực tiếp bằng trình duyệt. **App (Capacitor)**: chạy bản web của app ở khung mobile (vd 390×844, user agent mobile); phần native ghi "cần kiểm trên thiết bị".
- **Tool mới cho agent**: `run_flow(flow, env, account_role, viewport)`, `get_screenshot(id)`; trần thời gian 5 phút/case, ≤ 2 lần thử lại (Q3), trần số bước chốt ở Engineering Doc; allowlist domain theo môi trường.
- **Contract `code_repro/v2`** và **Evidence v2** trên ticket, ảnh đính qua ledger `attachments` hiện có.
- **Status v2** (đã chốt — §10, chỉ áp cho GĐ2): Todo khi tái hiện được bằng chạy thật, hoặc code kết luận Khớp/Đã định vị với tin cậy ≥ Trung bình; còn lại Define.
- **Ghi phiên bản**: commit bot đọc + dòng "chưa xác định bản đang chạy". So sánh với bản deploy để phase sau (Q2 — Nexora chưa có endpoint phiên bản).

### Chính sách thao tác (Owner chốt 04/12/2026)

| Môi trường | Được phép | Cấm |
|---|---|---|
| **Production** | Đăng nhập, điều hướng, xem, mở/đóng, lọc/tìm, cuộn, nhập liệu không gửi, tái hiện lỗi **thao tác** và lỗi **vị trí UI/UX**/hiển thị | **Thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn**, và mọi thao tác ghi tương tự: sửa hồ sơ/cấu hình, gửi tin nhắn/SMS/email, xoá dữ liệu, xác nhận/huỷ giao dịch |
| **Staging** (mặc định cho phần ghi) / **Test** (khi yêu cầu chỉ rõ) | Như Prod **cộng** các luồng ghi để tái hiện: thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn… bằng tài khoản và dữ liệu của môi trường đó | Thao tác ra ngoài hệ thống thật (cổng thanh toán thật, SMS/email tới người thật) — Staging: đã có sandbox, thao tác như người dùng (Q7). Test: chưa xác nhận sandbox ⇒ luồng tiền trên Test bị chặn |

Cưỡng chế bằng code trong runner (Engineering Doc chốt chi tiết): trên Prod chặn mọi request API **không có trong danh sách API được phép** (Q5; đăng nhập có tên trong danh sách) và denylist phần tử/nhãn hành động (thanh toán, chuyển, xác nhận, đặt lịch, tạo đơn…); allowlist domain theo từng môi trường; inject state bằng `page.evaluate` không tính là tái hiện. Trên Prod gặp bước bị chặn ⇒ dừng chặng Prod, chuyển phần còn lại sang Staging (hoặc Test theo yêu cầu); môi trường đó không cấu hình được ⇒ "Không chạy được — thao tác bị cấm trên Prod", Evidence ghi các bước để người tái hiện.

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
- **Agent tái hiện (subagent vai repro)**: dùng Knowledge MCP + tool code + `run_flow`.

## 4. Success Metrics (KPIs)
- **K1** — ≥ 60% case UI/thao tác có kết luận "Tái hiện được" hoặc "Không tái hiện được" (không rơi vào "Không chạy được") sau 2 tuần chạy thử.
- **K2** — **0** request ghi bị lọt trên Production (đo từ log chặn của runner; diễn tập có chủ đích ở cổng P3 GĐ2).
- **K3** — 100% ticket có phần chạy thật ghi môi trường, commit bot đọc + dòng chưa xác định bản đang chạy (Q2), vai tài khoản; 0 mật khẩu/token trong ticket/log.
- **K4** — 0 ảnh trùng byte hoặc ảnh không thuộc lượt chạy (kiểm bằng `nx-evidence-auditor` trên mẫu).
- **K5** — Thời gian chạy thật mỗi case ≤ 5 phút, tối đa 2 lần thử lại (Q3).

## 5. High-Level Timeline
- **GĐ2-0 — Đầu vào Owner**: URL các môi trường, tài khoản Prod riêng (Q1, R2). Phiên bản deploy để phase sau (Q2); trần thời gian đã chốt (Q3).
- **GĐ2-1 — Tài liệu**: Product (Evidence v2, Status v2, mẫu ticket), Engineering (runner, sandbox, cưỡng chế, contract v2), QA (ca cấm thao tác, ca ngoài allowlist API), Tasks.
- **GĐ2-2 — Runner gw-01**: Owner cài node + Chromium, tạo user sandbox, `.env`; chạy `e2e-setup` đến READY có ảnh thật.
- **GĐ2-3 — Tool**: `run_flow`/`get_screenshot` + chặn thao tác ghi, tái dùng kit `evidence`.
- **GĐ2-4 — Vòng agent**: code → kịch bản → chạy → kết luận gộp (sau GĐ1 W2-D có Knowledge MCP).
- **GĐ2-5 — Ticket**: Evidence v2, đính ảnh, Status v2.
- **GĐ2-6 — Cổng**: diễn tập chặn thao tác ghi trên Prod, chạy thử trên board SotaThao #1, Owner duyệt mẫu Evidence ⇒ bật.

Phụ thuộc: GĐ1 qua P3; Knowledge MCP Phase 1 (cho W2-D).

## 6. Stakeholders & Responsibilities
- **Owner (quyết định, cấp tài khoản Prod, cài đặt sudo trên gw-01)**: Owner AlexChu.
- **Orchestrator / tài liệu**: Claude (harness AlexChu).
- **Executor**: chọn theo `ROLES.json`, hỏi Owner executor · model · effort trước mỗi lần gọi.
- **Reviewer GATE 0b**: `nx-reviewer` — bắt buộc (Production, credential, chặn thao tác tiền).
- **Kiểm bằng chứng**: `nx-evidence-auditor`.
- **Committer**: người.

## 7. Related Documents
- **Master Doc GĐ1**: `code-repro-noissue_master_261202_v1.0.0.md`
- **Engineering Doc GĐ1**: `../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md`
- **Tasks Doc GĐ1**: `../04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md` (O10 + cập nhật 04/12 về repo public)
- **Knowledge MCP**: `skill-repo-vlink/docs/knowledge-mcp/00-master/knowledge-mcp-noissue_master_261204_v1.0.0.md`
- **Skill/rule tái dùng**: `evidence`, `e2e-setup`, `harness/rules/evidence-discipline.mdc`
- **Product Doc GĐ2**: [code-repro-runtime-noissue_product_261204_v1.0.0.md](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md)

## 8. Changelog
| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---------|------|--------------|--------|-------------|-------------|--------|
| v1.0.0 | 2026-12-04 | 10:12 | Claude (AlexChu) | Bản nháp đầu theo quyết định Owner 04/12/2026 | — | Draft |
| v1.0.1 | 2026-12-04 | 10:20 | Claude (AlexChu) | R8 (phần ghi chạy Staging mặc định / Test); chốt Q1, Q3, Q4, Q5, Q7 (Staging), Q8; Q2, Q6 còn mở | — | Draft |
| v1.0.2 | 2026-12-04 | 10:26 | Claude (AlexChu) | Chốt Q2 (so phiên bản để phase sau) và Q6 (Status v2, tách UI/UX vs logic khi chỉ dựa vào code); chuyển Review chờ duyệt | — | Review |
| v1.0.3 | 2026-12-04 | 10:29 | Claude (AlexChu) | Owner duyệt ("Duyệt cả hai"); plan_status accepted | Owner AlexChu | Approved |
| v1.0.4 | 2026-12-04 | 10:39 | Claude (AlexChu) | Đồng bộ chữ với quyết định Owner đã chốt (Q2 phiên bản để phase sau, Q3 trần, Q5 allowlist API, Q7 sandbox Staging/Test, Status v2 đã chốt); link Product Doc. Không có quyết định mới | — | Approved |

## 9. Approval & Sign-off
- [x] **Owner**: Owner AlexChu - Date: 2026-12-04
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

**Ghi chú rủi ro cho R5 (để Owner nắm khi duyệt):** trong thời gian repo ticket còn public, ảnh và network log từ Production là **công khai** — có thể bị index/cache và không thu hồi được kể cả khi repo đóng sau đó. Nếu tài khoản Prod của bot nhìn thấy dữ liệu khách (tên, SĐT, số dư, giao dịch), dữ liệu đó công khai theo. Đề xuất giảm thiểu, không đổi quyết định R5: (a) tài khoản Prod của bot là tài khoản riêng, quyền thấp nhất, ít dữ liệu khách nhất có thể; (b) cờ cấu hình `allow_public_media` mặc định `false`, Owner tự bật khi chấp nhận; (c) GĐ2 dự kiến bật sau GĐ1 P3 — nếu lúc đó repo đã private thì rủi ro này tự hết.

### Câu hỏi còn mở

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
| **Không chạy được** (môi trường, đăng nhập, native, thao tác bị cấm) | chỉ dựa vào code | Lỗi **UI/UX** ⇒ **Define**; lỗi **logic** ⇒ **Todo** nếu Khớp/Đã định vị với tin cậy ≥ Trung bình, còn lại **Define** |

Phạm vi: **chỉ GĐ2**. Owner 04/12/2026: "GĐ1 tạm thời không sửa gì cả, tập trung triển khai giai đoạn 2 để golive." ⇒ luật Status GĐ1 (Khớp/Đã định vị, tin cậy ≥ Trung bình ⇒ Todo) giữ nguyên; `status_target` của GĐ1 không đổi.

Owner: "Như 4 đề xuất của bạn không cần thay đổi. Nếu chỉ dựa vào code thì Define cho các tính năng UI/UX, nếu về logic có thể Todo." Phân loại UI/UX hay logic phải do host kiểm được (vd trường `issue_kind: ui|logic` trong contract, đối chiếu với file/dòng đã chứng minh: component/style FE ⇒ ui; handler/service/API BE hoặc logic FE ⇒ logic) — Engineering Doc chốt.

### Rủi ro
- **Lọt thao tác ghi trên Prod**: allowlist API từng endpoint (Q5) + denylist nhãn thao tác + diễn tập bắt buộc ở GĐ2-6; reviewer GATE 0b.
- **Lệch phiên bản**: chưa đọc được bản deploy (Q2) ⇒ Evidence ghi commit bot đọc + "chưa xác định bản đang chạy"; người đọc ticket không coi kết luận code là chắc chắn cho bản đang chạy.
- **UI chập chờn** ⇒ "Không tái hiện được" giả: chạy lại có giới hạn, tách "chưa chạy được" khỏi "không có lỗi".
- **Ảnh dữ liệu thật trên repo public** (R5): xem ghi chú ở trên.
- **Đăng nhập tự động bị coi là bất thường**: Q4.
- **gw-01 thiếu node/Chromium**: điều kiện GĐ2-2, Owner cài.

### Giả định
- Tài khoản Prod của bot là tài khoản riêng do Owner cấp, không phải tài khoản của nhân viên hay khách.
- `.env` chỉ root và user sandbox runner đọc được; bot/agent nhận kết quả, không nhận mật khẩu.
- Ảnh và log chạy thật lưu trên gw-01 theo job, upload qua ledger `attachments` hiện có.
