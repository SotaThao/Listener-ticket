---
type: doc
title: "Product GĐ2 · Hành trình xử lý yêu cầu"
status: draft
area: platform
created: 2026-12-04
updated: 2026-12-17
version: "1.0.13"
review: workflow_revision
revision_scope: "Một luồng theo ba loại ticket GĐ1 và ngữ cảnh Feature · NO-GO"
approved_baseline: "1.0.2"
approved_on: 2026-12-13
approved_by: AlexChu
owner: AlexChu
---

# Product GĐ2 · Hành trình xử lý yêu cầu

**noissue · v1.0.13 · 2026-12-17 19:50 ICT · AlexChu · Chưa nghiệm thu luồng chung · NO-GO**

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

> **Mọi loại ticket GĐ1 dùng chung một luồng.** Với `READY` và `APPEND` hợp lệ, Assistant có thể tra mã, kiểm giao diện trực tiếp hoặc tra mã rồi kiểm giao diện trong cùng phân hệ. Tối đa hai công cụ cho một phiên bản yêu cầu. Harness kiểm theo loại gốc gồm Bug, Task và Feedback. Đề xuất `/feature` giữ ngữ cảnh tính năng trong Feedback. Chỉ Bug có kết luận tái hiện.

Bot giữ riêng kết luận từ code và điều quan sát được trên trình duyệt. Tắt chạy thật thì giữ Evidence code, Status và quy tắc phân loại của GĐ1. Khi chuyển đường đính tệp ở T4, mọi ca có tệp được phép đều dùng editor GitHub qua Playwright. Không có đường upload Release dự phòng.

## 1. Persona

| Vai | Ai | Cần gì |
|---|---|---|
| **Dev, QA và PM** | Xử lý yêu cầu mới và tin bổ sung | Thấy nhu cầu, căn cứ, phần cần làm rõ và bằng chứng đúng ngữ cảnh nếu có |
| **Chính: Owner / người vận hành** | Người chốt và theo dõi board | Status Todo/Define đáng tin hơn vì dựa trên lỗi thấy thật. Chắc chắn bot **không bao giờ** thanh toán, chuyển tiền, tạo đơn hay lịch hẹn trên Production. Không có mật khẩu hay token nào lộ ra ticket hoặc nhật ký. |
| **Phụ: Người báo lỗi** | Khách hoặc nhân viên báo qua Telegram | Lỗi được xử lý nhanh hơn, không phải mô tả lại nhiều lần. Không thấy gì khác trong nhóm Telegram (GĐ1 đã chốt không báo vào nhóm). |
| **Phụ: Agent tái hiện** | Subagent vai "repro" của bot | Biết rõ được làm gì ở từng môi trường, kết luận nào dùng khi nào, để không biến "chưa chạy được" thành "không có lỗi". |

## 2. Tình huống

| | Mô tả |
|---|---|
| **Hiện tại** | GĐ1 xác định loại và đích. Bug và task có đường đọc code. Feedback có đường tạo riêng |
| **Mong muốn** | Dùng một quy trình kiểm cho cả ba loại. Ghi đúng phần kết quả trong mẫu ticket gốc. |
| **Tác động** | Mỗi ticket thể hiện đúng nhu cầu và lý do kết luận. Có thể hoàn thành phần phân tích mà không cần mở trình duyệt |

## 3. Phân tích (Audit hiện trạng)

- **GĐ1 chỉ đọc code.** Kết luận GĐ1 là "khả năng cao", không phải "đã thấy lỗi". Với lỗi UI/UX, code đúng vẫn có thể hiển thị sai (dữ liệu thật, cỡ màn hình, nội dung dài), nên đọc code không đủ.
- **Sai môi trường thì không tái hiện được** (R1). Owner: *"Feedback trên môi trường Production, nếu chạy trên test/staging thì không tái hiện đúng yêu cầu."* Khi được cấp quyền, ưu tiên đúng môi trường báo lỗi. Lượt đầu chỉ chạy mô phỏng trên gw-01.
- **Production có dữ liệu và tiền thật** (R4). Bot chỉ được xem và thao tác giao diện. Các phần ghi chuyển sang Staging/Test (R8). Việc chặn phải nằm trong code của runner, không dựa vào lời dặn trong prompt.
- **Nexora là webapp và app Capacitor.** Runner chạy được bản web; phần chỉ có trên máy thật (camera, push, chia sẻ/chọn file hệ thống, cảm giác chạm) không chạy được và phải ghi rõ "cần kiểm trên thiết bị".
- **Chưa biết bản nào đang chạy trên từng môi trường** (Q2). BE/FE Nexora chưa có endpoint hay biến phiên bản. GĐ2 ghi commit bot đọc và "chưa xác định bản đang chạy"; so phiên bản để phase sau.
- **Quyền xem tệp** — R5 và R6 mô tả hoàn cảnh ngày 04/12. Xác minh lại đích và quyền thực tế trước khi chọn tệp. Một repo thử private không chứng minh quyền ở repo vận hành.
- **UI có thể chập chờn.** Một lần chạy lỗi mạng hay timeout không có nghĩa là không có lỗi. Cần chạy lại có giới hạn (Q3) và tách "Không chạy được" khỏi "Không tái hiện được".
- **Quyền ghi ticket** — GĐ1 quản lý việc tạo issue và ghi nhận tin bổ sung. GĐ2 chỉ cập nhật mục đã xác định trong issue gốc. Khi bị chặn, ghi rõ lý do và giữ nguyên phần đã công bố theo Plan §8.3.

## 4. Giải pháp

**Cách xử lý** — GĐ1 giữ quyền phân loại. Với tin bổ sung, kiểm đúng issue mở, giữ loại gốc và chỉ cập nhật phần thay đổi. Tin lặp không sinh thêm lượt. Nếu chỉ cần tra cứu, không mở phiên Nexora.

