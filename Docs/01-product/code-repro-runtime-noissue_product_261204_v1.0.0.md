# Bot tự tái hiện trên app chạy thật và chụp evidence (GĐ2)

**noissue · v1.0.0 · 04/12/2026 · Owner AlexChu · Trạng thái: Draft, chờ Owner duyệt**

Tài liệu này mô tả phần người dùng nhìn thấy khi bot **chạy app thật** để tái hiện một ticket: chọn môi trường nào, được làm gì trên Production, kết luận ra sao, Status đặt thế nào và mục Evidence v2 trên ticket trông như thế nào. Phần kỹ thuật (runner trên gw-01, cách chặn thao tác ghi, contract `code_repro/v2`, cách phân loại UI/UX hay logic) sẽ viết trong Engineering Doc GĐ2.

GĐ2 **mở rộng** GĐ1, không sửa GĐ1. Owner 04/12/2026: *"GĐ1 tạm thời không sửa gì cả, tập trung triển khai giai đoạn 2 để golive."* Mọi luật của GĐ1 (Evidence phần code, trích ≤ 15 dòng × 3 đoạn, comment khi có tin bổ sung, không báo Telegram, Status GĐ1) giữ nguyên. Khi tính năng chạy thật tắt, bot chạy đúng như GĐ1.

- Master Doc: [code-repro GĐ2 — chạy app thật](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) (v1.0.3, Owner duyệt 04/12/2026)
- Product Doc GĐ1: [tái hiện bằng source code](code-repro-noissue_product_261202_v1.0.0.md)
- Danh sách đầy đủ ở §10.

## 1. Persona

| Vai | Ai | Cần gì |
|---|---|---|
| **Chính: Dev / QA Nexora** | Người nhận ticket bug hoặc task | Mở ticket là thấy lỗi **đã xảy ra thật**: các bước, ảnh từng bước, chỗ lỗi được khoanh đỏ, request/response và lỗi console. Biết rõ bot chạy ở môi trường nào, vai tài khoản nào, đọc code ở commit nào. Không phải tự mở app để xem lại. |
| **Chính: Owner / người vận hành** | Người chốt và theo dõi board | Status Todo/Define đáng tin hơn vì dựa trên lỗi thấy thật. Chắc chắn bot **không bao giờ** thanh toán, chuyển tiền, tạo đơn hay lịch hẹn trên Production. Không có mật khẩu hay token nào lộ ra ticket hoặc nhật ký. |
| **Phụ: Người báo lỗi** | Khách hoặc nhân viên báo qua Telegram | Lỗi được xử lý nhanh hơn, không phải mô tả lại nhiều lần. Không thấy gì khác trong nhóm Telegram (GĐ1 đã chốt không báo vào nhóm). |
| **Phụ: Agent tái hiện** | Subagent vai "repro" của bot | Biết rõ được làm gì ở từng môi trường, kết luận nào dùng khi nào, để không biến "chưa chạy được" thành "không có lỗi". |

## 2. Tình huống

| | Mô tả |
|---|---|
| **Hiện tại (GĐ1)** | Bot lần theo source code rồi ghi mục Evidence: "khả năng cao lỗi ở file X dòng Y". Chưa ai thấy lỗi xảy ra thật. Feedback đến từ **Production**, nhưng lỗi thao tác, lỗi vị trí UI/UX, lỗi hiển thị thường chỉ thấy khi mở đúng màn hình, đúng tài khoản, đúng môi trường. Dev nhận ticket vẫn phải tự mở app để xem lại, mất thời gian và dễ không tái hiện được vì chạy sai môi trường. |
| **Mong muốn** | Sau khi đọc code, bot dựng kịch bản và **chạy app thật** bằng trình duyệt trên gw-01: lỗi thao tác và UI/UX chạy trên **Production** (chỉ xem và thao tác giao diện); luồng có thao tác ghi (thanh toán, chuyển tiền, tạo đơn, lịch hẹn…) chạy trên **Staging** (mặc định) hoặc **Test** khi yêu cầu chỉ rõ. Bot dùng tài khoản đúng môi trường và vai, chụp ảnh từng bước, khoanh đỏ chỗ lỗi, gom network/console. Ticket có **Evidence v2**: phần code (GĐ1) cộng phần chạy thật, và kết luận trung thực "Tái hiện được" / "Không tái hiện được" / "Không chạy được". |
| **Tác động** | Dev sửa từ ảnh lỗi thật thay vì từ suy đoán. Status Todo dựa trên lỗi thấy thật nên ít ticket bị trả lại. Ticket "Không chạy được" nói rõ lý do và các bước để người tái hiện tay. |

