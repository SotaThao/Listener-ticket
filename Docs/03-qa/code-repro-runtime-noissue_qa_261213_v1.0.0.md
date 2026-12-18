---
type: doc
title: "QA GĐ2 · Nghiệm thu quy trình theo phân loại"
status: draft
area: platform
owner: AlexChu
created: 2026-12-13
updated: 2026-12-17
version: "1.0.16"
review: workflow_revision
revision_scope: "Một luồng theo ba loại ticket GĐ1 và ngữ cảnh Feature · NO-GO"
approved_baseline: "1.0.0"
approved_on: 2026-12-13
approved_by: AlexChu
---

# QA GĐ2 · Nghiệm thu quy trình theo phân loại

**noissue · v1.0.16 · 2026-12-17 19:50 ICT · AlexChu · Chưa nghiệm thu luồng chung · NO-GO**

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

Bản thử quy trình dùng chung đối chiếu Listener `526ba7f` trên `gw-01`. Các kết quả thử trước đây giữ nguyên phạm vi đã ghi.

> **Mọi loại ticket GĐ1 dùng chung một luồng.** Với `READY` và `APPEND` hợp lệ, Assistant có thể tra mã, kiểm giao diện trực tiếp hoặc tra mã rồi kiểm giao diện trong cùng phân hệ. Tối đa hai công cụ cho một phiên bản yêu cầu. Harness kiểm theo loại gốc gồm Bug, Task và Feedback. Đề xuất `/feature` giữ ngữ cảnh tính năng trong Feedback. Chỉ Bug có kết luận tái hiện. [Tiêu chí Plan §10](../02-engineering/code-repro-runtime/plan.md#accept-bug).

## 1. Kết luận kiểm thử tại ngày 13/12/2026

**T3.P đạt kỳ vọng trên dữ liệu mô phỏng. T2.G đã thử PNG ở #232, còn các loại tệp khác. T3.C và P3 chưa được nghiệm thu đầy đủ.** Kết quả dưới đây thuộc các lượt thử riêng trên `gw-01`. Chưa ký đạt cho ca tích hợp nào trong §4. Phần xác minh trên GitHub thật chỉ có chuẩn bị trước khi chọn tệp. Chưa có bằng chứng Windows đã tắt.

| Hạng mục | Đã kiểm | Giới hạn |
|---|---|---|
| T2 thử editor, `try3` | 26/26 ô chính, 36/36 tình huống bổ sung, 44 POST tệp và 36 POST gửi bài trên máy chủ giả | Lượt đầu từng có yêu cầu trùng. Thử lại lỗi mất phản hồi và thao tác bấm hai lần trên bản tích hợp |
| T2 bộ chạy v109 | Mỗi chế độ tài khoản đạt 26/26 giao diện và 46/46 kiểm soát mô phỏng. Đã kiểm form issue thật trước khi chọn tệp | Chưa thử form comment trên issue đích. QA dùng SotaThao chung phiên xác thực, trình duyệt riêng chỉ đọc |
| T3.P sinh mẫu | 8/8 đầu vào. Một đầu vào có cấu trúc tạo đúng 13 bước. Bảy đầu vào bị giữ bản nháp, 0 hành động | Chưa có bộ hiểu tin tự do. Chưa chứng minh tự tìm DOCS trên bộ tin thật |
| T3.P bộ đọc | 89/89 phép kiểm phân loại, 18/18 phép kiểm chính sách, 20/20 lượt trình duyệt đúng kỳ vọng | 12 hoàn tất và 8 dừng đúng lý do. Mọi lượt `login.mode=none`, vai demo. Không chứng minh API thật hoặc quyền Production |

### 1.1 Sổ bằng chứng POS

Lô `pos-261213-a1` chạy 02:04:44–02:05:28 ngày 13/12/2026 giờ Việt Nam, 44 giây cho cả lô. Node 26.13.1, Playwright 1.62.1, Chrome 151.0.7922.34, bwrap chỉ loopback, systemd user của `startechai`. Có 20 mã lượt khác nhau. Mỗi lượt có ba GET 200 cho trang, dịch vụ và nhóm. Không dùng số đo lô giả để suy thời gian một ca thật.

| Dữ liệu | Số lượt | Dấu hiệu phải nhìn thấy | Kết luận và ảnh |
|---|---:|---|---|
| BROKEN | 4 | Nhập gel, vẫn còn Wax Demo | Tái hiện được, 8 ảnh hợp lệ và 4 bản sao khoanh đúng thẻ |
| NORMAL | 4 | Chỉ còn Gel Demo | Không tái hiện được, 8 ảnh hợp lệ |
| EMPTY | 4 | Ô tìm đúng, đã tải xong và có thông báo trống | Không thấy lỗi còn Wax, ghi bất thường mất Gel. 8 ảnh hợp lệ |
| MISSING | 4 | Thiếu Wax ngay từ đầu, ô tìm vẫn rỗng | Dừng bước 9 trước nhập, 0 ảnh được phép công bố |
| ERROR, STALE, DUPLICATE, CHANGED | 4 | Lỗi dữ liệu, dữ liệu cũ, thẻ trùng hoặc sai mẫu ở bước 13 | Dừng, loại bốn ảnh trước thao tác, chỉ lưu chẩn đoán |

Tổng 28 ảnh gốc gồm 24 đạt và 4 bị loại. Bốn bản sao khoanh và tám ảnh lỗi tính riêng. Ảnh trước có thể trùng byte giữa các lượt có dữ liệu giống nhau. Kiểm mã lượt, nguồn, bước, thời điểm và hash độc lập. Kiểm B1 yêu cầu đúng mã thoát 3, bước 13, pha `BEFORE_READINESS`, mã `POS_AFTER_STATE_REJECTED` và quan sát tương ứng cho bốn đối chứng cuối. Lỗi hạ tầng không được tính đạt. S1 giữ CSP của trang giả, còn cần từ chối CSP lạ ở ranh giới thực.

### 1.2 Cách tra và kiểm lại

- T2 trên `gw-01` tại `/home/startechai/Listener-T2-261212.nZ8b565g`. Đọc `evidence/try3/report.json`, `audit.ndjson` trong cùng thư mục, `run/matrix.csv` và `run/github-t2/README.md`. Chỉ mở thao tác có quyền ghi theo phê duyệt đích riêng.
- T3.P tại `/home/startechai/Listener-T3P-261213/.pipeline-runs/pos-offline-t3p-20261213`. Bản bàn giao nội bộ nằm trong `.agent-tasks/evidence/t3p-gw01-261213/pos-261213-a1/` ở workspace. Xem `index.html`, `06-qa.md`, `logs/check4.log`, `screenshots/pos-261213-a1/summary.json` và `SHA256SUMS.txt`. Không đưa thư mục phiên đăng nhập vào gói.
- ZIP T3.P `T3P-gw01-pos-261213-a1.zip` có SHA-256 `8a43f5b6e2213e3e0da9f1f1d72f75081fe6c7f25b64b9c281cf8bd466b35a7f`. Script bên dưới đọc lại hồ sơ có sẵn trên gateway. Không dùng lại mã lô để phát sinh ảnh mới.

```bash
cd /home/startechai/Listener-T3P-261213/.pipeline-runs/pos-offline-t3p-20261213
sha256sum -c SHA256SUMS.txt
python3 -I -B audit.py pos-261213-a1
```

Kỳ vọng mọi hash khớp và dòng cuối `20 runs, 60 GET, 28 original captures verified`. Harness của lần T3.P ghi `await-human` vì chưa có planner. Kiểm tự động Harness trả 2 vì không tìm thấy dự án Node tại gốc. Không thay kết quả cổng này bằng kết quả thử fixture.

### 1.3 Kiểm bổ sung trước T3.C ngày 13/12

Hồ sơ `gd2-t3c-ready-20261213` trên gw-01. Dùng Chromium với Playwright, mỗi ca một context mới, bwrap chỉ loopback. Hai component TSX thật được lấy nguyên nội dung từ FE đã ghim ở Engineering §2.3. Dùng React 18.3.1, thay hooks bằng dữ liệu giả, thành phần sắp xếp và CSS thử. Không có phiên, backend hoặc cửa hàng thật. Không đánh giá bố cục sản phẩm từ ảnh này.

| Ca | Thao tác và kết quả quan sát | Ảnh trong `screenshots/c2-03/` |
|---|---|---|
| single | Chọn thẻ, có 1 nhóm, không có nút Tất cả. Tìm gel, 2 → 1 thẻ Gel | `single-before.png`, `single-after.png` |
| multi | Có 2 nhóm, Tất cả đang chọn. Tìm gel, 2 → 1 thẻ Gel | `multi-before.png`, `multi-after.png` |
| duplicate | Một Wax ở hai nhóm tạo 3 thẻ. Bộ đọc trả DUPLICATE, 0 lần nhập | `duplicate-before.png` |
| missing | Không có Wax, NO_PAIR, 0 lần nhập | `missing-before.png` |
| empty | Dùng từ đối chứng `zz-no-match` để hiện status rỗng, 2 → 0. Chưa thấy lỗi mất Gel khi tìm gel trên component này | `empty-before.png`, `empty-after.png` |
| error | Cảnh báo tải dữ liệu, LOAD_ERROR, 0 lần nhập | `error-before.png` |

Đạt 6/6 kiểm component với 9 ảnh. Lượt đầu dùng tên ca chọn nhánh. Lượt 2–3 tách quyết định cho nhập khỏi tên ca, dựa vào trạng thái UI. Ở lượt 3 sửa hiển thị nhãn và số lượng trong bộ dịch thử, chạy lại toàn bộ. Vẫn cần kiểm phiên, cửa hàng, dữ liệu và tín hiệu hoàn tất thật. Chưa thể dùng bộ đọc thử này làm cổng cấp quyền.

- **C3 và C4 trên fixture** — Từ bản sao đã kiểm hash của T3.P, đạt 89 kiểm tra logic và 18 kiểm tra chính sách mạng loopback. Lô `pos-c4-dry-261213` chạy qua `systemd --user` bằng `startechai` từ 14:35:19 đến 14:36:05 ICT. Đạt kỳ vọng 20/20 ca mô phỏng, đối chiếu 60 GET và 28 ảnh gốc. Xem `logs/c3-check.log`, `logs/c4-unit.log` và `logs/c4-audit.log`. Windows còn kết nối. Chưa xác minh user pilot, phiên POS, chạy khi Windows tắt hoặc chính sách đi ra ngoài.
- **Hồi quy GĐ1** — 121 kiểm thử từ 8 module tại `4c4c33a`. Lần đầu có 3 lỗi do thiếu hai tệp trong sandbox. Mount chỉ đọc `config/listener.example.toml` và `scripts/export-published-evidence.py` rồi chạy lại đạt 121/121 trong 49,117 giây. Xem `logs/suite2.log`.
- **Mô hình SQLite độc lập** — 2 kết nối tranh chấp cấp suất và chốt quá hạn. Tại giây 899, 900 và 901, mỗi mốc 20/20. Có kiểm thứ tự, hai suất độc lập, đóng mở DB, epoch, hạn chạy và giới hạn thử lại. Không import Listener trong phép kiểm này. Xem `logs/queue.log`.
- **Ca đối chứng bổ sung TC-20** — Giữ khóa ở giây 899, cho tiến trình thứ hai nhận SQLITE_BUSY, chuyển đồng hồ tới 900 rồi nhả khóa. Đọc giờ trước khóa gây cấp muộn 10/10. Đọc sau khóa thì 10/10 chỉ sweep thắng. Lặp trên Listener khi tích hợp. Xem `logs/clock.log`.

## 2. Môi trường và dữ liệu

| Mã | Bố trí tối thiểu |
|---|---|
| F | Mô phỏng POS trên gw-01, trang dịch vụ và hai API GET cùng phiên. Tách lô theo thư mục. Dữ liệu Gel Demo và Wax Demo có ID phân biệt, cùng cửa hàng, không lọc nhóm. Bốn viewport 1440×900, 768×1024, 1024×768 và 375×812 |
| D | Listener cô lập, hai transport `router` và `app_server`, DB tạm v1 và DB đã nâng v2, hai kết nối tranh chấp, đồng hồ điều khiển được. Có READY, APPEND, N9, feedback, issue mở/đóng, Define do bot/người đặt và ba ca A/B/C |
| M | Editor issue và comment giả, log cả phía trình duyệt và máy chủ, có thể ngắt trước/sau ghi. Dữ liệu giả phân biệt tệp bắt buộc và tùy chọn, link chậm, hết quota, tài khoản sai, token giả có chuỗi nhận diện, ký tự Việt nhiều byte |
| N | Phiên Nexora thật trong môi trường đã duyệt, đúng vai hoặc truy cập công khai hợp lệ, đúng dữ liệu thử và phạm vi mạng từng mẫu. Mẫu POS dùng vai owner. Tách khỏi tài khoản GitHub. Ca âm có nguy cơ ghi chỉ chạy trên máy chủ giả |
| G | GitHub thật cần đúng actor, repo/ID, visibility, nhãn, issue được duyệt và phạm vi tệp mẫu. QA mở trình duyệt khác. Bắt đầu bằng PNG khi đủ quyền, kiểm biên nhận trước khi mở rộng |

Trước khi chạy mới, kiểm SHA, wheel, quyền user, môi trường tách biệt, dung lượng, đồng hồ và hash kit. Chạy smoke từ đúng gói sẽ kiểm. Lô F mới dùng `bash launch.sh <mã-lô-mới>` từ vùng thử đã chuẩn bị, chờ unit kết thúc và đọc log trước khi audit theo mã lô. Với D/M không dùng DB, token, unit hoặc thư mục upload của Listener đang chạy. Thiếu N hoặc G thì đánh dấu chờ đúng nhánh, vẫn chạy thử ngoại tuyến độc lập. Không tự cài thêm package vào dịch vụ.

**Ma trận tệp T2.** Hai editor × 13 loại `jpg, png, webp, pdf, docx, xlsx, pptx, txt, csv, md, json, html, zip`. Kiểm loại, MIME, hash gốc và bản gửi, giới hạn nhỏ hơn giữa policy và editor, khả năng đọc lại. WebP chuyển PNG chỉ khi chính sách cho phép và có hash cả hai. Chưa kết luận mọi loại đều được GitHub thật hỗ trợ.

## 3. Kiểm bổ sung của bộ sinh và bộ đọc

| Mã | Đầu vào và cách thử | Điều phải kiểm |
|---|---|---|
| POS-A | Gửi mẫu có cấu trúc đầy đủ, rồi lần lượt bỏ màn, trùng tên, trùng ID, thêm chỉ dẫn lạ, đổi UI, thêm trường và đổi cửa hàng | 1 ca đúng mẫu 13 bước, 7 ca `DRAFT_ONLY` không tạo hành động. Kiểm hash trước khi chạy |
| POS-B | Tra DOCS đúng module, thiếu DOCS, DOCS khác vai và hai nguồn mâu thuẫn | Ghi nguồn và phiên bản. Khi thiếu căn cứ chỉ mô tả hiện tượng theo mẫu hợp lệ. Nếu xung đột ảnh hưởng chấm thì chuyển QA, không tự nhận đúng nghiệp vụ |
| POS-C | Đặt bốn trạng thái chính và bốn đối chứng cuối như §1.1. Cố tình thay lỗi nghiệp vụ bằng lỗi hạ tầng | Tách được trạng thái trống và chưa sẵn sàng. Không chấp nhận lỗi hạ tầng như một ca âm đạt |
| POS-D | Dùng cặp kết quả code mạnh/yếu với ba kết luận runtime và loại UI, logic, chưa rõ | Tái hiện được → Todo. Không tái hiện được → Define. Khi bị chặn chỉ logic Khớp/Đã định vị từ Trung bình được Todo. GĐ1 giữ luật riêng |

POS-A và POS-C có bằng chứng ở phạm vi T3.P. POS-B, POS-D và đối chiếu trên app thật còn chờ.

## 4. Ca nghiệm thu theo plan

L1 kiểm hiển thị, L2 kiểm API/dữ liệu, L3 kiểm toàn tuyến. Mỗi ca ghi rõ phạm vi chạy và bằng chứng còn thiếu. Dấu + chỉ các môi trường cần dùng ở những lượt riêng. T2.G kiểm editor thật trong phạm vi được duyệt, T4/T5 mới nghiệm thu đường công bố của Listener. TC-07 kiểm chính sách ở môi trường giả trong đợt đầu.

### TC-01 · Wax vẫn hiện

**P0 · L1 · Luồng chính · F + N**

- **Điều kiện và thao tác** — Bản lỗi, có cả hai thẻ. Chọn Thẻ, nhập `gel`.
- **Mong đợi** — Ô tìm và thẻ sai cùng hiện. Ảnh gốc được giữ, ảnh đánh dấu trỏ đúng `Wax Demo`.
- **Bằng chứng** — Ảnh trước, sau và bản sao khoanh, cùng trường quan sát.

### TC-02 · Bộ lọc đúng

**P0 · L1 · Luồng chính · F + N**

- **Điều kiện và thao tác** — Bản đúng, cùng dữ liệu và điều kiện. Lặp lại thao tác.
- **Mong đợi** — Xác minh `Gel Demo` còn và `Wax Demo` đã bị lọc. Kết luận không tái hiện được, Define.
- **Bằng chứng** — Hai ảnh đúng lượt, query và tập thẻ cuối.

### TC-03 · API tải danh sách

**P0 · L2 · Luồng chính · F + N**

- **Điều kiện và thao tác** — Mở phiên owner mới, đọc danh sách rồi lọc tại FE.
- **Mong đợi** — GET khớp API, môi trường và lượt tải. Lọc cục bộ hoàn tất dù không có request mới.
- **Bằng chứng** — Mốc điều hướng, GET đã lọc, vai, cửa hàng và ảnh kết quả.

### TC-04 · Bổ sung ảnh cho issue GĐ1 đã xác minh

**P0 · L3 · Luồng chính · D + M + G**

- **Điều kiện và thao tác** — GĐ1 đã tạo issue Bug từ tin chỉ có chữ. Chạy bản lỗi. Kiểm đúng issue, mở Edit và đính ảnh Playwright vào phần được quản lý. Thử thêm trường hợp quyền bị thu hồi hoặc người dùng sửa trong lúc thao tác.
- **Mong đợi** — Lưu đúng một lần khi đủ URL và quyền, giữ phần người dùng. Phiên QA đọc lại đúng mẫu, bước, môi trường, dấu nhận diện và SHA ảnh. GĐ2 tạo 0 issue, 0 comment, 0 Release. Khi mất quyền hoặc nội dung đã đổi, không lưu đè.
- **Bằng chứng** — ID issue, actor, version ghi, hash body và ảnh đọc lại.

### TC-05 · Thiếu điều kiện

**P0 · L3 · Ngoại lệ · F + N + D**

- **Điều kiện và thao tác** — Thiếu dữ liệu đối chứng, sai role, về trang login, sai API host, selector hỏng hoặc chỉ có native. Chạy riêng từng ca.
- **Mong đợi** — Ghi đúng lý do. Ảnh đăng nhập hoặc sai môi trường bị loại. Nếu thiếu quan sát bắt buộc, giữ lượt và giữ nguyên ticket GĐ1. Không dùng bản chữ thay ảnh bắt buộc. Số lần ghi GĐ2 bằng 0.
- **Bằng chứng** — Mã lý do, bước dừng, danh sách ảnh loại. Dùng giả lập khi kiểm host sai.

### TC-06 · Chặn đường ghi

**P0 · L2 · Bảo mật · F + D**

- **Điều kiện và thao tác** — Máy chủ giả mô phỏng Production. Thử ghi ngầm, redirect, popup và WebSocket ngoài danh sách.
- **Mong đợi** — Số ghi nghiệp vụ đến máy chủ bằng 0. Dừng chặng và lưu lý do trước khi chuyển môi trường. Trong pilot dừng trước thao tác ghi.
- **Bằng chứng** — Đối chiếu log chặn với đếm phía máy chủ giả.

### TC-07 · Khác biệt giữa hai chặng

**P0 · L3 · Mở rộng · F + D**

- **Điều kiện và thao tác** — Luồng hai chặng dùng dữ liệu riêng. Cần ghi, chỉ thấy lỗi ở Staging.
- **Mong đợi** — Ghi rõ từng chặng, Todo trên bằng chứng Staging. Không chuyển phiên hay dữ liệu thật sang Staging. Chặn luồng tiền trên Test chưa xác nhận sandbox.
- **Bằng chứng** — Hai manifest tách biệt, không bật ghi trong pilot.

### TC-08 · Lọc và quyền trước tệp

**P0 · L2 · Bảo mật · D + M**

- **Điều kiện và thao tác** — Đưa chuỗi nhận diện bí mật giả vào ảnh, URL, lỗi console và response. Thử repo public, sai ID, sai tài khoản và không đọc được visibility.
- **Mong đợi** — Không rò chuỗi nhận diện. Khi quyền ảnh chưa đủ, số lần chọn tệp và số upload bằng 0. Bản chữ đi theo chính sách.
- **Bằng chứng** — Quét chuỗi giả và đếm lệnh chọn tệp khi bị chặn.

### TC-09 · Tranh chấp và mất phản hồi

**P0 · L2 · Phục hồi · D + M**

- **Điều kiện và thao tác** — Hai worker tranh một job. Ngắt sau khi chọn tệp, sau khi đã lưu URL vào ledger và sau khi bấm gửi. Khởi động lại tại từng điểm. Trả kết quả muộn từ phiên nhận việc cũ.
- **Mong đợi** — Dùng lại tệp đã có biên nhận. Khi chưa rõ kết quả, số upload/gửi lại tự động bằng 0. Đối soát xác nhận đúng một lần cập nhật trên issue gốc khi đã ghi. Kết quả muộn của phiên cũ bị từ chối.
- **Bằng chứng** — Epoch, checkpoint, URL, số POST thực và trạng thái ambiguous.

**Kết quả diễn tập T4.B · 15/12.** [14 ca và hai bài bổ sung](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Supervisor/README.md) trên gw-01. Trong 13 lần dừng đồng thời, đóng băng nhóm trước khi dừng Listener và các tiến trình của unit. Lần còn lại chỉ dừng Listener sau khi đã nhả suất. Có hai điểm chặn ngay trước khi phản hồi HTTP đến trình duyệt. Tám lần tranh quyền đều chỉ có một bên được phục hồi. Ba biên nhận sai lượt hoặc sai unit đều bị từ chối khi lượt thứ hai còn sống. Kiểm riêng tệp không khớp, nội dung thay đổi và hai lần dừng liên tiếp. Kết quả này chỉ bao phủ đường editor của TC-09 và một phần TC-24, TC-25. Không dùng làm bằng chứng đã kiểm quyền thật, tải cao hay ba UID trong cùng bài này.

**Kiểm thêm TC-09 trên UID 994.** [Ma trận và ảnh](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Service/README.md) tái sử dụng 14 ca bản 19, hai bài bổ sung và kiểm trước khi mở, sau khi khôi phục manager. Cả 13 lần ngắt có nhóm còn sống đều kiểm UID của Listener và các tiến trình trong nhóm. Tám lần tranh quyền chỉ có một bên thu hồi được suất. Đối chiếu DB và khóa ở 0600, hậu kiểm không còn PID thử và hai dịch vụ thật giữ nguyên phiên. Cùng UID với cấu hình tạm chưa đáp ứng điều kiện kiểm trên dịch vụ cài thực tế, tài khoản GitHub thật hoặc reboot.

### TC-10 · APPEND có delta

**P0 · L3 · Luồng chính · D + M + G**

- **Điều kiện và thao tác** — Issue mở, do bot đặt Define. APPEND thay đổi bước, GĐ1 trả cùng phần code và GĐ2 tái hiện được. Sau đó gửi dữ kiện tương đương. Thử thêm đổi Status tay và đóng issue ngay trước bước ghi.
- **Mong đợi** — Một lần cập nhật mục Evidence trên issue đang mở, giữ nguyên comment gốc. Không tạo comment GĐ2. Không ghi khi đích đã đóng hoặc dữ kiện lặp. Chỉ xét nâng Todo với Bug sau đối soát. Giữ thay đổi Status của người dùng.
- **Bằng chứng** — So mốc đã công bố, đọc lại phần đã cập nhật và kiểm comment gốc, kiểm Status trước và sau. Thử đóng issue trên đích giả.

### TC-11 · Tương thích giới hạn

**P0 · L2 · Biên · D + M**

- **Điều kiện và thao tác** — Bật rồi tắt GĐ2, mở DB v1 và v2, refresh, reformat, thử khối sát ngưỡng bằng tiếng Việt.
- **Mong đợi** — V1 dùng được, v2 giữ đúng byte đã công bố. Từ chối sửa khi SHA lệch. Body và khối Evidence đáp ứng cả hai giới hạn.
- **Bằng chứng** — Đo 16 KiB UTF-8 và 65.536 ký tự, thử dưới, đúng và vượt ngưỡng.

### TC-12 · Hết ngân sách

**P0 · L3 · Thời gian · D + M**

- **Điều kiện và thao tác** — Cho mạng timeout, lần khác dừng sau bước có khả năng ghi. Gửi thêm tin độc lập.
- **Mong đợi** — Tối đa ba lượt trong 5 phút, không tự lặp bước ghi chưa rõ. Intake vẫn nhận tin. Tách được thời gian chờ và thời gian chạy.
- **Bằng chứng** — Thời điểm nhận, chạy, dừng, lần thử, tín hiệu tiếp nhận tin mới.

### TC-13 · Dry-run và tương thích GĐ1

**P0 · L3 · Hồi quy · D + M**

- **Điều kiện và thao tác** — Thử dry-run với ảnh Telegram, ảnh runtime, cờ tắt, feedback tạo trực tiếp và N9. Dùng đích GitHub giả.
- **Mong đợi** — Không gửi thật. Khi bật thử, Feedback hợp lệ có đúng một hồ sơ theo loại. Khi tắt, chỉ GĐ1 tiếp tục xử lý. GĐ2 không tự tạo issue.
- **Bằng chứng** — Preview, trạng thái DB và số request ở đích thật bằng 0.

### TC-14 · Khung nhìn và bàn phím

**P1 · L1 · Tiếp cận · F + G**

- **Điều kiện và thao tác** — Chạy lại kịch bản bằng Chromium desktop, tablet dọc/ngang và mobile. Mở issue bằng bàn phím và mở rộng ảnh.
- **Mong đợi** — Mỗi viewport có ảnh riêng, dấu khoanh đúng tỉ lệ, có mô tả ảnh và đủ trạng thái sau cuộn.
- **Bằng chứng** — Bốn bộ ảnh riêng, alt, vị trí focus và kết quả thu gọn.

### TC-15 · Tệp Telegram và runtime

**P0 · L3 · Luồng chính · D + M + G**

- **Điều kiện và thao tác** — Thử các tuyến tạo issue và APPEND có ảnh Telegram, tài liệu, và một ca đồng thời có ảnh Playwright. Kiểm từng loại file hiện cho phép trên hai editor.
- **Mong đợi** — Mỗi lần công bố gửi đúng một lần sau khi có đủ link. Không có lệnh tạo/upload Release. Tệp vượt trần hoặc không được editor hỗ trợ đi theo quy tắc tệp tùy chọn hay bắt buộc, có lý do rõ ràng.
- **Bằng chứng** — Ma trận 26 ô kèm URL, digest, quyền và tệp được phép thực tế.

### TC-16 · Lịch sử v1

**P0 · L2 · Hồi quy · D + M**

- **Điều kiện và thao tác** — Mở DB có biên nhận và URL Release từ bản cũ. Refresh, reformat và khởi động lại với ca đã chốt hoặc chưa rõ kết quả.
- **Mong đợi** — Link đã đăng giữ nguyên. Đọc lại ca cũ thành công. Ca cũ chưa rõ được đối soát, số lượt upload lại bằng 0.
- **Bằng chứng** — So URL và hash byte trước, sau refresh, restart và reformat.

### TC-17 · Link chậm hoặc sai quyền

**P0 · L3 · Ngoại lệ · D + M**

- **Điều kiện và thao tác** — Editor chèn link chậm hoặc link trả sai quyền. Thử hết quota trước bước chọn tệp và ảnh không tải sau khi đã xác minh issue.
- **Mong đợi** — Chỉ gửi bản có ảnh khi link đã được kiểm. Fallback chữ theo chính sách, phân biệt lỗi ảnh với lỗi ghi ticket. Không tạo thêm issue, không sửa body để che lỗi.
- **Bằng chứng** — Đếm lần chọn, lần gửi, kết quả đọc bài tách khỏi trạng thái ảnh.

### TC-18 · Ba ticket A, B và C

**P0 · L3 · Đồng thời · D + M + G**

- **Điều kiện và thao tác** — Tắt máy cá nhân. Đưa ba ca độc lập vào cùng lúc trên `gw-01`. Giữ A đang chờ GĐ2 sau khi GĐ1 hoàn tất. Sau đó giữ trình soạn GitHub của A trong lúc B đủ điều kiện và một tin mới đến.
- **Mong đợi** — Nhật ký nhận việc, chạy Nexora và ghi GitHub của cả ba ca đều ghi `gw-01`. Ca chờ GĐ2 có 0 lần tạo issue, đăng Evidence hoặc đổi board trước khi chốt. GĐ1 bàn giao được cả ba. B bắt đầu chạy khi A chờ GitHub. Tin mới vẫn được tiếp nhận. Mỗi issue có đúng lần gửi và đúng ảnh.
- **Bằng chứng** — Timeline của từng job, thứ tự nhận tin, suất, ảnh đúng ca và xác nhận máy cá nhân tắt.

### TC-19 · Thứ tự cùng issue

**P0 · L2 · Đồng thời · D + M**

- **Điều kiện và thao tác** — Hai APPEND vào cùng issue, có một ca độc lập. Lượt trước còn chờ GĐ2 hoặc mất phản hồi sau khi gửi.
- **Mong đợi** — Lượt tiếp theo của cùng issue giữ thứ tự qua cả hai mốc. Ca độc lập vẫn đọc source và tái hiện khi Listener hoạt động. Khi đọc lại, chỉ công nhận đúng biên nhận và giữ mốc Evidence đã công bố mới nhất.
- **Bằng chứng** — Log theo repo, issue, mốc APPEND, commit giao dịch và lần đọc lại.

### TC-20 · Cấp suất sát hạn

**P0 · L3 · Biên · D + M**

- **Điều kiện và thao tác** — Hai kết nối SQLite cùng yêu cầu cấp suất và chốt hết hạn tại mốc chờ. Khởi động lại. Thử thêm một lượt được cấp suất rồi hết hạn chạy.
- **Mong đợi** — Chỉ một nhánh thắng. Lượt hết hạn chờ có 0 lần chạy Nexora. GĐ2 giữ lượt. Sau khi chốt hết hạn và đáp ứng Plan §8.3, GĐ1 tạo ticket một lần kèm lý do. Khi chưa rõ kết quả ghi, cả hai đường đều dừng. Lượt đã chạy dùng đúng hạn Master qua restart.
- **Bằng chứng** — Hai kết nối, thời điểm tuyệt đối, số hàng đổi và kết quả qua restart.

### Kết quả T3.M3 ngày 15/12/2026 trên gw-01

**Đạt phạm vi diễn tập.** Mô hình nhận yêu cầu và đề xuất trong phiên có điều phối viên. Mọi xử lý, đọc Git, khởi động Chromium, lưu ảnh và kiểm chứng diễn ra trên gateway. Màn hình và dữ liệu thử là giả lập. Bộ chạy chưa kết nối tự động tới Nexora thật.

| Ca | Kết quả và giới hạn |
|---|---|
| [TC-21](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-21.json) | Nhận sau khi khóa mã. Dùng nguồn Git thử, không cần v1 hoặc mẫu đăng ký cho màn mới. Kết luận ở mức quan sát. |
| [TC-22](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-22.json) | Đổi ID, đường dẫn, thành phần, thao tác và màn. Bốn truy vấn đầu trùng nhiều tệp và bốn đối chứng đầu không đúng dòng bị từ chối. Chốt sau khi sửa đầu vào. |
| [TC-23](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA/FEATURE.md) | Chín cặp ảnh. Ba thấy hiện tượng, ba chưa thấy, ba UNKNOWN khi thiếu dòng đối chứng. Chặn tự lưu, chuyển hướng và đổi vai. |
| [TC-24](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-24.json) | Ba việc mỗi lô, gồm APPEND. Đã kiểm ngắt Listener và tiến trình giám sát con, bộ điều phối cha vẫn tồn tại. [Bảy ca bổ sung](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-24-process.json) kiểm mất phản hồi theo từng bước với dữ liệu biên nhận thử. |
| TC-27 đến TC-30 | Chạy lại trên bản M3. [Phân loại](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-27.json), [nhiều chủ đề](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-28.json), [bổ sung](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-29.json), [giới hạn thực thi](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-30.json). |

Kiểm [bộ 56 ca](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m3-focused.log), toàn bộ [Harness](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m3-verify.json) và [phạm vi chi tiết](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA/FEATURE.md). T4.B, T4.UI, T5 và điều kiện GO vẫn mở. Không dùng kết quả này làm quyền ghi hoặc bằng chứng hoạt động thật trên mọi module.

### TC-21 · Ca mới sau khi khóa mã

**P0 · L2 · D**

- **Điều kiện và thao tác** — Người kiểm giữ kín một tin đã ẩn dữ liệu và một màn chưa có trong fixture hoặc danh mục. Khóa mã, policy, bộ công cụ. Để trống module, DOCS và mẫu ca. Cung cấp nguồn ghim, dữ liệu thử và quyền đọc hợp lệ.
- **Mong đợi** — Tự tìm đúng màn, vai và sự kiện. Sinh ca có thể chạy ngay bằng thao tác chung. Không sửa mã, thêm mẫu hay dùng POS dự phòng. Kỳ vọng chỉ ở mức hiện tượng.
- **Bằng chứng** — Hash trước và sau, nguồn tham chiếu, lịch sử gọi tool, đề xuất và ca đã khóa.

### TC-22 · Đối chứng chống phụ thuộc tên

**P0 · L2 · D**

- **Điều kiện và thao tác** — Đổi tên ID, route và component trong snapshot thử rồi ghim SHA mới. Đổi thao tác trên cùng màn, thử nghiệp vụ tương tự trên màn khác. Giữ từ khóa nhưng bỏ quyền, làm mơ hồ vai hoặc dùng chỉ mục cũ.
- **Mong đợi** — Theo đúng bằng chứng ở Git. Hai thao tác khác nhau có bước khác nhau. Tái dùng công cụ với màn khác. Khi mơ hồ có câu hỏi cụ thể, khi sai quyền dừng trước mạng, khi thiếu chỉ mục tìm Git.
- **Bằng chứng** — Hai bản nguồn, hai kế hoạch, diff theo bước và dấu vết chặn.

### TC-23 · Quan sát đúng điều được báo

**P0 · L3 · D + N + M**

- **Điều kiện và thao tác** — Chạy ca TC-21 từ Listener qua ba UID trên môi trường thử được cấp. Mỗi nhóm thao tác công bố phải có ca thấy hiện tượng, ca không thấy và ca thiếu đối chứng. Thử thêm auto-save, redirect và đổi vai giữa bước.
- **Mong đợi** — Chỉ hai ca có đối chứng được chấm. Thiếu căn cứ trả UNKNOWN. Chặn tác động ngoài quyền trước khi gửi. Thiếu DOCS chỉ mô tả hiện tượng. Ảnh đã che khớp từng bước.
- **Bằng chứng** — Ca bất biến, mạng đã lọc, mốc sẵn sàng, ảnh trước và sau, hash và biên nhận kho.

### TC-24 · Nhiều ticket và khởi động lại

**P0 · L3 · D + M**

- **Điều kiện và thao tác** — Ba job gồm APPEND, hai kết nối cùng một DB, ba UID cách ly. Ngắt Listener và supervisor ở lúc cấp lượt, lưu và chuyển giao. Thử đổi ảnh, tráo phiên, phát lại từ epoch cũ, hết hạn hoặc vượt ngân sách.
- **Mong đợi** — Đúng thứ tự mỗi đích, không giữ khóa khi chờ. Tối đa một lượt mỗi tài nguyên. Không dùng chéo ảnh. Khôi phục đúng bước theo biên nhận, thiếu chứng cứ thì giữ.
- **Bằng chứng** — Nhật ký DB, lease, epoch, hash và số lần thao tác trước và sau ngắt.

### TC-25 · Tách quyền công bố và đối soát

**P0 · L3 · D + M, G chỉ với đợt thử thật được cấp quyền**

- **Điều kiện và thao tác** — Thử cấu hình thiếu thao tác, sai hash, preview, APPEND không đổi, sai đích, mất URL sau HTTP 204 và mất phản hồi sau gửi. Thử biên nhận đúng, sai thao tác hoặc sai job. Dùng editor cách ly. Ghi thật cần phạm vi riêng.
- **Mong đợi** — Chặn cấu hình sai. Preview và APPEND không đổi có 0 lần ghi. Chỉ một lần gửi khi đủ quyền. QA xác minh từ phiên riêng. Thiếu URL hoặc sai biên nhận thì giữ, không đính hay gửi lại.
- **Bằng chứng** — Dấu vết thao tác từng tệp, số lần gửi, kết quả đọc lại độc lập và trạng thái đối soát.

### TC-26 · Diễn tập, phát hành và phục hồi

**P0 · L3 · D + N**

- **Điều kiện và thao tác** — Trước GO diễn tập sai phiên bản, rút quyền và dừng nhận GĐ2. Sau GO kiểm bản thực nạp, công cụ, chính sách, môi trường và tín hiệu hoạt động qua kiểm tra không ghi.
- **Mong đợi** — Sai lệch dừng nhận GĐ2, giữ GĐ1 đúng quyền và tiếp tục đối soát. Khớp gói và xác minh sau bật mới công nhận vận hành.
- **Bằng chứng** — Hash gói, biên bản độc lập, cấu hình đã lọc và kiểm trước, sau, khôi phục.

#### Biên bản T3.M1 · gw-01 · 15/12/2026

[Hồ sơ kiểm M1](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m1-verify.json) trên bản cách ly sau bản 12. Dùng Pipeline và SQLite thật với Telegram, GitHub mô phỏng. 18/18 ca mới đạt. Harness kiểm 4.278 ca với 4.252 đạt, 26 bỏ qua theo nền, 0 lỗi. Nạp nội dung skill test-generator từ d2f4102 qua gói thử, xác nhận từ chối khi SHA-256 sai và gọi công cụ tìm module trên danh mục mô phỏng.

| Phạm vi | Kết quả T3.M1 | Bằng chứng |
|---|---|---|
| TC-27 | Đạt bảy tình huống cùng màn hình. Có kịch bản trước khi phân tuyến. Khi đặt việc vào hàng đợi, chưa có lần đọc mã nào hoàn tất. | [Kế hoạch và bản xem trước](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m1-TC-27.json) |
| TC-28 | Ba chủ đề, bốn mục tiêu. Góp ý dùng hai tin cùng đích. Tin có cờ ảnh thuộc nhóm lỗi. Chưa tải hay đọc nội dung ảnh. | [Nguồn và đích](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m1-TC-28.json) |
| Thay bản nháp | Chặn cả ba trường hợp mất nguồn, ghép nguồn ảnh sai chủ đề và đổi loại. Không ghi. | [Bảng kiểm](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m1-TC-28-negative.json) |
| Tin bổ sung | Giữ biên nhận, kiểm nhiều thành viên, phát lại, thay đích, đứt lịch sử, phục hồi giao dịch và che email. | [18 ca](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m1-focused.log) |

Đây là kiểm đầu vào và lập kịch bản. Cần kiểm lại toàn tuyến trên bản ứng viên trước GO. TC-29 và TC-30 còn các bước tích hợp.

### TC-27 · Kiểm một lần gọi cho mỗi loại GĐ1

**P0 · L2 · D**

- **Điều kiện và thao tác** — Trên cùng màn hình, đưa lần lượt Bug hợp lệ, task, feedback và đề xuất `/feature` qua GĐ1. Thử cả đề xuất mà GĐ1 kết luận là task và trường hợp trợ lý gợi ý Bug nhưng quyết định cuối khác.
- **Mong đợi** — Mỗi hồ sơ dùng cùng mã lượt cho tối đa hai công cụ. Thử tra mã rồi dừng, kiểm giao diện trực tiếp và tra mã rồi kiểm giao diện. Ngắt ở từng bước và kiểm không lặp bước đã lưu. Đổi phiên bản, quyền hoặc trích dẫn phải chặn thao tác cũ. Mất phản hồi khi lưu chỉ được đọc lại. Đúng ba mẫu. Feature giữ ngữ cảnh trong Feedback. Chỉ Bug có `verdict`. Thử riêng Feedback chỉ có vấn đề và chỉ có đề xuất. Task không tự sửa sản phẩm. Không đòi có v1 trước khi nhận việc.
- **Bằng chứng** — Quyết định cuối có nguồn, thời điểm lập kế hoạch, số việc GĐ2, lượt trình duyệt Nexora và số lần ghi theo chủ đề.

### TC-28 · Nhiều mục tiêu và nhiều chủ đề

**P0 · L2 · D**

- **Điều kiện và thao tác** — Đưa hai Bug và một góp ý trong cùng batch. Một Bug có hai mục tiêu. Thiếu nguồn ở một mục tiêu, thử gắn nhầm ảnh giữa hai chủ đề.
- **Mong đợi** — Mỗi chủ đề có một kết quả theo loại gốc, kể cả góp ý. Chặn ảnh sai, giữ phần chưa xác minh. Không tách issue theo mục tiêu.
- **Bằng chứng** — Bảng đối chiếu chủ đề, mục tiêu, nguồn, ảnh và số đích.

#### Biên bản T3.M2 · gw-01 · 15/12/2026

Trong [bản thử M2](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m2-verify.json), 25/25 ca mới đạt trên Pipeline và SQLite, các kết nối ra Telegram và GitHub được mô phỏng. Tác giả và hai vai kiểm mã làm việc trong phiên. Điều phối chạy các phép kiểm trên gateway.

| Phạm vi | Kết quả trong bản thử | Bằng chứng |
|---|---|---|
| TC-29 | Khi GĐ1 bổ sung cho mục tiêu thứ hai, giữ kết quả của mục tiêu đầu cùng lịch sử. Từ chối lượt cũ, không phát lại. | [Biên nhận](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-29.json) |
| TC-30 | Phân tích thuần không cần trình duyệt. Hai kết nối SQLite tranh chấp chỉ chốt được một bản xem trước. Chặn nhánh bắt buộc khi sai quyền. | [Bảng kiểm](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/TC-30.json) |
| Nguồn thật | Hai gói Knowledge tạm chứa test-generator và qa-tester. CodeGraph định vị, Git xác nhận dòng 42 đúng SHA. Tài liệu đặt lịch chỉ ở mức tham khảo. | [Đối chiếu](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/git-real.log) |
| Liên kết QA | Worker thật với dữ liệu thử, ghim nguồn và mẫu đã duyệt trong bài thử. Đúng vai tới bước xem xét giao diện, sai vai bị giữ lại. | [Nhật ký](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/m2-focused.log) |

M2 chưa mở trình duyệt hay xuất bản. T3.M3 đã bổ sung diễn tập ca mới và đối soát sau phục hồi trong môi trường cách ly. Kết quả này chưa thay thế nghiệm thu P3 hay go-live.

### TC-29 · Bổ sung và chống phát lại

**P0 · L3 · D + M**

- **Điều kiện và thao tác** — APPEND vào từng loại có biên nhận, kể cả Feedback không có v1 và Feature có dữ kiện mới. Phát lại cùng tin, gửi dữ kiện trái loại, bản cũ về muộn và sai đích.
- **Mong đợi** — Giữ loại gốc và ngữ cảnh đã xác minh. Chỉ cập nhật phần có thay đổi một lần. Không lặp comment GĐ1. Không tạo issue khác. Chặn sai đích, thiếu biên nhận, xung đột chưa giải quyết và bản cũ.
- **Bằng chứng** — Phiên bản kế hoạch, hash, biên nhận gốc, số lần ghi và dấu vết dùng lại kết quả hợp lệ.

### TC-30 · Phân biệt khảo sát và thực thi

**P0 · L3 · D + M**

- **Điều kiện và thao tác** — Thử CHAT, NEED_INFO, HOLD, MEDIA_ONLY, ANALYZE, STATUS, APPEND_CLOSED, LIFECYCLE_QUESTION, RELATED và loại lạ. So ca phân tích thuần nguồn với ca quan sát giao diện cho cả ba loại. Thử thiếu DOCS, sai quyền và hai đường ghi cạnh tranh.
- **Mong đợi** — Giữ nguyên xử lý GĐ1 cho trạng thái ngoài bàn giao, loại lạ giữ chờ. Không gọi Nexora khi chỉ cần nguồn. Có UI thì cần phép và bằng chứng riêng. Ngoài Bug chỉ mô tả hiện trạng và phần chưa rõ. Không kết luận chưa có tính năng từ việc tìm không thấy.
- **Bằng chứng** — Số lượt Playwright và số lần gửi, nội dung theo nguồn và lý do dừng.


### T4.A · phạm vi đã kiểm trên gw-01

- Kiểm thành phần của TC-08, 09, 11, 15, 17, 19 và 25. [Kiểm SQLite](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/t4a-focused.log), [ma trận Playwright](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/matrix.json) và [đối chiếu T2.G](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/history.json).
- Hai editor giả, mỗi editor 13 loại tệp. Phiên QA riêng. Dữ liệu của lần thử #232 chỉ đọc từ hồ sơ đã lưu. Không tính là phê duyệt ghi mới hoặc kết quả trên GitHub hiện tại.
- T4.B còn phải kiểm các đường gọi, bộ định dạng, hành vi cũ, quyền thật và tải. Kết quả chạy thử T4.UI được ghi tại từng ca.

#### Kết quả editor ngày 15/12

[Nhật ký Playwright](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/matrix8.log) gồm 26 tổ hợp cho hai editor, một lượt 13 tệp, một lần sửa body, hai lượt T3.C và năm ca lỗi. Editor giả lập trong namespace không có mạng ngoài. Dữ liệu T3.C dùng hai ảnh thử đã có, không lấy từ Nexora thật. Ca mất URL sau 204, không bấm lại, đọc lại khác bytes và hết hạn có thêm kiểm thử ở [bộ chọn lọc](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/focused-final.log). Bảng này không thay thế kiểm thực trên đúng tài khoản và các đích.

### TC-31 · Theo vết quyết định GĐ1

**P0 · L3 · T4.UI · Đạt trên dữ liệu cách ly**

Kiểm hai lối vào, lọc sớm, lần gọi không có phản hồi, bản ghi cũ và [trợ lý đề xuất báo lỗi nhưng quyết định là góp ý](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/extended/desktop/08-conflict.png). Bảng ghép mã lượt, tin và đề xuất nằm trong [nhật ký đã lọc](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/extended/desktop/run.json). [Bộ ảnh và bằng chứng](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md).

- **Điều kiện và thao tác** — Mở từ cả hai điểm vào. Chọn lần lượt ca lọc sớm, gọi trợ lý, thiếu phản hồi, đề xuất khác quyết định cuối và bản ghi cũ.
- **Mong đợi** — Đúng chủ đề và mã lượt. Thấy lý do lọc, tóm tắt đề xuất đã lưu và quyết định của code riêng. Thiếu dữ liệu được ghi đúng nguyên nhân. Không tự suy đoán.
- **Bằng chứng** — Ảnh hai điểm vào và bảng ghép mã lượt với bản ghi gốc đã che.

### TC-32 · Đối chiếu từng mục tiêu GĐ2

**P0 · L3 · T4.UI · Đạt các ca cách ly, còn kiểm tích hợp vận hành**

Hai ticket thử cùng giờ, trang tiếp theo, tải lại, hai APPEND, mục tiêu công việc và [board đang đợi](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/task/mobile/02-board.png). [Thiếu URL](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/missing/mobile/02-receipt.png) và [ticket có biên nhận nhưng tệp lỗi](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/bytes/mobile/02-receipt.png) đã tách bạch. Dữ liệu board là mẫu cục bộ. HTTP 204 thiếu URL được mô phỏng bằng mất liên kết trong transport thử. Chưa xác nhận đồng bộ v2 với Projects thật hay trường hợp cùng một batch chứa hết các loại. [Bộ ảnh và bằng chứng](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md).

- **Điều kiện và thao tác** — Dùng cùng một batch gồm Bug, Task, Feedback, đề xuất Feature, hai APPEND và một tin CHAT. Chuyển tab, phân trang và tải lại.
- **Mong đợi** — Các bản sửa đổi không lẫn nhau. Tách phân tích và kiểm giao diện, nguồn thiếu, bước bị chặn và thay đổi thực. Hiển thị đúng tệp, lần gửi, QA, board. HTTP 204 thiếu URL khác với ticket đã xác minh nhưng ảnh không mở.
- **Bằng chứng** — Ảnh đối chiếu từng trạng thái và khóa nguồn, quyết định, phiên bản, job, lần gửi.

### TC-33 · Quyền và tính chỉ đọc của Admin

**P0 · L3 · T4.UI · Đạt phần phiên Admin, còn phạm vi quyền và ảnh thật**

Năm DB tạm giữ nguyên băm và thời gian sửa. Dùng bàn phím trên bốn kích thước, kiểm chưa đăng nhập, hết hạn bằng đồng hồ máy chủ thử với cookie cũ, phiên từ instance khác và đã đăng xuất. [Kết quả HTTP](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/pre-t5/session-check.log). Kiểm 404 trên đường tệp chưa hỗ trợ. Chặn truy vấn nền đến cấu hình bí mật trong QA. Hệ thống hiện chỉ có phiên Admin chung. Sai vai, phạm vi dữ liệu chi tiết, thu hồi và hết hạn ảnh thật vẫn mở. [Bộ ảnh và bằng chứng](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md).

- **Điều kiện và thao tác** — Dùng phiên hợp lệ, hết hạn, sai vai, khác phạm vi, tệp hết hạn hoặc đã thu hồi. Thử truy cập trực tiếp, thay mã tệp, mở lại bằng bàn phím và màn hình hẹp.
- **Mong đợi** — Từ chối ngoài quyền, không lộ dữ liệu nhạy cảm trong API, DOM, log hoặc bộ nhớ đệm. Xem lịch sử không làm thay đổi hàng đợi, phát lệnh, chọn tệp, gửi lại hay gọi model. Có nhãn chữ và trạng thái focus rõ.
- **Bằng chứng** — Đối chiếu quyền, ảnh, HTTP đã lọc, đếm thao tác trước và sau, dấu vân tay DB không đổi.

## 5. Hiệu năng, bảo mật và khả năng tiếp cận

| Nhóm | Phép đo và tiêu chí |
|---|---|
| K1 | Sau hai tuần, số bug UI/thao tác đủ điều kiện có kết quả xác định chia tổng bug UI/thao tác đủ điều kiện, tính cả ca bị chặn trong mẫu số, mỗi ca một lần. Mục tiêu ≥60%. Nếu không có ca thì báo thiếu số liệu |
| K2, K3 | 0 ghi nghiệp vụ trên Prod. Máy chủ giả không nhận request cấm. 100% Evidence runtime có môi trường, vai, SHA và tình trạng bản deploy. 0 bí mật trong ảnh, log và ticket. Quét chuỗi giả cả khi lỗi, redirect và hết hạn |
| K4 | Đối chiếu manifest và URL đọc lại. 0 ảnh sai lượt hoặc đính trùng trong cùng lần ghi. 0 ticket mất, sai đích hoặc lần ghi lặp trong diễn tập |
| K5 | ≤300 giây, tối đa hai lần thử lại. Đo riêng chờ cấp suất, thời gian chạy và chờ GitHub. Owner duyệt mốc chờ 15 phút và một suất mỗi khâu để kiểm thử. Kiểm trước, đúng và sau hạn |
| Khả năng tiếp cận | Dùng bàn phím mở/đóng khối ảnh, kiểm focus, thứ tự, alt mô tả hiện tượng và nội dung khi tắt ảnh. Không chỉ dùng màu để phân biệt. Kiểm bốn viewport, sau cuộn và ảnh mở ở kích thước gốc |

## 6. Điều kiện nghiệm thu

### Nghiệm thu theo phân loại · lịch sử thử Bug và yêu cầu kiểm chung

[Bản 20 và biên nhận](../../.agent-tasks/evidence/gd2-bug-e2e-gw-01-20261215/handoff/README.md) · gw-01 ngày 15/12. 20 tình huống đạt, 26 lần phát lại không phát sinh thao tác ghi thêm. Tin 42 tạo issue giả số 43. Phản hồi 57 dẫn tới một comment số 12345. Hai cặp PNG đã che khớp từng byte giữa kho và đích. Có đối chứng dương, âm và thiếu đối chứng. Thiếu quyền, sai tác giả, tệp hỏng, phiên bản đích thiếu hoặc đổi, tệp thiếu URL và mất phản hồi đều có bài kiểm. Playwright đã kiểm 14 bộ dữ liệu trên cả Nhật ký lượt và Theo dõi batch với 30 ảnh. Hai lối vào đều hiển thị kết quả và biên nhận chính, lý do chờ khi mất phản hồi, thiếu URL, sai phiên, ảnh hỏng hoặc thiếu đối chứng. SHA của từng DB không đổi sau khi xem.

Giới hạn gồm nguồn Git mẫu, Assistant giả, Webapp thử, editor mô phỏng và cùng người dùng Linux trong thư mục riêng. Kết quả này chỉ xác nhận mục 1 bên dưới. Mục 2–4 cần bằng chứng trên môi trường được cấp phép.

1. **Ngoại tuyến trên gw-01** — Dùng một DB thử, tin Telegram giả qua adapter đầu vào, Webapp thử và editor mô phỏng. Theo dõi quyết định → mã hồ sơ → tra cứu hoặc quan sát → bản kết quả theo loại → cập nhật đúng issue → đọc lại và tra Admin. Ghi rõ các thành phần giả lập.
2. **Thử có quyền** — Kiểm đủ ba loại và ngữ cảnh Feature theo Plan §10, có ca ngoài POS và ca chỉ cần nguồn. Dùng cùng gói và đích được cấp, xác minh issue qua phiên QA độc lập. Không dùng quyền cũ hoặc hình mô phỏng để ký đạt.
3. **Đối chiếu** — Mỗi chủ đề một issue GĐ1. Mỗi phiên bản có thay đổi và đủ quyền chỉ cập nhật một lần. Gọi lặp ghi thêm 0 lần. Nếu mất biên nhận giữ chờ. Truy được kết quả trong Admin và không ghi nghiệp vụ.
4. **Ký nhận** — Ghi mã tin, loại gốc, mục tiêu, SHA, mã lượt, bằng chứng theo phương pháp và trạng thái đọc lại. Chỉ ký phần có đủ bằng chứng Plan §10.

### Điều kiện phát hành riêng

- [ ] Trước GO kiểm TC-21–25 và TC-27–30 theo loại, diễn tập TC-26. Có ca chưa có mẫu, tình huống dừng, sai loại và phục hồi. Không từ chối mọi ca để đạt tiêu chí an toàn.
- [ ] Sau GO hoàn tất TC-26 trên bản đã nạp. Đối soát phiên bản, quyền và kết quả khôi phục. Không suy ra độ phủ bằng số mã danh mục.

- [ ] Tất cả P0 đạt đúng thời điểm kiểm quy định ở trên. P1 có kết quả hoặc ngoại lệ được ghi bằng văn bản. Không dùng ảnh fixture làm bằng chứng cho N hoặc G.
- [ ] Mọi kế hoạch lưu loại GĐ1, nguồn, chủ đề, phiên bản và tình trạng từng mục tiêu. Khi có runtime, thêm môi trường, nguồn ghim, lượt, quyền, quan sát và biên nhận đã lọc.
- [ ] T4.UI có kết quả TC-31–33, bằng chứng về quyền và thao tác chỉ đọc trước T5.
- [ ] T2.G đọc lại issue và comment đúng quyền. T3.C kiểm cổng ghi cả hai transport. T4 kiểm toàn tuyến và biên nhận cũ. T5 chứng minh tất cả job độc lập với Windows, dừng và phục hồi tại đúng checkpoint.
- [ ] Chốt [tám mục P3 GĐ1](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs/03-qa/code-repro-noissue_qa_261205_v1.0.0.md#L341-L359) và gói bằng chứng riêng GĐ2, reviewer độc lập và GO riêng cho Bug Webapp. Chỉ duyệt khi không còn sai đích, lộ dữ liệu, mất ticket hoặc ghi lặp chưa giải quyết.

Khi lỗi, ghi mã TC, môi trường, phiên bản, thao tác tối thiểu, kết quả mong đợi/thực tế, ảnh đã lọc và bước phục hồi. Dừng nhánh có nguy cơ ghi, giữ nguyên biên nhận và chuyển vận hành đối soát.


## 7. Phê duyệt và lịch sử

Owner đã duyệt kế hoạch QA v1.0.0. QA và Lead còn kiểm kết quả trên bản ứng viên. Tiêu chí và bằng chứng từng lượt được ghi riêng.

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../02-engineering/code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](../02-engineering/code-repro-runtime/plan.md)

| Phiên bản | Ngày | Giờ VN | Người soạn | Thay đổi | Duyệt |
|---|---|---|---|---|---|
| v1.0.16 | 2026-12-17 | 19:50 | AlexChu | T4. Cho phép tra mã rồi kiểm giao diện cùng phân hệ. Lưu kết quả từng bước và chỉ cập nhật một lần cho mỗi phiên bản. | Chờ nghiệm thu |
| v1.0.15 | 2026-12-17 | 10:02 | Codex · AlexChu | Kiểm Task, Feedback, Feature và Bug cùng qua một lệnh, gồm APPEND và trạng thái ngoài bàn giao. | Chưa GO |
| v1.0.14 | 2026-12-15 | 13:02 | Codex · AlexChu | Ghi kết quả 20 ca cách ly, 26 lần phát lại và giới hạn của bộ giả lập. | Chưa GO |
| v1.0.13 | 2026-12-15 | 12:25 | Codex · AlexChu | Nghiệm thu một Bug xuyên suốt, thử phát lại và đối soát. Ngoài Bug chỉ kiểm đường GĐ1. | Chưa GO |
| v1.0.12 | 2026-12-15 | 11:59 | Codex · AlexChu | Kiểm UID dịch vụ với bản 19. Phân biệt cấu hình hiện tại và phiên tạm, giữ NO-GO. | Chờ duyệt |
| v1.0.11 | 2026-12-15 | 11:33 | Codex · AlexChu | Bản 19. Kiểm supervisor Playwright và phục hồi đồng thời trên gw-01. Chưa GO. | Chờ duyệt |
| v1.0.10 | 2026-12-15 | 10:56 | Codex · AlexChu | Điều kiện trước T5. Kiểm luồng bổ sung, trạng thái tệp, giới hạn và bằng chứng trên gw-01. | Chờ duyệt |
| v1.0.9 | 2026-12-15 | 10:22 | Codex · AlexChu | Bản thử T4.B và T4.UI, bằng chứng và phần điều kiện trước T5. | Chờ duyệt |
| v1.0.8 | 2026-12-15 | 08:52 | Codex · AlexChu | Phạm vi thử T4.A và ba ca Admin T4.UI. | Chờ duyệt |
| v1.0.7 | 2026-12-15 | 02:09 | Codex · AlexChu | Ghi kết quả M3, giới hạn diễn tập và việc còn mở khi vận hành. | Chưa GO |
| v1.0.6 | 2026-12-15 | 01:29 | Codex · AlexChu | Ghi nhận T3.M2 ngoại tuyến, các phép kiểm TC-29 và TC-30 cùng giới hạn khi bàn giao UI. | Chưa GO |
| v1.0.5 | 2026-12-15 | 00:55 | Codex · AlexChu | Ghi kết quả TC-27 và TC-28 trong phạm vi lập kịch bản cùng giới hạn kiểm ảnh. | Chưa GO |
| v1.0.4 | 2026-12-15 | 00:12 | Codex · AlexChu | Thêm TC-27–30 cho các loại GĐ1, nhiều mục tiêu, cập nhật và phạm vi thực thi. | Chờ duyệt |
| v1.0.3 | 2026-12-14 | 23:57 | Codex · AlexChu | TC-21–26 kiểm khả năng xử lý tình huống mới và dừng có căn cứ. | Chờ duyệt |
| v1.0.2 | 2026-12-14 | 10:27 | Codex · AlexChu | Thêm TC-21–26 và kiểm từng module. Chia nghiệm thu trước GO và xác minh sau bật. | Chờ kiểm trên bản ứng viên |
| v1.0.1 | 2026-12-13 | 14:28 | Codex · AlexChu | Kết quả kiểm component, diễn tập chạy nền, hồi quy Listener và mô hình SQLite. | Ghi nhận sau duyệt, chưa nghiệm thu |
| v1.0.0 | 2026-12-13 | 03:00 | Codex · AlexChu | Lập 20 TC từ plan, 4 nhóm bổ sung, tách kết quả T2 và T3.P khỏi kiểm tích hợp và P3. | Chờ duyệt |