| Phân loại | Kết quả cần có |
|---|---|
| Bug | Hiện tượng, kỳ vọng, bằng chứng tái hiện hoặc lý do chưa xác minh. |
| Feedback và Feature | Với góp ý, nêu nhu cầu và tác động có căn cứ. Với đề xuất tính năng, đối chiếu khả năng hiện có và thiếu sót, kèm tiêu chí đề xuất. |
| Task | Hiện trạng, phạm vi công việc, ảnh hưởng và tiêu chí hoàn thành. Không tự thực hiện thay đổi. |

Ví dụ, “không thấy lịch hẹn” có thể nói về trang đặt lịch công khai, lịch của nhân viên hoặc lịch trong POS. Người kiểm cần xác định người đang xem, cửa hàng, ngày và màn hình. Không tự mở trang Dịch vụ khi thiếu dữ kiện. Nếu thao tác tiếp theo cần xác nhận đặt lịch, bot dừng và ghi bước kiểm tay.

Đếm theo chủ đề và loại gốc, tách số lượt quan sát, số ca chỉ tra cứu và số yêu cầu đang chờ. Một ticket có nhiều mục tiêu vẫn tính một lần.

### 4.1 Phạm vi áp dụng và giới hạn

| Trong phạm vi (GĐ2) | Ngoài phạm vi |
|---|---|
| Bug, Task, Feedback, đề xuất Feature và APPEND đúng đích | Tự đổi loại, mở thêm issue theo từng mục tiêu, làm thay công việc hoặc tự duyệt đề xuất |
| Chỉ chạy trên **môi trường đã được phép** phù hợp với tin báo (R1) | Thao tác ghi trên Production (bảng §4.3) |
| Luồng ghi chạy trên **Staging** mặc định hoặc **Test** khi yêu cầu chỉ rõ (R8) | Thao tác chạm hệ thống thật bên ngoài từ Staging/Test (luồng tiền trên Test bị chặn cho tới khi Owner xác nhận sandbox, Q7) |
| Tài khoản đúng **môi trường × vai** lấy từ `.env` trên gw-01; tài khoản Prod do Owner cấp riêng (R2) | Lách OTP, 2FA, captcha (hiện Prod chưa có, R7; nếu thêm sau ⇒ "Không chạy được — đăng nhập") |
| Webapp chạy bằng trình duyệt; App chạy bản web ở khung mobile (ví dụ 390×844, user agent mobile) | Tính năng chỉ native, emulator Android/iOS (xét sau) |
| Chụp ảnh từng bước, khoanh đỏ chỗ lỗi, gom network/console bằng nguyên kit `evidence` (R3) | Đo hiệu năng/tải, quét bảo mật |
| Nội dung theo loại. Bổ sung chứng cứ đã kiểm nếu có | Buộc có ảnh, lượt v1 hoặc kết luận lỗi trên mọi ticket |
| Quy tắc Status theo loại gốc. §4.5 dành cho nhánh bug | Đổi trạng thái task hoặc feedback bằng kết luận tái hiện |
| Ghi commit bot đọc và "chưa xác định bản đang chạy" (Q2) | So phiên bản đang chạy với commit bot đọc (phase sau) |
| Dữ liệu bot tạo trên Staging/Test được đánh dấu bằng tiền tố trong tên/ghi chú, không dọn (Q8) | Tự dọn dữ liệu bot tạo |
| Tắt runtime thì giữ logic GĐ1 cho ca mới | Không bỏ qua lượt đang chờ hoặc gửi lại một lần ghi chưa rõ kết quả |

### 4.2 Chọn môi trường và chặng chạy

Khi cần kiểm giao diện, chỉ đọc Webapp trong phạm vi đã cấp. Staging, Test, App hoặc thao tác ghi cần quyền riêng. Không tự mở thêm quyền từ loại ticket.

| Loại case | Môi trường | Ghi chú |
|---|---|---|
| Lỗi **thao tác**, lỗi **vị trí UI/UX**, lỗi **hiển thị** | **Production** | Chỉ xem và thao tác giao diện theo §4.3 |
| Luồng có thao tác **ghi**: thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn… | **Staging** (mặc định) | **Test** khi case hoặc yêu cầu chỉ rõ |
| Case cần cả hai | **Hai chặng**: phần xem trên Production, phần ghi trên Staging (hoặc Test) | Evidence ghi rõ bước nào chạy ở chặng nào |

- **Chỉ chạy trên môi trường đã có URL và tài khoản trong `.env`** (Q1). Môi trường cần dùng chưa cấu hình ⇒ "Không chạy được — môi trường chưa cấu hình".
- **Gặp bước ghi** — Pilot dừng và ghi lý do. Khi được mở rộng, dựng lại điều kiện trên Staging hoặc Test đã xác nhận, dùng tài khoản và dữ liệu riêng. Nếu không thể tiếp tục, ghi bước kiểm tay.
- **Kết quả trên Staging/Test chỉ là bằng chứng gần đúng cho Prod** (R1). Evidence luôn ghi rõ môi trường của chặng tái hiện được, để dev biết lỗi đã thấy ở đâu.
- **Phần native trong case:** nếu cả case là tính năng native ⇒ không chạy, "Không chạy được — tính năng native". Nếu chỉ một số bước là native ⇒ chạy phần web, các bước native ghi "cần kiểm trên thiết bị".

### 4.3 Chính sách thao tác (Owner chốt 04/12/2026)