## 3. Phân tích (Audit hiện trạng)

- **GĐ1 chỉ đọc code.** Kết luận GĐ1 là "khả năng cao", không phải "đã thấy lỗi". Với lỗi UI/UX, code đúng vẫn có thể hiển thị sai (dữ liệu thật, cỡ màn hình, nội dung dài), nên đọc code không đủ.
- **Sai môi trường thì không tái hiện được** (R1). Owner: *"Feedback trên môi trường Production, nếu chạy trên test/staging thì không tái hiện đúng yêu cầu."* Vì vậy mặc định chạy Production.
- **Production có dữ liệu và tiền thật** (R4). Bot chỉ được xem và thao tác giao diện. Các phần ghi chuyển sang Staging/Test (R8). Việc chặn phải nằm trong code của runner, không dựa vào lời dặn trong prompt.
- **Nexora là webapp và app Capacitor.** Runner chạy được bản web; phần chỉ có trên máy thật (camera, push, chia sẻ/chọn file hệ thống, cảm giác chạm) không chạy được và phải ghi rõ "cần kiểm trên thiết bị".
- **Chưa biết bản nào đang chạy trên từng môi trường** (Q2). BE/FE Nexora chưa có endpoint hay biến phiên bản. GĐ2 ghi commit bot đọc và "chưa xác định bản đang chạy"; so phiên bản để phase sau.
- **Repo ticket đang public** (R5, R6). Ảnh và network từ Production đưa lên ticket sẽ công khai cho tới khi repo chuyển private. Owner cho phép (R5); cờ `allow_public_media` mặc định tắt để Owner tự bật (§4.6).
- **UI có thể chập chờn.** Một lần chạy lỗi mạng hay timeout không có nghĩa là không có lỗi. Cần chạy lại có giới hạn (Q3) và tách "Không chạy được" khỏi "Không tái hiện được".
- **Tái hiện vẫn nằm trước bước tạo ticket** như GĐ1. Lỗi ở phần chạy thật không được làm mất ticket: ticket vẫn tạo với Evidence phần code và dòng "Không chạy được" kèm lý do.

## 4. Giải pháp

### 4.1 Mục tiêu và phạm vi

| Trong phạm vi (GĐ2) | Ngoài phạm vi |
|---|---|
| Ticket **bug/task** đã READY, sau bước đọc code GĐ1 | Ticket feedback; ticket tạo tay ngoài bot (giữ như GĐ1) |
| Chạy trên **đúng môi trường của feedback**, mặc định Production (R1) | Thao tác ghi trên Production (bảng §4.3) |
| Luồng ghi chạy trên **Staging** mặc định hoặc **Test** khi yêu cầu chỉ rõ (R8) | Thao tác chạm hệ thống thật bên ngoài từ Staging/Test (luồng tiền trên Test bị chặn cho tới khi Owner xác nhận sandbox, Q7) |
| Tài khoản đúng **môi trường × vai** lấy từ `.env` trên gw-01; tài khoản Prod do Owner cấp riêng (R2) | Lách OTP, 2FA, captcha (hiện Prod chưa có, R7; nếu thêm sau ⇒ "Không chạy được — đăng nhập") |
| Webapp chạy bằng trình duyệt; App chạy bản web ở khung mobile (ví dụ 390×844, user agent mobile) | Tính năng chỉ native, emulator Android/iOS (xét sau) |
| Chụp ảnh từng bước, khoanh đỏ chỗ lỗi, gom network/console bằng nguyên kit `evidence` (R3) | Đo hiệu năng/tải, quét bảo mật |
| Evidence v2 trên ticket: phần code + phần chạy thật + ảnh | Sửa phần Evidence code của GĐ1 |
| Status v2 trên Project board (§4.5) | Đổi luật Status GĐ1 |
| Ghi commit bot đọc và "chưa xác định bản đang chạy" (Q2) | So phiên bản đang chạy với commit bot đọc (phase sau) |
| Dữ liệu bot tạo trên Staging/Test được đánh dấu bằng tiền tố trong tên/ghi chú, không dọn (Q8) | Tự dọn dữ liệu bot tạo |
| Bật/tắt bằng cấu hình; tắt thì chạy đúng như GĐ1 | |

### 4.2 Chọn môi trường và chặng chạy

| Loại case | Môi trường | Ghi chú |
|---|---|---|
| Lỗi **thao tác**, lỗi **vị trí UI/UX**, lỗi **hiển thị** | **Production** | Chỉ xem và thao tác giao diện theo §4.3 |
| Luồng có thao tác **ghi**: thanh toán, chuyển tiền, tạo đơn, tạo lịch hẹn… | **Staging** (mặc định) | **Test** khi case hoặc yêu cầu chỉ rõ |
| Case cần cả hai | **Hai chặng**: phần xem trên Production, phần ghi trên Staging (hoặc Test) | Evidence ghi rõ bước nào chạy ở chặng nào |

- **Chỉ chạy trên môi trường đã có URL và tài khoản trong `.env`** (Q1). Môi trường cần dùng chưa cấu hình ⇒ "Không chạy được — môi trường chưa cấu hình".
- **Gặp bước bị chặn trên Production** ⇒ dừng chặng Prod, chuyển phần còn lại sang Staging (hoặc Test theo yêu cầu). Môi trường đó chưa cấu hình ⇒ "Không chạy được — thao tác bị cấm trên Prod"; Evidence ghi các bước để người tái hiện tay.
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
| **Tái hiện được** | Lượt chạy hoàn tất và thấy đúng hiện tượng người báo mô tả. Có ảnh khoanh đỏ chỗ lỗi; nếu lỗi nằm ở API thì có request/response tương ứng |
| **Không tái hiện được** | Lượt chạy hoàn tất theo đúng các bước, đúng môi trường, nhưng không thấy hiện tượng. Ghi đã chạy những bước nào |
| **Không chạy được — môi trường** | Môi trường cần dùng chưa cấu hình, hoặc trang không tải/timeout sau tối đa 2 lần chạy lại (Q3) |
| **Không chạy được — đăng nhập** | Không đăng nhập được bằng tài khoản của môi trường × vai đó (sai thông tin, khoá, hoặc sau này có OTP/2FA/captcha) |
| **Không chạy được — tính năng native** | Hiện tượng chỉ có trên máy thật (camera, push, chia sẻ/chọn file, cảm giác chạm) |
| **Không chạy được — thao tác bị cấm** | Bước cần thiết bị cấm trên Prod và không có Staging/Test để chạy tiếp, hoặc là luồng tiền trên Test chưa xác nhận sandbox |

- "Không chạy được" **không bao giờ** được hiểu là "không có lỗi". Evidence luôn ghi lý do cụ thể và các bước còn lại để người tái hiện tay.
- Phần code (GĐ1) vẫn có kết luận riêng (Khớp code / Đã định vị / Chưa đủ thông tin / Không tìm thấy / Chưa tái hiện được). Evidence v2 hiển thị cả hai.
- Trần mỗi case là **5 phút**, chạy lại tối đa **2 lần** (Q3). Cách tính khi lượt chạy cho kết quả khác nhau: xem §9 câu mở 2 và 3.

### 4.5 Status v2 trên Project board (Owner chốt 04/12/2026)

Chỉ áp dụng cho ticket đi qua GĐ2. Luật Status GĐ1 giữ nguyên khi tính năng chạy thật tắt.