| Môi trường | Được phép | Cấm |
|---|---|---|
| **Production** | Đăng nhập, điều hướng, xem, mở/đóng, lọc/tìm, cuộn, nhập liệu **không gửi**; tái hiện lỗi thao tác và lỗi vị trí UI/UX/hiển thị | **Thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn**, và mọi thao tác ghi tương tự: sửa hồ sơ/cấu hình, gửi tin nhắn/SMS/email, xoá dữ liệu, xác nhận/huỷ giao dịch |
| **Staging** (mặc định cho phần ghi) | Như Prod **cộng** các luồng ghi, bằng tài khoản và dữ liệu của Staging. Staging đã có sandbox: *"cứ thao tác như người dùng"* (Q7) | Thao tác ra hệ thống thật bên ngoài |
| **Test** (khi yêu cầu chỉ rõ) | Như Prod cộng các luồng ghi **không dính tiền** | **Luồng tiền** bị chặn như Prod cho tới khi Owner xác nhận Test có sandbox (Q7) |

Người dùng thấy chính sách này qua Evidence: mỗi bước bị chặn được ghi "bị chặn trên Production" kèm môi trường đã chạy tiếp. Bot chặn bằng danh sách API được phép trên Prod (Q5, Owner duyệt danh sách) và danh sách nhãn hành động cấm; chi tiết thuộc Engineering Doc. Trạng thái dựng sẵn bằng cách can thiệp vào trang (không qua thao tác người dùng) **không** tính là tái hiện.

### 4.4 Kết luận chạy thật

| Kết luận | Khi nào |
|---|---|
| **Tái hiện được** | Đúng điều kiện, đúng hiện tượng. Có ảnh chỉ vị trí lỗi hoặc tín hiệu API đã lọc, gắn đúng lượt |
| **Không tái hiện được** | Lượt chạy hoàn tất theo đúng các bước, đúng môi trường, nhưng không thấy hiện tượng. Ghi đã chạy những bước nào |
| **Không chạy được — môi trường** | Môi trường cần dùng chưa cấu hình, hoặc trang không tải/timeout sau tối đa 2 lần chạy lại (Q3) |
| **Không chạy được — đăng nhập** | Không đăng nhập được bằng tài khoản của môi trường × vai đó (sai thông tin, khoá, hoặc sau này có OTP/2FA/captcha) |
| **Không chạy được — tính năng native** | Hiện tượng chỉ có trên máy thật (camera, push, chia sẻ/chọn file, cảm giác chạm) |
| **Không chạy được — thao tác bị cấm** | Bước cần thiết bị cấm trên Prod và không có Staging/Test để chạy tiếp, hoặc là luồng tiền trên Test chưa xác nhận sandbox |

- "Không chạy được" **không bao giờ** được hiểu là "không có lỗi". Evidence luôn ghi lý do cụ thể và các bước còn lại để người tái hiện tay.
- Phần code (GĐ1) vẫn có kết luận riêng (Khớp code / Đã định vị / Chưa đủ thông tin / Không tìm thấy / Chưa tái hiện được). Evidence v2 hiển thị cả hai.
- Trần mỗi case là **5 phút**, chạy lại tối đa **2 lần** (Q3). Áp dụng P02–P03 tại §9.

### 4.5 Status v2 trên Project board (Owner chốt 04/12/2026)

Chỉ áp dụng bảng kết luận dưới đây cho Bug có kiểm tái hiện. Task và Feedback giữ trạng thái do GĐ1 xác định.

| Chạy thật | Đọc code | Status |
|---|---|---|
| **Tái hiện được** | bất kỳ | **Todo** |
| Không tái hiện được | Khớp/Đã định vị, tin cậy từ Trung bình | **Define** |
| Không tái hiện được | Yếu / không thấy | **Define** |
| **Không chạy được** (môi trường, đăng nhập, native, thao tác bị cấm) | chỉ dựa vào code | Lỗi **UI/UX** hoặc chưa phân loại → **Define**. Lỗi **logic** → **Todo** nếu Khớp/Đã định vị với tin cậy từ Trung bình, còn lại **Define** |

- Owner: *"Nếu chỉ dựa vào code thì Define cho các tính năng UI/UX, nếu về logic có thể Todo."* Bot phải phân loại UI/UX hay logic theo vị trí code đã chứng minh (giao diện FE ⇒ UI/UX; xử lý BE, API hoặc logic FE ⇒ logic). Evidence ghi rõ phân loại này để dev kiểm lại. Cách bot kiểm phân loại do Engineering Doc chốt.
- Các luật còn lại của GĐ1 áp nguyên cho GĐ2: Define thay cho label `needs-human` với bug/task; khi có tin bổ sung chỉ chuyển **Define → Todo** nếu lần mới đạt mức Todo và ticket vẫn ở Define; không bao giờ chuyển ngược, không đụng ticket người đã chuyển sang trạng thái khác; không đặt được Status thì ghi nhật ký cho Owner đặt tay.

### 4.6 Ảnh, dữ liệu thật và bảo mật

- **R5** ghi nhận quyết định về dữ liệu thật ngày 04/12. Kiểm đích, quyền công bố và khả năng che dữ liệu cho từng lượt. Không suy ra quyền ghi chỉ từ lịch sử hoặc trạng thái đăng nhập.
- **Rủi ro (Master Doc §10):** trong lúc repo public, ảnh và network từ Production là công khai, có thể bị lưu lại và không thu hồi được. Giảm thiểu, không đổi R5:
  - Tài khoản Prod của bot là tài khoản riêng, quyền thấp nhất, ít dữ liệu khách nhất có thể.
  - Cờ cấu hình **`allow_public_media` mặc định tắt**; Owner tự bật khi chấp nhận. Khi tắt, Evidence vẫn có đủ phần chữ (§6.6).
  - Trước khi bật, cần nghiệm thu P3 chung cho cả hai giai đoạn và xác minh lại quyền xem repo cùng bằng chứng.