| Chạy thật | Đọc code | Status |
|---|---|---|
| **Tái hiện được** | bất kỳ | **Todo** |
| Không tái hiện được | Khớp/Đã định vị, tin cậy từ Trung bình | **Define** |
| Không tái hiện được | Yếu / không thấy | **Define** |
| **Không chạy được** (môi trường, đăng nhập, native, thao tác bị cấm) | chỉ dựa vào code | Lỗi **UI/UX** ⇒ **Define**; lỗi **logic** ⇒ **Todo** nếu Khớp/Đã định vị với tin cậy từ Trung bình, còn lại **Define** |

- Owner: *"Nếu chỉ dựa vào code thì Define cho các tính năng UI/UX, nếu về logic có thể Todo."* Bot phải phân loại UI/UX hay logic theo vị trí code đã chứng minh (giao diện FE ⇒ UI/UX; xử lý BE, API hoặc logic FE ⇒ logic). Evidence ghi rõ phân loại này để dev kiểm lại. Cách bot kiểm phân loại do Engineering Doc chốt.
- Các luật còn lại của GĐ1 áp nguyên cho GĐ2: Define thay cho label `needs-human` với bug/task; khi có tin bổ sung chỉ chuyển **Define → Todo** nếu lần mới đạt mức Todo và ticket vẫn ở Define; không bao giờ chuyển ngược, không đụng ticket người đã chuyển sang trạng thái khác; không đặt được Status thì ghi nhật ký cho Owner đặt tay.

### 4.6 Ảnh, dữ liệu thật và bảo mật

- **Ảnh có dữ liệu thật được phép đưa lên repo ticket hiện tại** (R5). Repo đang public và sẽ chuyển private khi deploy (R6).
- **Rủi ro (Master Doc §10):** trong lúc repo public, ảnh và network từ Production là công khai, có thể bị lưu lại và không thu hồi được. Giảm thiểu, không đổi R5:
  - Tài khoản Prod của bot là tài khoản riêng, quyền thấp nhất, ít dữ liệu khách nhất có thể.
  - Cờ cấu hình **`allow_public_media` mặc định tắt**; Owner tự bật khi chấp nhận. Khi tắt, Evidence vẫn có đủ phần chữ (§6.6).
  - GĐ2 dự kiến bật sau GĐ1 P3; nếu lúc đó repo đã private thì rủi ro tự hết.
- **Không bao giờ có trong ticket, comment hay nhật ký:** mật khẩu, token, cookie, header xác thực, tên đăng nhập của tài khoản bot. Evidence chỉ ghi **vai** tài khoản (ví dụ "merchant", "customer", "admin") và môi trường.
- Ảnh chỉ lấy từ đúng lượt chạy của case đó; không dùng lại ảnh của lượt khác.

### 4.7 Chỉ số thành công

- **K1:** ≥ 60% case UI/thao tác kết luận "Tái hiện được" hoặc "Không tái hiện được" (không rơi vào "Không chạy được") sau 2 tuần chạy thử.
- **K2:** **0** request ghi lọt trên Production, đo bằng nhật ký chặn của runner và diễn tập có chủ đích ở cổng GĐ2.
- **K3:** 100% ticket có phần chạy thật ghi môi trường, vai tài khoản, commit bot đọc và dòng phiên bản ("chưa xác định bản đang chạy" cho tới phase sau, Q2). **0** mật khẩu hoặc token trong ticket và nhật ký.
- **K4:** **0** ảnh trùng hoặc ảnh không thuộc lượt chạy (kiểm bằng `nx-evidence-auditor` trên mẫu).
- **K5:** Phần chạy thật mỗi case không quá **5 phút** (Q3).

## 5. Luồng người dùng