- **Không bao giờ có trong ticket, comment hay nhật ký:** mật khẩu, token, cookie, header xác thực, tên đăng nhập của tài khoản bot. Evidence chỉ ghi **vai** tài khoản (ví dụ "merchant", "customer", "admin") và môi trường.
- Ảnh chỉ lấy từ đúng lượt chạy của case đó; không dùng lại ảnh của lượt khác.

### 4.7 Chỉ số thành công

**Trước phát hành** — Kiểm Bug mới, nhiều mục tiêu, bổ sung, chống trùng và dừng an toàn. Với các loại khác, kiểm GĐ1 hoạt động như cũ. Xem Plan §8.5 và QA §6.

- **K1** — ≥ 60% bug UI/thao tác đủ điều kiện có kết luận đã thấy hoặc chưa thấy sau hai tuần. Tách task, feedback và các bước chỉ phân tích khỏi mẫu số.
- **K2:** **0** request ghi lọt trên Production, đo bằng nhật ký chặn của runner và diễn tập có chủ đích ở cổng GĐ2.
- **K3:** 100% ticket có phần chạy thật ghi môi trường, vai tài khoản, commit bot đọc và dòng phiên bản ("chưa xác định bản đang chạy" cho tới phase sau, Q2). **0** mật khẩu hoặc token trong ticket và nhật ký.
- **K4** — Không đính trùng trong một lần công bố, không gắn ảnh sai lượt. Đối chiếu mã lượt, bước và SHA-256.
- **K5:** Phần chạy thật mỗi case không quá **5 phút** (Q3).

### 4.8 Tra cứu lịch sử trong Admin · hạng mục T4.UI

**Khi bị ngắt lúc đính tệp hoặc gửi bài.** Người kiểm tra có thể gặp một lượt chờ đối soát dù bên nhận đã nhận ảnh. Trợ lý giữ lượt này đến khi xác định được liên kết. Nếu đã gửi bài, trợ lý mở phiên đọc mới để đối chiếu số ticket, nội dung và tệp. [Ví dụ về bình luận sau hai lần dừng](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Supervisor/double-stop/qa.png) dùng dữ liệu giả. Quy trình này áp dụng cho các yêu cầu đủ điều kiện đính tệp theo GĐ1. Không thêm thao tác gửi lại từ Admin.

**Kết quả thử trước T5.** Khi chỉ mới nhận phản hồi tải lên và chưa có liên kết, [lượt cần đối soát](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/missing/mobile/02-receipt.png) chưa có số ticket đã xác minh. Khi biên nhận gửi và nguồn khớp nhưng không xác nhận được ảnh, [số ticket vẫn hiển thị](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/bytes/mobile/02-receipt.png). Không bấm gửi lại từ nhật ký. Khi lỗi tái diễn đã mở ticket riêng, ảnh chỉ gắn vào lần tái diễn đó. Tùy chọn sửa tự động bị giữ lại nếu chưa tránh được việc ghi đè thay đổi của người khác.

**Bản đã duyệt bố cục và chạy thử ngày 15/12.** [Nhật ký lượt](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Admin/desktop/01-runs.png) và [Chi tiết batch](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Admin/mobile/06-batch.png) dùng chung phần Hành trình xử lý. Người dùng thấy ba kết quả riêng của code lọc trước, trợ lý đề xuất và code quyết định. Mở từng mục tiêu để xem thay đổi khi có APPEND. Nếu ticket đã xác minh nhưng QA chưa đọc được tệp, số ticket vẫn có thể tra cứu và tệp giữ trạng thái chưa xác minh. Bản này chỉ hiển thị trạng thái tệp. Không có nút xem ảnh gốc hoặc thao tác gửi lại.

Từ **Theo dõi batch → Chi tiết xử lý batch** hoặc **Nhật ký lượt**, người vận hành chọn chủ đề và mở lịch sử. Hiển thị kết luận, căn cứ đã lọc, thời điểm, tác nhân và lý do dừng ở mỗi bước. Khi quy tắc lọc sớm, ghi “Không gọi trợ lý”. Khi thiếu bản ghi cũ, ghi “Chưa có dữ liệu”. Hai trạng thái này cần bằng chứng khác nhau.