```mermaid
flowchart TD
    A["Case bug hoặc task READY, bot giữ case"] --> B{"Tính năng chạy thật đang bật?"}
    B -->|Không| G1["Chạy đúng như GĐ1: chỉ đọc code"]
    B -->|Có| C["Nạp rule vai tái hiện từ Knowledge MCP"]
    C --> D["Đọc code như GĐ1: module, luồng FE API BE, nghi vấn"]
    D --> E["Dựng kịch bản từ code: màn hình, thao tác, API mong đợi"]
    E --> NV{"Hiện tượng chỉ có trên thiết bị thật?"}
    NV -->|Toàn bộ case| XN["Không chạy được: tính năng native, cần kiểm trên thiết bị"]
    NV -->|Một số bước| NP["Chạy phần web, bước native ghi cần kiểm trên thiết bị"]
    NV -->|Không| ENV
    NP --> ENV{"Loại case?"}
    ENV -->|Thao tác, vị trí UI/UX, hiển thị| PRD["Chặng Production: chỉ xem và thao tác giao diện"]
    ENV -->|Luồng ghi: thanh toán, chuyển tiền, đơn, lịch hẹn| CFG{"Staging, hoặc Test nếu yêu cầu chỉ rõ, đã cấu hình?"}
    CFG -->|Có| STG["Chặng Staging hoặc Test"]
    CFG -->|Không| XE["Không chạy được: môi trường chưa cấu hình"]
    PRD --> LG{"Đăng nhập được bằng tài khoản đúng môi trường và vai?"}
    STG --> LG
    LG -->|Không| XL["Không chạy được: đăng nhập"]
    LG -->|Có| RUN["Chạy từng bước, chụp ảnh mỗi bước, gom network và console"]
    RUN --> BL{"Gặp bước bị chặn?"}
    BL -->|Có, trên Production| CF2{"Staging hoặc Test đã cấu hình?"}
    CF2 -->|Có| STG
    CF2 -->|Không| XB["Không chạy được: thao tác bị cấm trên Prod"]
    BL -->|Có, luồng tiền trên Test chưa xác nhận sandbox| XT["Không chạy được: thao tác bị cấm trên Test"]
    BL -->|Không| ST{"Lượt chạy hoàn tất?"}
    ST -->|Lỗi mạng, timeout, trang không tải| RT{"Đã chạy lại đủ 2 lần hoặc hết 5 phút?"}
    RT -->|Chưa| RUN
    RT -->|Rồi| XR["Không chạy được: môi trường chập chờn"]
    ST -->|Có| OB{"Thấy đúng hiện tượng người báo?"}
    OB -->|Có| OK["Tái hiện được: khoanh đỏ chỗ lỗi"]
    OB -->|Không| NO["Không tái hiện được"]
    XN --> EV
    XE --> EV
    XL --> EV
    XB --> EV
    XT --> EV
    XR --> EV
    OK --> EV
    NO --> EV
    EV["Soạn Evidence v2: phần code và phần chạy thật kèm ảnh"] --> TK["Tạo ticket với Evidence v2"]
    TK --> SV{"Kết luận chạy thật?"}
    SV -->|Tái hiện được| TODO["Status: Todo"]
    SV -->|Không tái hiện được| DEF["Status: Define"]
    SV -->|Không chạy được| KIND{"Lỗi UI/UX hay logic?"}
    KIND -->|UI/UX| DEF
    KIND -->|Logic| KC{"Code Khớp hoặc Đã định vị, tin cậy từ Trung bình?"}
    KC -->|Có| TODO
    KC -->|Không| DEF
    TK --> UP{"Có tin bổ sung gắn vào ticket?"}
    UP -->|Không| END["Kết thúc"]
    UP -->|Có| RR["Tái hiện lại với thông tin mới"]
    RR --> NW{"Kết quả có điểm mới?"}
    NW -->|Có| CM["Thêm comment Evidence cập nhật, Define sang Todo nếu đạt"]
    NW -->|Không hoặc lỗi| LOG["Không comment, ghi nhật ký"]
```

Các nhánh lỗi chính:

| Tình huống | Bot làm gì | Kết luận | Status |
|---|---|---|---|
| Bước bị chặn trên Prod, Staging đã cấu hình | Dừng chặng Prod, chạy phần còn lại trên Staging | Theo kết quả chặng Staging | Theo §4.5 |
| Bước bị chặn trên Prod, không có Staging/Test | Dừng, ghi các bước còn lại | Không chạy được — thao tác bị cấm trên Prod | UI/UX ⇒ Define; logic ⇒ theo code |
| Đăng nhập lỗi | Dừng, không đoán mật khẩu | Không chạy được — đăng nhập | UI/UX ⇒ Define; logic ⇒ theo code |
| Cả case là tính năng native | Không chạy | Không chạy được — tính năng native | UI/UX ⇒ Define; logic ⇒ theo code |
| Lượt chạy chập chờn | Chạy lại tối đa 2 lần trong 5 phút | Kết quả lượt hoàn tất, hoặc Không chạy được — môi trường | Theo §4.5 |

## 6. Wireframe

Tính năng không có màn hình mới. "Giao diện" là mục Evidence v2 trong body ticket GitHub và các comment cập nhật. Phần code giữ nguyên mẫu GĐ1 ([Product Doc GĐ1 §6](code-repro-noissue_product_261202_v1.0.0.md)); GĐ2 thêm một mục **chạy thật** ngay sau đó.

Mọi ví dụ dưới đây là minh hoạ: commit, đường dẫn, số liệu, ảnh và nội dung là giả định, không lấy từ hệ thống thật. Không có tên đăng nhập hay URL thật.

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
- Network chỉ ghi request liên quan tới kịch bản: method, đường dẫn (tham số thay bằng `{tên}`), mã trạng thái, thời gian. Lỗi API thì thêm phần thân response rút gọn tới trường liên quan.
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
  Response rút gọn: `{"parts":[3.33,3.33,3.33],"total":9.99}`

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

### 6.4 Evidence v2 trong body ticket task

Giống 6.1–6.3. Với task, phần chạy thật cho thấy **hiện trạng** của màn hình hoặc luồng cần đổi. Tên kết luận cho task đang chờ Owner chốt (§9 câu mở 6); cho tới lúc đó dùng ba tên của §4.4. Phần code giữ "Vùng code cần sửa" và "Ảnh hưởng" như GĐ1 §6.2.

### 6.5 Comment Evidence khi có tin bổ sung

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

Status: Define → Todo.
```

Comment chỉ nêu phần khác lần trước, không chép lại toàn bộ Evidence, và chỉ thêm khi có điểm mới (luật GĐ1).

### 6.6 Khi `allow_public_media` đang tắt

Phần chữ giữ nguyên (bước, network, console, kết luận). Ảnh không được đính; thay bằng một dòng:

```text
> Ảnh của lượt chạy được lưu trên gw-01, chưa đính vào ticket vì repo ticket đang public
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
### Status: ✅ Pass (không áp dụng)

Không có UI web mới. Evidence v2 và comment dùng Markdown của GitHub, theo cùng quy ước với mẫu Evidence GĐ1 và các template ticket hiện có. Không có token hay giá trị hardcode nào cần kiểm.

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

## 9. Câu hỏi mở

Các điểm Master Doc chưa nói rõ. Mỗi câu có đề xuất; **chưa áp dụng** cho tới khi Owner chốt.