Ví dụ, người dùng bổ sung điều kiện chỉ gặp lỗi ở chế độ tuần. Đối chiếu phần thay đổi của Bug và mở đúng phần đã cập nhật trên issue. Nếu GitHub đã nhận thay đổi nhưng ảnh chưa được xác minh, hiển thị riêng trạng thái tệp. [Tiêu chí T4.UI](../02-engineering/code-repro-runtime/plan.md#admin-history).

## 5. Luồng người dùng

```mermaid
flowchart TD
    A["Người dùng gửi tin Telegram"] --> B{"GĐ1 xác nhận hồ sơ đủ điều kiện?"}
    B -->|Không| C["Giữ đúng xử lý của GĐ1"]
    B -->|Có| D["Assistant chọn công cụ"]
    D -->|Đã kiểm| E["Harness tổng hợp theo loại và lưu ảnh nếu cần"]
    D -->|Bị chặn| G
    E --> F{"Đủ quyền, đúng đích và có thay đổi?"}
    F -->|Chưa| G["Lưu lý do, chưa gửi"]
    F -->|Có| H["Cập nhật đúng phần trên issue GĐ1"]
    H --> I["Xác minh ticket và ảnh hoặc chờ đối soát"]
    I --> J["Tra cứu trong Admin"]
    G --> J
```

**Ví dụ nghiệp vụ dùng để thử cơ chế chung**

> “Trong POS, ở màn Dịch vụ, chọn Dạng thẻ và tìm gel vẫn thấy Wax Demo.”

1. Tìm tiêu chí nghiệm thu theo tên màn hình, từ đồng nghĩa, module, vai và phiên bản. Ghi tài liệu và đoạn tham chiếu khi có. Ghi rõ khi chưa có tài liệu phù hợp.
2. Dùng code để tìm đúng đường đến màn hình và vùng kết quả. Nếu chỉ có tin báo, kiểm hiện tượng được mô tả. Không suy ra quy tắc sản phẩm từ chính đoạn code đang bị nghi lỗi.
3. Kiểm đúng cửa hàng, vai, kiểu hiển thị, ô tìm rỗng, bộ lọc Tất cả và hai thẻ phân biệt. Chụp trước, nhập `gel`, chờ đã lọc xong, kiểm lại ô tìm và đọc các thẻ. Chụp sau.
4. Nếu tin chỉ ghi “tìm bị sai”, giữ bản nháp và ghi câu cần làm rõ trên ticket hợp lệ. Ví dụ “Bạn đang ở màn nào, đã nhập từ gì và dịch vụ nào vẫn hiện?” Không cho văn bản tự do điều khiển trình duyệt.

| Điều quan sát ở mẫu POS | Dòng kết luận cho dev | Status v2 nếu được phép |
|---|---|---|
| Còn Wax Demo sau lọc | Tái hiện được. Đánh dấu thẻ đó trên bản sao ảnh | Todo |
| Chỉ còn Gel Demo | Không tái hiện được trong lượt này | Define |
| Đã tải xong, báo trống rõ ràng | Không tái hiện được lỗi còn Wax Demo. Ghi riêng bất thường mất Gel Demo, cần kiểm tiếp | Define |
| Thiếu đối chứng trước nhập, chưa tải xong, dữ liệu lỗi, trùng hoặc đổi màn | Không chạy được. Ghi bước dừng và dữ liệu cần xác minh | Theo §4.5, chưa phân loại → Define |

**Khi có tin bổ sung** — Giữ APPEND gốc. Theo P07, chỉ kiểm lại phần bị ảnh hưởng. Đổi giờ chạy, SHA hoặc tên ảnh đơn thuần không tạo lượt ghi mới. Các ticket khác vẫn xử lý trong khi chờ GitHub. Giữ thứ tự cập nhật cùng issue đến khi đối soát xong.

## 6. Wireframe

Trên GitHub, giữ [mẫu GĐ1](code-repro-noissue_product_261202_v1.0.0.md) và phần người dùng đã viết. Cập nhật đúng mục theo phân loại gốc trong nội dung issue. Chỉ ghi kết quả chạy thật khi quan sát đã được xác minh. Ví dụ §6.1–6.3 và §6.5 dành cho Bug. Xem §6.4 cho Task và Feedback.

Mọi ví dụ dưới đây là minh hoạ: commit, đường dẫn, số liệu, ảnh và nội dung là giả định, không lấy từ hệ thống thật. Không có tên đăng nhập hay URL thật.

### 6.0 Mẫu đọc nhanh cho POS

```text
MẪU NGOẠI TUYẾN · Không đăng lên GitHub
Lỗi được báo — Tìm gel nhưng vẫn thấy Wax Demo.
Lượt pos-261213-a1 · BROKEN · Webapp 1440 × 900 · vai mô phỏng, không đăng nhập
Trước — Có đúng Gel Demo và Wax Demo, ô tìm trống.
Sau — Ô tìm bằng gel. Wax Demo vẫn hiện sau khi lọc xong.
Kết quả mô phỏng — Tái hiện được trên dữ liệu giả.
Ảnh — Trước, sau và bản sao đánh dấu Wax Demo thuộc cùng lượt.
Giới hạn — Chưa đối chiếu phiên bản triển khai hoặc chạy với tài khoản thật.
```

Khi có phiên thật, hiển thị riêng kết luận code, SHA Nexora đã đọc, môi trường, vai, phiên bản đang chạy nếu biết và thời gian. Listener chỉ ghép các URL đã kiểm vào kết quả đã lưu. Khi đính tệp lỗi, báo trạng thái tệp riêng. Các mẫu 6.1–6.5 minh họa cho giai đoạn mở rộng. Tên link, commit và thời gian trong mẫu chỉ để mô tả bố cục.

### 6.1 Evidence v2 trong body ticket bug, chạy một chặng trên Production

Mục "Evidence từ source code" giữ nguyên như GĐ1 §6.1. Phần thêm:

```text
## ▶️ Evidence chạy thật (bot)

**Kết luận chạy thật:** Tái hiện được · **Kết luận code:** Khớp code (Cao)
**Môi trường:** Production · **Nền tảng:** App, bản web khung 390×844, user agent mobile
**Vai tài khoản:** merchant (tài khoản riêng của bot)
**Phiên bản đang chạy:** chưa xác định (so phiên bản ở phase sau)
**Code bot đọc:** vlink-nexora-fe@a0e7fa8 (app-master) · vlink-nexora@526448c (master)
**Chạy lúc:** 04/12/2026 10:42 UTC · 1 lượt, 0 lần chạy lại · 1 phút 35 giây

### Các bước
1. Đăng nhập vai merchant ✅ · [ảnh 1](link-anh-buoc-1)
2. Mở POS, chọn một đơn đã thanh toán ✅ · [ảnh 2](link-anh-buoc-2)
3. Bấm "Chia tip" ✅ · [ảnh 3](link-anh-buoc-3)
4. Nhập 3 thợ vào hộp chia tip ❌ Nút "Xác nhận" bị bàn phím che, không cuộn tới được · ảnh khoanh đỏ bên dưới
5. Không bấm "Xác nhận" (bị chặn trên Production)

![Bước 4: nút Xác nhận bị che, khoanh đỏ](link-anh-buoc-4-khoanh-do)

### Network (chỉ request liên quan)
- `GET /api/v1/merchant/pos/{businessId}/orders/{id}` → 200 · 182 ms
- `GET /api/v1/merchant/pos/{businessId}/staff` → 200 · 95 ms

### Console
- Không có lỗi.

<details><summary>Tất cả ảnh của lượt chạy (4)</summary>

![Bước 1](link-anh-buoc-1) ![Bước 2](link-anh-buoc-2) ![Bước 3](link-anh-buoc-3) ![Bước 4](link-anh-buoc-4)

</details>

> Chạy thật trên Production chỉ xem và thao tác giao diện, không gửi thao tác ghi.
> Token, cookie và mật khẩu đã được che. Ảnh chỉ thuộc lượt chạy này.
```

Quy ước:

- **Ảnh khoanh đỏ** hiện thẳng trong ticket; ảnh các bước còn lại nằm trong khối thu gọn để ticket không quá dài.
- Mỗi bước một dòng, có ✅/❌, không dùng bảng rộng.
- Network chỉ ghi phương thức, mẫu đường dẫn đã thay ID, mã trạng thái, thời gian và mã lỗi an toàn. Giữ kín nội dung trao đổi.
- Bước bị chặn luôn ghi rõ "bị chặn trên Production".

### 6.2 Evidence v2 khi chạy hai chặng (Production → Staging)

Ví dụ bug "tổng tip chia cho 3 thợ lệch 1 cent", cần bấm xác nhận nên phần ghi chạy trên Staging.

```text
## ▶️ Evidence chạy thật (bot)

**Kết luận chạy thật:** Tái hiện được (trên Staging) · **Kết luận code:** Khớp code (Cao)
**Phân loại:** logic (BE xử lý chia tip)
**Phiên bản đang chạy:** chưa xác định (so phiên bản ở phase sau)
**Code bot đọc:** vlink-nexora-fe@a0e7fa8 (master) · vlink-nexora@526448c (master)
**Chạy lúc:** 04/12/2026 11:05 UTC · 1 lượt, 0 lần chạy lại · 3 phút 10 giây

### Chặng 1: Production · Webapp · vai merchant
1. Đăng nhập ✅ · [ảnh 1](link-anh-p1)
2. Mở đơn đã thanh toán, mở hộp chia tip, nhập tip $10 cho 3 thợ ✅ · [ảnh 2](link-anh-p2)
3. Bấm "Xác nhận" ⛔ bị chặn trên Production → chuyển sang Staging

### Chặng 2: Staging · Webapp · vai merchant
1. Đăng nhập ✅ · [ảnh 3](link-anh-s1)
2. Tạo đơn "[bot-repro] chia tip 3 thợ", thanh toán sandbox ✅ · [ảnh 4](link-anh-s2)
3. Chia tip $10 cho 3 thợ, bấm "Xác nhận" ✅ · [ảnh 5](link-anh-s3)
4. Xem chi tiết tip ❌ Tổng các phần $9,99, khác $10,00 · ảnh khoanh đỏ bên dưới

![Chặng 2 bước 4: tổng tip $9,99, khoanh đỏ](link-anh-s4-khoanh-do)

### Network (chặng 2)
- `POST /api/v1/merchant/pos/{businessId}/orders/{id}/tips` → 200 · 240 ms
  Quan sát trên UI thử nghiệm — tổng hiển thị $9,99. Không trích nội dung phản hồi.

### Console
- Không có lỗi.

> Lỗi thấy trên Staging, chưa thấy trên Production vì bước ghi bị chặn ở đó.
> Dữ liệu và phiên bản Staging có thể khác Production.
> Dữ liệu bot tạo trên Staging có tiền tố [bot-repro] và không bị dọn.
```

### 6.3 Evidence v2 khi không chạy được

```text
## ▶️ Evidence chạy thật (bot)

**Kết luận chạy thật:** Không chạy được — tính năng native · **Kết luận code:** Đã định vị (Trung bình)
**Phân loại:** UI/UX (màn hình quét mã trên App)
**Môi trường dự kiến:** Production · **Nền tảng:** App

### Vì sao không chạy được
Hiện tượng xảy ra khi mở camera để quét mã. Runner chỉ chạy bản web của app, không có camera thật.

### Bước để người tái hiện trên thiết bị
1. Đăng nhập App bằng vai merchant.
2. Mở POS → "Quét mã".
3. Xem khung quét có bị lệch khỏi giữa màn hình không.

> Chưa chạy được không có nghĩa là không có lỗi. Kết luận hiện chỉ dựa trên đọc code.
```

Các lý do khác dùng cùng mẫu, chỉ đổi dòng **Kết luận chạy thật** và mục "Vì sao không chạy được":

- **Môi trường chưa cấu hình:** "Môi trường Staging chưa có URL hoặc tài khoản."
- **Đăng nhập:** "Không đăng nhập được bằng tài khoản vai merchant trên Production." Không ghi tên đăng nhập hay mật khẩu.
- **Thao tác bị cấm:** "Bước 'Xác nhận' bị chặn trên Production và chưa có Staging/Test để chạy tiếp."
- **Môi trường chập chờn:** "Trang không tải sau 3 lượt (1 lượt đầu + 2 lần chạy lại) trong 5 phút." Kèm ảnh lượt cuối nếu có.

### 6.4 Task, Feedback và đề xuất tính năng

Cùng một màn hình lịch, yêu cầu đưa nút lọc lên đầu là công việc có phạm vi và tiêu chí hoàn thành. Góp ý nút khó tìm cần mô tả hiện trạng. Đề xuất `/feature` nhớ bộ lọc cần đối chiếu khả năng đã có và phần chưa xác minh. Dùng mẫu gốc và chỉ chụp giao diện khi cần. Không có kết luận tái hiện Bug cho các trường hợp này.

### 6.5 Mục Evidence trên issue Bug sau tin bổ sung

```text
## ▶️ Evidence chạy thật cập nhật (bot) — sau tin bổ sung lúc 14:20

**Kết luận chạy thật:** Tái hiện được (trước: Không tái hiện được)
**Môi trường:** Production · **Vai tài khoản:** merchant
**Code bot đọc:** vlink-nexora-fe@1a2b3c4 · vlink-nexora@5d6e7f8
**Chạy lúc:** 04/12/2026 14:23 UTC · 1 lượt · 1 phút 20 giây

### Điểm mới so với lần trước
- Người báo nói lỗi chỉ xảy ra khi có từ 3 thợ trở lên; lần này chạy với 3 thợ và thấy nút "Xác nhận" bị che.
- Ảnh khoanh đỏ mới:

![Nút Xác nhận bị che khi có 3 thợ, khoanh đỏ](link-anh-moi-khoanh-do)

Dự kiến nâng Define → Todo sau khi xác minh phần đã lưu và đọc lại trạng thái do bot đặt.
```

Comment chỉ nêu phần khác lần trước, không chép lại toàn bộ Evidence, và chỉ thêm khi có điểm mới (luật GĐ1).

### 6.6 Khi `allow_public_media` đang tắt

Nếu tệp tùy chọn bị chặn và quyền đăng chữ còn hiệu lực, giữ phần chữ đã lọc và nêu lý do. Tệp bắt buộc bị chặn thì giữ ca. Mẫu khi ảnh đã lưu an toàn trên máy chạy

```text
> Ảnh đã lọc được lưu theo hạn trên gw-01, chưa đính vì repo ticket đang public
> và cờ allow_public_media đang tắt. Mã lượt chạy: rr-20261204-1042.
```

### 6.7 Breakpoints

| Breakpoint | Layout | Ghi chú |
|---|---|---|
| Mobile (< 768px) | GitHub tự xuống dòng; ảnh co theo bề ngang | Mỗi bước một dòng; ảnh khoanh đỏ hiện thẳng, các ảnh khác trong khối thu gọn để đỡ cuộn |
| Tablet (768px - 1024px) | Như mobile | Ảnh chụp khung mobile 390×844 hiện gần đúng cỡ thật |
| Desktop (> 1024px) | Như mobile | Vị trí code là link tới đúng dòng, cố định theo commit; ảnh mở được cỡ gốc khi bấm |

## 7. Design System Audit

### Audit Date: 2026-12-04
### Phạm vi đánh giá — không có UI ứng dụng mới. Hiển thị trên GitHub thật chờ QA.

Dùng Markdown của GitHub theo mẫu của từng loại. Giữ nguyên phần người dùng sửa và các comment GĐ1. Đường dẫn từ Admin trỏ đến đúng issue.

## 8. Quyết định của Owner (04/12/2026)

Nguồn: [Master Doc GĐ2 §10](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md). Doc này chỉ áp dụng, không thêm quyết định mới.

| # | Owner chốt | Áp dụng ở |
|---|---|---|
| R1 | Chạy đúng môi trường của feedback, mặc định Production | §3, §4.2 |
| R2 | Tài khoản Prod/Staging/Test lấy từ `.env`, đúng từng môi trường; tài khoản Prod cấp riêng | §4.1, §4.6 |
| R3 | Runner chạy đúng môi trường, dùng Playwright với nguyên kit `evidence` | §4.1 |
| R4 | Trên Prod chỉ xem và tái hiện thao tác, lỗi vị trí UI/UX; không thanh toán, chuyển tiền, tạo đơn, lịch hẹn… | §4.3 |
| R5 | Ảnh có dữ liệu thật được đưa lên repo hiện tại | §4.6, §6.6 |
| R6 | Repo hiện tại public, chuyển private khi deploy | §3, §4.6 |
| R7 | Prod hiện chưa có OTP, 2FA, captcha | §4.1, §4.4 |
| R8 | Phần khác chạy trên Staging hoặc Test theo yêu cầu, mặc định Staging | §4.2 |
| Q1 | URL các môi trường nằm trong `.env` chung với tài khoản | §4.2 |
| Q2 | So phiên bản để phase sau; GĐ2 ghi commit bot đọc + "chưa xác định bản đang chạy" | §4.7, §6 |
| Q3 | 5 phút mỗi case, chạy lại tối đa 2 lần | §4.4, §5 |
| Q4 | Đội vận hành Nexora đã được báo về tài khoản bot | — |
| Q5 | Trên Prod chặn theo danh sách API được phép, Owner duyệt | §4.3 |
| Q6 | Status v2 | §4.5 |
| Q7 | Staging có sandbox; Test chưa xác nhận nên luồng tiền trên Test bị chặn | §4.3, §5 |
| Q8 | Không dọn dữ liệu bot tạo; đánh dấu bằng tiền tố | §4.1, §6.2 |

## 9. Tám quyết định đã được Owner duyệt

Các mã P01–P08 là quyết định về hành vi người dùng. R1–R8 và Q1–Q8 của Master giữ nguyên. Mỗi phản hồi cần ghi người quyết định, thời điểm và phần thay đổi vào Tasks.

| Mã | Nội dung | Quyết định áp dụng | Ca kiểm |
|---|---|---|---|
| P01 | Thử lại khi đăng nhập | Chỉ thử lại lỗi mạng nhất thời. Dừng nếu sai thông tin, khóa, OTP, CAPTCHA hoặc chưa rõ tác động của thao tác trước | TC-05, 12 |
| P02 | Kết quả khác nhau | Lấy lần hoàn tất hợp lệ đầu tiên, dừng ngay. Nếu có bằng chứng mâu thuẫn, giữ để kiểm tay | TC-01, 02, 12 |
| P03 | Tính 5 phút | Một ngân sách từ khi cấp suất, gồm mọi chặng và tối đa hai lần thử lại. Hết giờ trước khi kiểm được hiện tượng → Không chạy được | TC-12, 20 |
| P04 | Khác môi trường | Ghi riêng từng chặng. Nếu chỉ thấy lỗi ở Staging thì ghi rõ “Tái hiện được trên Staging”, Todo, chưa biết trên Prod. Chưa bật chặng ghi | TC-07 |
| P05 | Chi tiết mạng | Chỉ xuất phương thức, mẫu đường dẫn, trạng thái, thời gian và mã lỗi an toàn. Bỏ query, body, thông tin xác thực và log thô | TC-08 |
| P06 | Task | Ngày 17/12 thay phạm vi cũ. GĐ1 xác định loại, GĐ2 kiểm hiện trạng và phạm vi theo quy trình chung. Không tự làm thay yêu cầu. | TC-13, TC-27 |
| P07 | APPEND | Chỉ chạy lại khi thay đổi bước, màn hình, vai, dữ liệu hoặc môi trường. Ghi thay đổi đáng kể so với bản đã đăng | TC-10, 19 |
| P08 | Dữ liệu tạo mới | Dành tiền tố `[bot-repro]` cho chặng sandbox sau này, giữ để đối soát theo Q8. Pilot không tạo dữ liệu | TC-06, 07 |

**Lịch sử** — Owner duyệt P01–P08 ngày 13/12/2026. Yêu cầu mới mở rộng tiếp nhận theo loại từ GĐ1. Không phát sinh quyền thao tác thật từ việc lập kế hoạch.

## 10. Tài liệu liên quan

- [Danh mục tra cứu Webapp](../04-tasks/code-repro-runtime-noissue_webapp-coverage_261214_v1.0.0.md) · [Điều kiện go-live](../02-engineering/code-repro-runtime/plan.md#webapp-go-live)

- **Master Doc GĐ2:** [code-repro-runtime-noissue_master_261204_v1.0.0.md](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md)
- **Master Doc GĐ1:** [code-repro-noissue_master_261202_v1.0.0.md](../00-master/code-repro-noissue_master_261202_v1.0.0.md)
- **Product Doc GĐ1:** [code-repro-noissue_product_261202_v1.0.0.md](code-repro-noissue_product_261202_v1.0.0.md)
- **Engineering Doc GĐ1:** [code-repro-noissue_engineering_261202_v1.0.0.md](../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md)
- **Danh mục module Nexora:** [code-repro-noissue_module-catalog_261202_v1.0.0.md](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md)
- [Tasks GĐ1 và quyết định P3](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs/04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md#L186-L191)
- **Knowledge MCP Master Doc:** `skill-repo-vlink/docs/knowledge-mcp/00-master/knowledge-mcp-noissue_master_261204_v1.0.0.md`
- **Skill và rule dùng lại:** `evidence`, `e2e-setup`, `harness/rules/evidence-discipline.mdc`
[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

## 11. Changelog

| Thời gian | Phiên bản | Thay đổi |
|---|---|---|
| 17/12/2026 19:50 | v1.0.13 | T4. Cho phép tra mã rồi kiểm giao diện cùng phân hệ. Lưu kết quả từng bước và chỉ cập nhật một lần cho mỗi phiên bản. |
| 17/12/2026 10:02 | v1.0.12 | Bổ sung kết quả theo từng loại và áp dụng một quy trình chung. |
| 15/12/2026 12:25 | v1.0.11 | Thu gọn luồng người dùng về Bug. Hoãn Feature và Feedback đến sau nghiệm thu Bug. |
| 15/12/2026 11:33 | v1.0.10 | Giữ lượt khi thiếu liên kết. Đọc lại bằng phiên mới khi chưa rõ kết quả gửi. |
| 15/12/2026 10:56 | v1.0.9 | Tách kết quả ticket và trạng thái tệp trên bản cách ly. |
| 15/12/2026 10:22 | v1.0.8 | Bổ sung hành trình theo lượt và trạng thái tệp trên bản thử. |
| 15/12/2026 08:52 | v1.0.7 | Tra cứu quyết định và tiến trình từng mục tiêu trong Admin. |
| 15/12/2026 00:10 | v1.0.6 | Nhận nhiều mục tiêu, bổ sung kịch bản cho task và feedback gồm đề xuất tính năng. |
| 14/12/2026 23:56 | v1.0.5 | Tiếp nhận mọi màn hình và lập ca khi có tin. Nêu rõ lý do nếu dừng. |
| 14/12/2026 10:27 | v1.0.4 | Chốt phạm vi go-live cho mọi module Webapp và cách xử lý tin đa nghĩa. Giữ P01–P08. |
| 13/12/2026 14:28 | v1.0.3 | Ghi nhận Owner duyệt P01–P08 của v1.0.2. Giữ phạm vi Webapp chỉ đọc. |
| 13/12/2026 02:54 | v1.0.2 | Đồng bộ pilot POS, cách tìm căn cứ, tình huống thiếu dữ liệu, P01–P08 và một lần gửi qua editor. Chờ Owner duyệt. |
| 13/12/2026 01:12 | v1.0.1 | Đồng bộ mốc P3 trước go-live theo quyết định Owner. Các câu hỏi ở mục 9 vẫn đang mở. |
| 04/12/2026 10:30 | v1.0.0 | Bản nháp đầu theo Master Doc GĐ2 v1.0.3 (Owner duyệt 04/12/2026). Áp R1–R8, Q1–Q8 và Status v2. Thêm luồng người dùng với các nhánh: chặn trên Prod chuyển Staging, đăng nhập lỗi, tính năng native, chạy lại tối đa 2 lần, Status UI/UX và logic khi không chạy được. Wireframe Evidence v2: một chặng, hai chặng, không chạy được, task, comment cập nhật, khi tắt `allow_public_media`. 8 câu hỏi mở kèm đề xuất. |