| # | Câu hỏi | Đề xuất |
|---|---|---|
| 1 | Đăng nhập lỗi có được thử lại không? Thử lại nhiều lần có thể khoá tài khoản Prod của bot. | Không thử lại khi sai thông tin hoặc tài khoản bị khoá; chỉ thử lại khi lỗi mạng/timeout (tính vào 2 lần chạy lại của Q3). Ghi nhật ký để Owner kiểm tài khoản. |
| 2 | Các lượt chạy cho kết quả khác nhau (ví dụ lượt 1 thấy lỗi, lượt 2 không) thì kết luận gì? | Chỉ chạy lại khi lượt trước **không hoàn tất** (lỗi mạng, timeout, trang không tải). Lượt hoàn tất đầu tiên quyết định kết luận. Không chạy lại một lượt đã hoàn tất chỉ để "thử xem có lỗi không". |
| 3 | Trần 5 phút tính cho cả các lần chạy lại và cả hai chặng, hay cho từng lượt? | Tính cho **toàn bộ phần chạy thật của một case**, gồm mọi lượt và mọi chặng. Hết giờ thì dừng, kết luận theo lượt hoàn tất gần nhất; chưa lượt nào hoàn tất ⇒ "Không chạy được — môi trường". |
| 4 | Case hai chặng: chặng Prod không thấy lỗi nhưng chặng Staging thấy thì kết luận gì? | "Tái hiện được (trên Staging)", Status Todo theo §4.5. Evidence luôn ghi môi trường của chặng tái hiện được và lưu ý Staging có thể khác Prod (§6.2). |
| 5 | Mức chi tiết của network trên ticket khi repo còn public: có đưa phần thân request/response chứa dữ liệu khách không? | Chỉ ghi method, đường dẫn, mã trạng thái, thời gian. Thân response chỉ đưa khi lỗi nằm ở API, rút gọn tới trường liên quan. Token, cookie, header xác thực luôn che. Theo cùng cờ `allow_public_media`: khi tắt thì không đưa phần thân. |
| 6 | Với **task** (yêu cầu mới, không phải lỗi), kết luận chạy thật dùng tên gì? Master chỉ có "Tái hiện được / Không tái hiện được / Không chạy được". | Dùng "Đã thấy hiện trạng" cho task, tương đương "Tái hiện được" khi đặt Status. Nếu Owner muốn giữ đúng ba tên, dùng "Tái hiện được" cho cả task. |
| 7 | Tin bổ sung có luôn chạy thật lại không, hay chỉ khi tin đó đổi bước, màn hình hoặc môi trường? | Chạy thật lại chỉ khi tin bổ sung thêm hoặc đổi bước, màn hình, dữ liệu hay môi trường; còn lại chỉ đọc code lại như GĐ1. Giảm thời gian và số lần đăng nhập Prod. |
| 8 | Tiền tố đánh dấu dữ liệu bot tạo (Q8) cụ thể là gì? | Một chuỗi cấu hình được, ví dụ `[bot-repro]`, đặt ở đầu tên hoặc ghi chú. Engineering Doc chốt giá trị mặc định. |

## 10. Tài liệu liên quan

- **Master Doc GĐ2:** [code-repro-runtime-noissue_master_261204_v1.0.0.md](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md)
- **Master Doc GĐ1:** [code-repro-noissue_master_261202_v1.0.0.md](../00-master/code-repro-noissue_master_261202_v1.0.0.md)
- **Product Doc GĐ1:** [code-repro-noissue_product_261202_v1.0.0.md](code-repro-noissue_product_261202_v1.0.0.md)
- **Engineering Doc GĐ1:** [code-repro-noissue_engineering_261202_v1.0.0.md](../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md)
- **Danh mục module Nexora:** [code-repro-noissue_module-catalog_261202_v1.0.0.md](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md)
- **Tasks Doc GĐ1:** [code-repro-noissue_tasks_261203_v1.0.0.md](../04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md)
- **Knowledge MCP Master Doc:** `skill-repo-vlink/docs/knowledge-mcp/00-master/knowledge-mcp-noissue_master_261204_v1.0.0.md`
- **Skill và rule dùng lại:** `evidence`, `e2e-setup`, `harness/rules/evidence-discipline.mdc`
- **Engineering / QA / Tasks Doc GĐ2:** chưa tạo

## 11. Changelog

| Thời gian | Phiên bản | Thay đổi |
|---|---|---|
| 04/12/2026 10:30 | v1.0.0 | Bản nháp đầu theo Master Doc GĐ2 v1.0.3 (Owner duyệt 04/12/2026). Áp R1–R8, Q1–Q8 và Status v2. Thêm luồng người dùng với các nhánh: chặn trên Prod chuyển Staging, đăng nhập lỗi, tính năng native, chạy lại tối đa 2 lần, Status UI/UX và logic khi không chạy được. Wireframe Evidence v2: một chặng, hai chặng, không chạy được, task, comment cập nhật, khi tắt `allow_public_media`. 8 câu hỏi mở kèm đề xuất. |
