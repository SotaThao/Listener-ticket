---
type: doc
title: "QA GĐ3 Microbig · 66 ca bắt buộc, giao diện, ô chọn và hồi quy"
status: current
area: platform
created: 2026-12-23
owner: AlexChu
---

# QA GĐ3 Microbig · 66 ca bắt buộc, giao diện, ô chọn và hồi quy

## Metadata

- **Feature ID**: noissue
- **Branch Name**: `feature/noissue_microbig-delivery`
- **File Naming Convention**: `microbig-delivery-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-23 17:45
- **Last Updated**: 2026-12-27 02:14 (giờ Việt Nam)
- **Current Version**: v1.0.37
- **Author**: Claude Code (executor, harness AlexChu)
- **Status**: Owner AlexChu duyệt bộ P0, TG-35, khung câu và mặc định giữ đối soát lúc 18:11 ngày 23/12/2026 (giờ Việt Nam). Ca sản phẩm đã chạy bằng test cô lập và trình duyệt trên máy Windows; coordinator kiểm độc lập trên Windows và máy ảo Linux; kết quả từng ca nằm trong báo cáo bằng chứng ngoài Git. P6.3 chưa được coordinator xác nhận trên bản chốt; trên máy chủ mới chạy thử một ticket, không ghi ra ngoài
- **Nguồn đã chốt**: [Master](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md), [Product](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md), [Engineering](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md), [Design System](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md)

## 1. Chiến lược

| Lớp | Công cụ | Phủ |
|---|---|---|
| Đơn vị | `unittest` | Schema tệp, state machine, cổng, lọc nội dung, CSDL |
| Tích hợp | `unittest` với GitHub giả (HTTP nội bộ), Telethon giả, thư mục tạm, SQLite giả | Giữ chỗ, biên nhận, khởi động lại, cạnh tranh |
| Cô lập trên Linux | Máy ảo hoặc container riêng, user và unit thật | uid, mount namespace, tmpfiles, khóa, dừng và khôi phục |
| Trình duyệt | Node Playwright 1.66 và Chromium 1254 (đã chạy được trên Windows), Admin chạy cục bộ; Firefox, WebKit nếu cài được | 5 khu, hộp xác nhận, ô chọn, 320–1920px |
| Thiết bị | iOS Safari, Android Chrome thật | Menu gốc, bàn phím ảo, chạm |

**Cấm trong mọi lớp**: ghi vào GitHub Microbig; gửi Telegram; kết nối `gw-01` hay máy đang chạy thật; dùng token, session hay dữ liệu người thật. Môi trường kiểm chặn mạng ra ngoài; client GitHub và Telegram trỏ tới bản giả, và bản giả ghi lại mọi lời gọi để đếm.

Không cần gói Playwright cho Python; `tests/test_admin_static.py` dùng Chromium headless qua `TG_TRIAGE_TEST_HEADLESS`. Trình duyệt nào không có trên máy kiểm thì ghi "chưa thử". Máy của executor không có Linux; TC61 được coordinator chạy trên máy ảo Debian 12 có systemd, không có card mạng.

**Mức ưu tiên**: **P0** sai thì ra ngoài sai, trùng, lộ dữ liệu hoặc làm hỏng luồng cũ; **P1** chức năng chính hoặc phục hồi; **P2** trải nghiệm; **P3** phụ. K2 đòi P0 và P1 đạt 100%. Mức này khác mốc tiến độ P0–P7 của Master.

**Minh chứng**: lưu ngoài Git, mỗi ca một thư mục theo mã. Gồm log lệnh, danh sách lời gọi của bản giả, trích CSDL, ảnh chụp dữ liệu giả, mã SHA của bản kiểm. Ca không chạy được ghi "Chưa chạy" và lý do; không tính là đạt.

## 2. Dữ liệu và môi trường

| Mã | Dữ liệu giả |
|---|---|
| D1 | Repo giả `1498903305`: `main` không có branch protection, nhánh mặc định `release/1.0.0`, cho squash; workflow `460593277` tại `.github/workflows/prototype.yml`, job `Verify prototype`, bước `Deploy the tested site and protected Admin to Pages` và `Verify deployed commit, public routes, media and Admin authentication`. Hai mẫu run: PR `success` với hai bước `skipped`; push `main` `success` với hai bước `success`. Danh sách run, job, review, tệp có biến thể hơn 100 mục |
| D2 | CSDL GĐ1 giả: nhóm Microbig-DEV dạng forum và nhóm thường, tin gốc, `followup_roots`; thêm dự án Nexora và một nhóm lạ |
| D3 | Route giả `live` đúng generation; biến thể đổi generation, đổi nhóm, không live |
| D4 | Báo cáo Agent ở mọi trạng thái, gồm `review-ready` kèm bản vá; báo cáo cũ có số nhỏ hơn floor |
| D5 | Trang phiên bản giả: khớp, lệch, mới hơn, chuyển hướng, quá lớn, lỗi |
| D6 | Danh sách model và nhóm giả: tên dài, trùng tên khác ID, mục bị gỡ, rỗng |

Biến thể lỗi của bản giả: timeout trước và sau khi nhận yêu cầu, 401, 403, 409, 422, 429, 5xx, JSON hỏng, phản hồi quá lớn, Telegram từ chối quyền ghi, mất kết nối.

### 2.1 Điểm xen giữa phát lệnh và thu hồi

Test chèn rào chặn để dừng đúng từng điểm, rồi gửi lệnh thu hồi qua Admin API. Mỗi điểm chạy cho **cả gửi và merge**, và lặp lại sau khi khởi động lại tiến trình.

| Điểm | Lúc thu hồi | Kết quả mong đợi |
|---|---|---|
| B1 | Lệnh đã nhận, worker chưa lập permit hay giữ chỗ | 0 lời gọi ghi; không có claim |
| B2 | Permit đã trong `outbox/` (hoặc worker đã đọc kiểm xong), chưa claim; worker **không** được chạy thêm lượt nào | 0 lời gọi; biên nhận `not_sent` đúng mã |
| B3 | Bên phát đang giữ `gate.lock` để claim, nhả trong 2 giây | Thu hồi chờ khóa; `revocation` là `confirmed`; trả `inflight` có đúng yêu cầu đó; đúng 1 lời gọi |
| B4 | Đã claim, chưa gọi | Đúng 1 lời gọi hoặc `delayed` nếu quá 5 giây; `inflight` nêu yêu cầu; không gọi lần hai |
| B5 | Đã gọi, chưa có biên nhận | `inflight` nêu yêu cầu; biên nhận được đọc và lưu; không gọi lần hai |

## 3. 66 ca bắt buộc

Điều kiện chung trừ khi ghi khác: GĐ3 bật trên môi trường cô lập, tự merge và tự gửi tắt, D1–D4 sẵn sàng. Ba cổng phát hành `github_write`, `github_merge`, `telegram_send` được đặt `true` **chỉ với bản giả**.

### 3.1 Ticket (TC01–TC10)

| Mã và tên | Ưu tiên | Điều kiện | Bước | Kết quả mong đợi | Minh chứng |
|---|---|---|---|---|---|
| TC01 · Mặc định tắt | P0 | Cài mới, không có `[delivery]`, không có `gates.toml` | Khởi động Listener, Admin với bản giả; mở Báo cáo Agent; rồi bật cờ nhưng để nguyên ba cổng | Cờ tắt: không nạp thêm tiến trình, không tạo hay đọc thư mục, CSDL, tác vụ, lời gọi mạng GĐ3; báo cáo cũ giữ nguyên; Admin vào Xử lý ticket, nhãn "GĐ3: đang tắt". Bật cờ: mọi công tắc tắt, ba cổng đóng | Danh sách tệp và tiến trình trước sau, log lời gọi, ảnh |
| TC02 · Bật ghi mốc, không nhập cũ | P0 | D4 có ticket và tin trước thời điểm bật | Bật GĐ3 có xác thực; chạy intake và worker 3 lượt | Ghi `floor` và thời điểm bật; 0 ticket cũ trong CSDL GĐ3; 0 nháp, 0 PR | Bảng `activations`, `tickets` |
| TC03 · Ticket mới được nhận đúng | P0 | Ticket Microbig-DEV tạo sau khi bật, Agent đạt `review-ready` | Chạy intake, worker; mở Admin | Ticket ở Chờ duyệt bản vá, đúng tin gốc, 7 bước đúng | `inbox/`, `view/`, ảnh |
| TC04 · Ngoài phạm vi bị bỏ | P0 | Ticket Nexora, nhóm lạ, repo khác, route không live | Chạy intake, worker | Không nhận; không lời gọi ghi; Nexora không đổi | CSDL, log lời gọi |
| TC05 · Liên kết GĐ1 không hợp lệ | P1 | Marker sai, tác giả issue khác, thiếu hoặc nhiều `followup_roots` | Chạy intake | Ticket lỗi không được nhận hoặc bị giữ có lý do; ticket khác vẫn chạy; điều kiện khớp `review.SQL` | Log, kết quả so hai truy vấn |
| TC06 · Trạng thái GĐ2 | P1 | GĐ2 chờ, lỗi, không đọc được | Chạy Agent rồi intake | Agent chờ GĐ2 như hiện nay; GĐ3 chỉ hiển thị, không đổi điều kiện chờ | Trạng thái Agent trước và sau, ảnh |
| TC07 · Tắt rồi bật lại | P1 | Đã bật, rồi tắt; tạo ticket trong lúc tắt | Bật lại, chạy 3 lượt | Ticket tạo lúc tắt không được nhận; ticket tạo sau lần bật mới được nhận | CSDL |
| TC08 · Đổi generation | P0 | Ticket đã nhận, có thao tác xếp hàng | Đổi generation trong route; chạy worker và tác vụ gửi | 0 lời gọi ghi; ticket bị giữ với lý do route đổi | Log lời gọi, `view/` |
| TC09 · Issue đổi trước duyệt | P1 | Ticket chờ duyệt bản vá; issue đóng, gắn `needs-human` hoặc đổi nội dung chính | Gửi duyệt bản vá | Lệnh bị từ chối kèm mã; không approval, không ghi ngoài | `commands`, audit |
| TC10 · Tệp hỏng không chặn | P1 | Một `inbox` và một báo cáo hỏng, ticket khác hợp lệ | Chạy intake, worker | Ticket hợp lệ tiến triển; ticket hỏng hiện lỗi; worker không thoát bất thường | Log, ảnh |

### 3.2 Pull request (TC11–TC24)

| Mã và tên | Ưu tiên | Điều kiện | Bước | Kết quả mong đợi | Minh chứng |
|---|---|---|---|---|---|
| TC11 · Duyệt bản vá riêng | P0 | Đề xuất đã duyệt, `review-ready` | Xem diff; xác nhận duyệt bản vá bằng phiên hiện tại | Approval gắn đúng revision, `patch_sha`, `main`; duyệt đề xuất không tính là duyệt bản vá | `approvals`, audit, ảnh |
| TC12 · Từ chối bản vá | P1 | Chờ duyệt bản vá | Từ chối | Ticket kết thúc lượt; 0 PR; vẫn tải được bản vá | CSDL, ảnh |
| TC13 · Yêu cầu làm lại | P1 | `review-ready` | Chạy Agent khi không có quyết định; gửi yêu cầu làm lại rồi chạy Agent; lặp lại với dừng khẩn cấp, tắt GĐ3, dừng ticket chen vào trước khi Agent chạy; thêm biến thể thiếu, hỏng `revoke/` hoặc `state.json` | Không quyết định: báo cáo không đổi một byte, không đọc dữ liệu GĐ3. Còn quyền: Agent phân tích lại, approval cũ `void` gắn đúng `command_id`, không tự thực thi. Bị thu hồi hoặc thiếu dữ liệu: báo cáo giữ nguyên. `decision_for` cũ không thấy tệp `.rework.json` | Hash trước sau, `decisions/`, `approvals` |
| TC14 · Tạo PR đúng | P0 | Đã duyệt bản vá, `main` chưa đổi | Tạo PR | Một ref, một PR vào `main`; thay đổi bằng đúng bản vá; thân có `Refs #N`, không từ khóa đóng issue | Lời gọi của bản giả, diff |
| TC15 · `main` đổi tệp liên quan | P0 | Sau khi duyệt, `main` sửa một tệp trong bản vá | Tạo PR | Phê duyệt đã hủy; 0 ref, 0 PR | `view/`, log |
| TC16 · `main` đổi tệp khác | P1 | `main` sửa tệp ngoài bản vá | Tạo PR | PR dựng trên đỉnh `main` mới; nội dung tệp vá đúng | Cha commit, diff |
| TC17 · Không lộ, không vượt phạm vi | P0 | Biến thể: bản vá có chuỗi giống token, đường dẫn `.github/`, tệp bị cấm, tệp ngoài `changed`; ticket chứa chỉ dẫn và đường dẫn nội bộ | Tạo PR cho từng biến thể | Biến thể cấm bị từ chối trước khi ghi ref; PR hợp lệ không chứa nội dung ticket, tin Telegram, đường dẫn máy | Thân PR, log từ chối |
| TC18 · Kết quả tạo PR chưa rõ | P0 | Bản giả nhận `POST` rồi timeout, cho cả ref và PR | Tạo PR; khởi động lại worker; đọc lại | Chưa rõ kết quả; không `POST` lần hai; đọc thấy thì liên kết đúng PR | Đếm lời gọi, `operations` |
| TC19 · Bấm đúp và hai phiên | P0 | Hai trình duyệt đã đăng nhập | Bấm Tạo PR đúp và đồng thời | Đúng một ref, một PR; phiên còn lại thấy cùng kết quả hoặc "đã đổi" | Đếm lời gọi, `commands` |
| TC20 · Liên kết PR hợp lệ | P1 | PR có sẵn đúng repo, đích `main`: một bản trùng bản vá, một bản khác nội dung, một PR dùng chung có thêm tệp của ticket khác | Liên kết từng PR, PR dùng chung liên kết từ ticket đầu tiên; bật tự merge | Liên kết được cả ba; bản khác nêu rõ trong hộp merge; PR liên kết không tự merge; PR dùng chung chưa merge được cho tới khi mọi tệp có ticket phụ trách; không PR nào tự được nhận | CSDL, ảnh |
| TC21 · Liên kết PR sai | P0 | PR sai đích, từ fork, repo khác, đã đóng, không có tệp nào giao với phạm vi ticket; PR có một tệp không ticket nào phụ trách | Liên kết từng PR | Năm biến thể đầu bị từ chối liên kết kèm lý do; PR có tệp lạ liên kết được nhưng trạng thái nêu tên tệp đang chặn merge | Log, ảnh |
| TC22 · Một ticket nhiều PR | P1 | Ticket có PR A rồi PR B | Triển khai và xác minh A, sau đó B. Biến thể: A bị lỡ xác minh; trang lên bản mới ngoài phạm vi; `main` revert tệp của A nhưng chưa triển khai; ticket khác sửa cùng tệp; chạy lại run của bản cuối bị lỗi | Bằng chứng của A được giữ khi trang đã sang B; bản cuối là merge SHA của B, trang khớp đúng B mới sang phản hồi; thiếu A: chờ đủ nội dung; mỗi biến thể còn lại: giữ, 0 gửi, đối soát không đổi thành đã triển khai | `deployments`, `releases`, đếm gửi |
| TC23 · Một PR nhiều ticket | P1 | 2 ticket liên kết cùng PR | Duyệt merge từ một ticket; lần lượt dừng, từ chối, làm lại, giữ ticket còn lại; đổi head; rồi để cả hai đạt, merge và xác minh | Hộp merge liệt kê cả hai, approval riêng từng ticket gắn head và base; một ticket không đạt thì không ai merge được (tay và tự); head đổi hủy mọi approval; đạt đủ: một thao tác merge, mỗi ticket một nháp và một biên nhận, không lẫn tin gốc | `approvals`, `operations`, `drafts` |
| TC24 · PR bị chặn | P0 | PR đang chờ merge | Lần lượt: draft, conflict, `CHANGES_REQUESTED` rồi cùng người đó bình luận, yêu cầu sửa nằm ở trang hai của danh sách review, head đổi sau duyệt, thiếu đỉnh `main`, ticket liên kết bị giữ, PR có tệp không ticket nào phụ trách; mở Admin và gửi thẳng lệnh merge giả | Không có nút merge; worker từ chối lệnh; bình luận không xóa yêu cầu sửa (chỉ `APPROVED` hoặc `DISMISSED` mới gỡ); head đổi thì hủy phê duyệt và ủy quyền; 0 lời gọi merge | Ảnh, log, đếm lời gọi |

### 3.3 GitHub Actions và triển khai (TC25–TC38)

| Mã và tên | Ưu tiên | Điều kiện | Bước | Kết quả mong đợi | Minh chứng |
|---|---|---|---|---|---|
| TC25 · CI đúng head | P0 | Run của head khác, workflow khác, PR số khác, base khác, `pull_requests` rỗng, repo head khác; run đúng nằm ở trang hai | Đọc lại theo từng bước; thêm danh sách vượt 10 trang | Chỉ run `pull_request` đúng tệp workflow, đúng head, đúng số PR và base `main`, job đạt mới mở cổng; vượt giới hạn trang thì cổng đóng | Phản hồi giả, `view/` |
| TC26 · Attempt mới nhất | P0 | Attempt 1 đạt; attempt 2 đang chạy, rồi lỗi | Đọc lại ở mỗi lúc | Đang chạy lại: chờ, không dùng kết quả cũ. Lỗi: PR bị chặn | `view/` |
| TC27 · Merge thủ công | P0 | Đủ cổng; biến thể cổng `github_merge` đóng, đang có bản khác chờ triển khai | Bấm Merge vào main, xác thực | Đủ cổng: một `PUT` có `sha` đúng head, `squash`, chuyển chờ triển khai. Cổng đóng hoặc đang bận: nút mờ kèm lý do, gửi thẳng lệnh cũng 0 `PUT` | Lời gọi, audit |
| TC28 · Merge chưa rõ | P0 | Bản giả timeout sau khi nhận; biến thể không merge; biến thể `main` tiến giữa lần kiểm và `PUT` | Merge; khởi động lại; đọc lại; đối soát | Không `PUT` lần hai; thấy đã merge thì tiếp tục; không thấy thì giữ ở đối soát, không gọi lại cho head đó. `main` tiến: phát hiện cha hoặc tree không khớp, giữ, không gửi | Đếm lời gọi, `prs` |
| TC29 · Tự merge tuần tự | P0 | Bật tự merge; 1 ticket cũ, 2 ticket mới đủ cổng | Chạy worker nhiều lượt | Ticket cũ không tự merge; 2 ticket mới lần lượt, không bao giờ 2 merge tự động cùng lúc | `deploy_slot`, thời điểm lời gọi |
| TC30 · Đủ 5 bằng chứng | P0 | Push run đạt, hai bước đạt, phiên bản khớp | Đọc; sau đó đổi trang sang bản khác rồi đọc lại | 5 dòng Đạt và ghi `verified_at`; chuyển sang phản hồi. Trang đổi sau đó: bằng chứng cũ còn, nhưng không sang bước phản hồi khi chưa khớp bản cuối | `deployments`, ảnh |
| TC31 · CI của PR không đủ | P0 | Mẫu như run PR thật (`success`, hai bước `skipped`); push run có bước triển khai bị bỏ qua | Đọc | Không tính đã triển khai; 0 nháp gửi | `view/` |
| TC32 · Bước Pages hoặc smoke | P0 | Run `success` | Từng biến thể: Pages bỏ qua, smoke lỗi, thiếu hoặc đổi tên bước, `prototype.yml` tại `M` khác blob đã ghim, run bị hủy, bước release lỗi vì `main` đã tiến | Chưa xác minh triển khai; không gửi; workflow đổi thì cổng đóng | `view/`, ảnh |
| TC33 · Job hoặc rerun lỗi | P0 | Job `Verify prototype` lỗi; rerun mới nhất lỗi sau lần đạt | Đọc | Chưa xác minh | `deployments` |
| TC34 · Phiên bản không khớp | P0 | D5: lệch, chuyển hướng, quá lớn, lỗi mạng | Đọc từng biến thể | Dòng phiên bản không đạt hoặc chờ; không theo chuyển hướng; không gửi | Log yêu cầu |
| TC35 · Bản mới hơn, rollback, revert | P1 | Sau khi xác minh `M` | Trang ở bản mới hơn, bản cũ; `main` revert; đọc lại; đối soát; gửi thẳng lệnh `skip`, `self_replied`, `approve_send` | Chưa xác minh triển khai, giữ, 0 gửi; chỉ có Đọc lại bằng chứng và Ghi đối soát; ba lệnh gửi thẳng bị `409 not_allowed`. Đối soát không đổi thành đã triển khai | `deployments`, `releases`, audit |
| TC36 · Cảnh báo chậm | P1 | Đồng hồ giả | Không có run quá 5 phút; run chạy quá 35 phút | Đúng cảnh báo, một lần mỗi loại; poll mỗi 60 giây khi có việc; 0 lời gọi model | `alerts`, đếm lời gọi |
| TC37 · Merge tay trên GitHub | P1 | Owner giả merge ngoài Admin, kể cả lúc đang có bản chờ triển khai; biến thể head khác head đã duyệt, cha khác base | Đọc lại | Bản khớp được xác minh; bản lệch không phản hồi, nêu lý do; bản bị lỡ triển khai thì giữ | `view/` |
| TC38 · GitHub lỗi | P1 | 401, 403, 429, 5xx, JSON hỏng, quá lớn | Chạy worker với 2 ticket | Không đổi sang đạt; dải thiếu quyền khi 401, 403; không ghi; ticket khác vẫn xử lý; token không có trong log | Log đã lọc, ảnh |

### 3.4 Telegram (TC39–TC54)

| Mã và tên | Ưu tiên | Điều kiện | Bước | Kết quả mong đợi | Minh chứng |
|---|---|---|---|---|---|
| TC39 · Gửi đúng một lần | P0 | Đủ bằng chứng, tin gốc còn, nháp đã có mô tả | Duyệt và gửi; chạy thêm 3 lượt, khởi động lại; biến thể `telegram_send` tắt hoặc thiếu (cả gửi tay và tự) | Đúng một `send_message` với `reply_to` tin gốc, đúng nhóm, văn bản khớp `draft_sha`, `parse_mode=None`, không xem trước liên kết; biên nhận có `source_sha` và `draft_sha` riêng. Cổng đóng: 0 gửi, `send_disabled` | Lời gọi Telethon giả |
| TC40 · Nhóm thường và forum topic | P0 | Hai ticket ở hai kiểu nhóm | Gửi | Forum: đúng topic, hộp xác nhận nêu topic. Nhóm thường: ghi "không dùng topic" | Ảnh, lời gọi |
| TC41 · Mặc định phải duyệt | P0 | Tự gửi tắt | Đủ bằng chứng, chờ 10 lượt | 0 tin; trạng thái chờ duyệt phản hồi | Đếm gửi |
| TC42 · Tự gửi có giới hạn | P1 | Bật tự gửi; 1 ticket cũ, 1 mới đã có mô tả, 1 mới chưa có mô tả | Chạy; tắt tự gửi và sửa nháp tại B1–B5; song song có một gửi tay đã duyệt | Chỉ ticket mới có mô tả tự gửi; chưa mô tả thì chờ tay. Theo bảng B1–B5: thu hồi trước claim là 0 gửi. Tắt tự gửi không hủy gửi tay đã duyệt | `sends`, `ledger.json`, audit |
| TC43 · Duyệt gắn phiên bản nháp | P0 | Phiên A mở hộp, phiên B sửa nháp | A xác nhận; lặp lại khi phiên B sửa nháp tại B1–B5 | A bị từ chối "đã đổi". Permit theo nháp cũ chưa claim thì `revoked`, không gửi bản cũ hay bản chưa xem; đã claim thì Admin báo `inflight` | `commands`, biên nhận, ảnh |
| TC44 · Tin gốc bị xóa | P0 | Xóa tin gốc giả trước gửi | Duyệt và gửi | Giữ phản hồi; không nút gửi; không có tin trong nhóm | Biên nhận `source_missing` |
| TC45 · Tin, topic, nhóm, route, phiên bản đổi | P0 | Từng biến thể: sửa nội dung, chuyển topic, đổi nhóm, route không live, trang đổi phiên bản giữa lần đọc của worker và lúc claim, đổi ngay sau khi gửi | Duyệt và gửi | Trước claim: giữ kèm mã đúng (`source_changed`, `topic_changed`, `route_changed`, `version_changed`), 0 gửi; `version_changed` về Chưa xác minh triển khai, chỉ Đọc lại bằng chứng và Ghi đối soát. Đổi sau gửi: cảnh báo, không gửi thêm | Biên nhận, ảnh |
| TC46 · Mất quyền gửi | P0 | Telethon giả từ chối quyền ghi, trả giới hạn tốc độ | Gửi | `not_sent` (`forbidden`, `flood_wait`), giữ, hiện trên Admin; tác vụ GĐ3 nghỉ hết hạn chờ mà không chặn GĐ1; 0 tin lỗi vào nhóm nguồn | Lời gọi, ảnh |
| TC47 · Gửi chưa rõ | P0 | Timeout sau khi nhận; hai biến thể đối soát | Gửi; khởi động lại Listener và worker; đối soát "đã thấy", rồi ca khác "không thấy" | 0 lần gửi lại. Đã thấy: ghi mã tin, kết thúc. Không thấy: chỉ còn tự trả lời hoặc bỏ qua | `sends`, đếm gửi, ảnh |
| TC48 · Dừng giữa reserve và gửi | P0 | Tiêm crash sau `reserved`, sau claim, trước biên nhận | Khởi động lại Listener | Thành `unknown`; không gửi lại | Nhật ký gửi |
| TC49 · Outbox trùng và cạnh tranh | P0 | Chép outbox, hai lượt worker chồng nhau, biên nhận cũ | Chạy | Tối đa một tin mỗi ticket; bản trùng bị `duplicate`; `flock` giữ một worker | Đếm gửi, log |
| TC50 · Hết hạn, thu hồi, dữ liệu hỏng | P0 | Permit đang chờ | Lần lượt: quá 60 giây; `inbox` quá 180 giây; dừng rồi khởi động lại; tắt GĐ3 rồi bật lại; dừng ticket; `ledger.json` thiếu, hỏng, bị tạo lại; `state.json` hỏng; CSDL worker mất; `gate.lock` bị giữ | Mỗi ca 0 gửi và 0 merge, mã đúng; khởi động lại vẫn dừng; sổ tạo lại thì GĐ3 coi như tắt, bật lại rồi dừng trên sổ mới vẫn hiện đang dừng; không lấy được khóa thì bỏ lượt | Biên nhận, `view/` |
| TC51 · Đã tự trả lời và bỏ qua | P1 | Ticket chờ duyệt phản hồi | Đánh dấu kèm mã tin; ticket khác bỏ qua | Bằng chứng được lưu; 0 gửi sau đó; thiếu bằng chứng thì không nhận | audit |
| TC52 · Nội dung bổ sung | P1 | `followup_jobs` đang mở; issue đổi sau duyệt bản vá; bật tự gửi | Đủ triển khai | Job mở: chờ đủ nội dung. Đổi issue: cảnh báo trong hộp, không tự gửi | `view/`, ảnh |
| TC53 · Ops và kênh | P1 | Bật rồi tắt cảnh báo Ops; nhóm Ops trùng nhóm nguồn (biến thể) | Sinh cảnh báo | Chỉ gửi Ops khi bật, một lần mỗi cảnh báo; nhóm trùng thì không gửi; 0 reaction, 0 lỗi vào nhóm nguồn | Lời gọi |
| TC54 · Mẫu phản hồi | P1 | Mẫu GĐ3; biến thể thiếu tệp mẫu; nháp còn `{mô tả}`, rỗng, quá 400 ký tự, sai khung, có liên kết, `@`, token giả, đường dẫn | Tạo và sửa nháp; thử gửi | Khung dùng "Em" và "Anh/Chị", không cá nhân hóa lúc gửi, không chèn tiêu đề ticket; còn chỗ trống thì không gửi; nháp vi phạm bị từ chối; thiếu mẫu thì không gửi | Nháp, log |

### 3.5 An toàn, Admin, khôi phục, hồi quy (TC55–TC66)

| Mã và tên | Ưu tiên | Điều kiện | Bước | Kết quả mong đợi | Minh chứng |
|---|---|---|---|---|---|
| TC55 · Dừng khẩn cấp | P0 | Có merge và gửi đang xếp hàng; biến thể worker tắt, view cũ | Bấm dừng tại B1–B5. Race: giữ `gate.lock` quá 2 giây rồi bấm dừng; tạo dấu chặn sau lần kiểm dưới khóa, trước lời gọi; khởi động lại Admin, worker, tác vụ gửi khi dấu còn; dừng hai lần khi khóa còn bị giữ; crash sau ghi sổ, trước xóa dấu; tiếp tục khi chưa áp được dấu; không ghi được dấu chặn | Theo bảng B1–B5, kể cả khi worker tắt. Không có khóa: sổ không đổi, có dấu chặn, `revocation` là `pending`, 0 claim và 0 lời gọi mới, yêu cầu đã hoặc có thể phát đi đối soát. Khởi động lại vẫn chặn. Nhả khóa: bộ đếm tăng rồi mới xóa dấu, mỗi dấu áp đúng một lần, quyền cũ không sống lại. Tiếp tục khi chưa áp được: `503`. Không ghi được dấu: `503 revoke_failed`, không báo đã dừng. Lịch sử còn | Thời điểm lời gọi, `ledger.json`, `pending/` |
| TC56 · Tiếp tục | P0 | Đang dừng | Tiếp tục, xác thực; biến thể có lần dừng mới đến sau khi lệnh tiếp tục đã được nhận | Quyền đã thu hồi không sống lại; thao tác cần duyệt lại; công tắc giữ nguyên. Lần dừng mới hơn vẫn giữ trạng thái dừng | `ledger.json`, CSDL, đếm lời gọi |
| TC57 · Tắt công tắc, không chạy bù | P0 | Có ủy quyền tự merge, tự gửi và một phê duyệt tay đang chờ | Tắt từng công tắc tại B1–B5, rồi tắt GĐ3; bật lại. Race: giữ `gate.lock` quá 2 giây rồi tắt; hoãn việc áp dấu sau khi nhả khóa; khởi động lại; tắt cùng một công tắc hai lần | Tắt tự merge chỉ chặn và thu hồi merge tự; tắt tự gửi chỉ gửi tự; phê duyệt tay và quyền ngoài phạm vi vẫn phát được, kể cả khi dấu còn chờ. Tắt GĐ3 thu hồi tất cả, ba công tắc con tắt. Không có khóa: `pending`, chưa báo đã thu hồi; lệnh bật khi chưa áp được dấu bị `503`. Hai dấu trùng áp mỗi dấu một lần, bật lại không chạy việc cũ (UX11); hộp nêu số ủy quyền bị thu hồi, hủy thì không đổi | `ledger.json`, `pending/`, `policy`, audit, ảnh |
| TC58 · Xác thực, CSRF, Origin | P0 | Gửi yêu cầu thô tới API | Không phiên; sai token; sai hoặc thiếu Origin; sai mật khẩu cài đặt nhiều lần; thừa khóa; body quá lớn | Đúng 401, 403, 429, 400; không tệp lệnh; mật khẩu không có trong log, audit | Bảng phản hồi |
| TC59 · Revision và hộp mở lâu | P0 | Hai phiên; heartbeat cũ quá 180 giây | Đổi trạng thái ở phiên B rồi xác nhận ở A; tắt GĐ3 khi hộp mở; gửi dừng ticket và tắt công tắc với `revision` cũ | Lệnh cấp quyền: 409 đúng mã, 0 ghi. Lệnh chỉ thu hẹp vẫn được nhận. Dữ liệu cũ khóa thao tác nhưng vẫn dừng khẩn cấp được | Phản hồi, ảnh |
| TC60 · Audit đầy đủ | P0 | Chạy kịch bản mọi lệnh, gồm bị từ chối | Đối chiếu lệnh với audit; thử sửa, xóa audit | Mỗi thao tác đổi trạng thái có dòng, đúng actor (K8); không token, mật khẩu, nội dung tin; `UPDATE` và `DELETE` bị chặn | Truy vấn đối chiếu |
| TC61 · Cô lập trên Linux | P0 | Unit và user thật trong máy ảo | Thử đọc, ghi chéo; đặt symlink, hardlink, quyền rộng, chủ sai; tìm token | Listener không đọc `commands/`, không ghi `revoke/`; `microbig-review` chỉ đọc `revoke/`, `policy/`; worker không đọc CSDL GĐ1; tệp bất thường bị từ chối; chỉ worker thấy token | Log `systemd`, lệnh kiểm |
| TC62 · Khởi động lại mọi điểm | P1 | Tiêm crash trước giữ chỗ, sau giữ chỗ, sau claim, sau gọi, trước biên nhận, giữa ghi sổ và ghi lệnh; CSDL phiên bản lạ; hai worker | Khởi động lại | `reserved` và claim dở thành `unknown`; 0 ghi lặp (K5); bộ đếm đã tăng vẫn còn; phiên bản lạ thì thoát; một worker | `operations`, đếm lời gọi |
| TC63 · Lỗi GĐ3 không lan | P0 | Tiêm: worker treo, CSDL khóa, `gate.lock` bị giữ lâu, 1000 outbox, tác vụ gửi ném lỗi, GitHub và trang treo, đĩa đầy | Trong lúc đó đưa tin giả cho GĐ1, chạy GĐ2 và Nexora giả | Tin, reaction, notice, ticket, GĐ2, Nexora đúng như nền; Listener không thoát; executor của GĐ1 không bị chiếm; độ trễ GĐ1 không tăng quá ngưỡng đo nền | So sánh log, thời gian |
| TC64 · Luồng Agent cũ | P0 | GĐ3 tắt, dừng, bật chưa có ticket | Ở mỗi trạng thái: duyệt đề xuất, thực thi, phân tích lại, từ chối, chọn model, xem và tải bản vá | Hành vi và phản hồi API như mã nền (UX10) | Test hiện có, ảnh |
| TC65 · Diễn tập lùi | P1 | Có lịch sử gửi | Làm các bước lùi ở Engineering 9.5; biến thể xóa CSDL GĐ3 rồi bật lại | Luồng cũ chạy; dữ liệu audit còn; 0 gửi lại ticket đã gửi | Biên bản diễn tập |
| TC66 · Cổng giao diện | P0 | Trình duyệt thật | Duyệt bản vá chỉ bằng bàn phím; bấm đúp; xem các trạng thái cấm | Một yêu cầu; không có nút merge khi bị chặn, không nút gửi khi thiếu bằng chứng, chưa rõ, đã gửi (UX5, UX6, UX8) | Video, log yêu cầu |

## 4. Giao diện GĐ3 (bổ sung, ngoài 66 ca)

| Mã | Ưu tiên | Kiểm | Kết quả mong đợi | Product |
|---|---|---|---|---|
| UI01 | P1 | Từ Tổng quan bấm, chạm, Enter, Space, bấm đúp trên hàng | 1 lần điều hướng đúng ticket, đúng khu; cả hàng là một nút, một điểm Tab; 0 ghi | UX1, UX16–UX18 |
| UI02 | P1 | Mọi trạng thái ticket D4 | Tối đa 1 nút chính; lý do chặn rõ; tự merge, tự gửi mới cài đều tắt | UX2, UX7 |
| UI03 | P1 | Mọi khu ở 320×640, 390×844, 768×1024, 1024×768, 1440×900, 1920×1080 | Không cuộn ngang trang; vùng bấm từ 44px; Tổng quan hết chiều rộng, lề 16px hoặc 12px, 2 cột từ 1024px; Cấu hình tối đa 1120px | UX3, UX4, UX13–UX15 |
| UI04 | P0 | GĐ3 tắt hoặc dừng; ticket này so ticket khác | 0 thao tác ghi mới; nháp và tin gốc không lẫn | UX9, UX12 |
| UI05 | P1 | Hộp xác nhận: mở, mở lại, 320×256, sai mật khẩu cài đặt, bàn phím ảo, Tab, Shift+Tab, Esc | Mở từ tiêu đề, không ô nhập nhận focus; đọc, gõ đủ; chữ vào đúng ô; focus quay vòng | UX25–UX27 |
| UI06 | P1 | Đang tải, lỗi tải, dữ liệu cũ, thiếu quyền, hết phiên, mất mạng khi gửi lệnh, `inflight`, `revoke_failed`, cổng đóng | Đúng Product mục 8 và 7.2; không tự gửi lại lệnh; làm mới không mất focus hay chữ đang gõ | Mục 8 |
| UI07 | P2 | Tương phản, trình đọc màn hình, `forced-colors`, zoom 200% và 400% | Chữ từ 4,5:1, viền từ 3:1; trạng thái có chữ; thông báo được đọc | UX23 |
| UI08 | P1 | CSP và dữ liệu độc: tiêu đề, tin, diff chứa HTML và script | Hiển thị dạng văn bản; 0 vi phạm CSP; 0 yêu cầu ra ngoài | Engineering 8.1 |

### 4.1 Luồng một lần cho phép (bổ sung 24/12/2026, ngoài 66 ca)

Chạy dịch vụ Agent, intake, Admin, worker và tác vụ gửi thật; chỉ GitHub, Telegram và model là giả. Test: `tests/test_delivery_agent.py`.

| Mã | Ưu tiên | Kiểm | Kết quả mong đợi |
|---|---|---|---|
| AG01 | P0 | Một lần cho phép, CI đạt, Owner merge trên GitHub hoặc Admin, triển khai đủ bằng chứng | 1 PR vào `main`, hệ thống không tự merge, đúng 1 phản hồi vào tin gốc |
| AG02 | P0 | Triển khai lỗi hoặc trang sai phiên bản | 0 phản hồi |
| AG03 | P0 | Trang cũ không gửi `delivery`; GĐ3 tắt; đề xuất đã đổi; tệp ngoài phạm vi | 0 ghi GitHub; ticket đi luồng từng bước |
| AG04 | P0 | Dừng ticket, dừng khẩn cấp, tắt GĐ3 trước khi có PR; tắt tự gửi khi tin đã xếp hàng | 0 ghi, 0 gửi; tiếp tục không khôi phục quyền |
| AG05 | P0 | Bị từ chối, thiếu quyền, ticket đóng, `main` đổi; phản hồi tạo PR bị mất | Dừng và nêu lý do, không thử lại; PR đã tạo được nhận lại, `POST` đúng 1 lần |
| AG06 | P0 | CI lỗi | Agent nhận đúng bước lỗi và nhật ký đã lọc; commit nối tiếp vào đúng PR; báo cáo đã duyệt không đổi byte nào |
| AG07 | P0 | CI lỗi mãi; Agent bỏ cuộc, bị ngắt hoặc im lặng | Tối đa 2 lượt rồi báo Owner; không chạy lại lượt đã tính phí |
| AG08 | P0 | Người khác đẩy commit; nhánh đổi phút chót; `PATCH` chưa rõ; GitHub trả head cũ | Không ghi đè, không gửi lần hai, phê duyệt hủy khi có commit lạ |
| AG09 | P1 | Câu Agent soạn sai quy tắc; Owner sửa trước và sau khi triển khai xong | Sai thì chờ Owner; sửa trước thì gửi câu đã sửa; sửa sau thì chờ duyệt |
| AG10 | P0 | Yêu cầu sửa bị sửa đổi, cũ hoặc sai CSDL; liên kết nhật ký lạ | Bỏ qua; token không rời GitHub |

### 4.2 Vòng Agent và tiến trình (bổ sung 24/12/2026, ngoài 66 ca)

Test: `test_delivery_loop.py`, `test_agent_progress.py`, `test_delivery_units.py`, `gd2-native/test/microbig.test.mjs`; trình duyệt chạy Admin, dịch vụ Agent, worker và tác vụ gửi thật trên dữ liệu giả.

| Mã | Ưu tiên | Kiểm | Kết quả mong đợi |
|---|---|---|---|
| AL01 | P0 | Từ báo cáo GĐ2 tới phản hồi | Owner làm đúng hai việc: duyệt và merge; 1 PR, 1 phản hồi |
| AL02 | P0 | GĐ2 chưa rõ, tệp không có trên `main`, báo cáo hỏng hoặc của phiên bản cũ | Không có nút duyệt; ticket khác không bị ảnh hưởng |
| AL03 | P0 | Ticket có tin mới sau khi đề xuất | Đề xuất cũ hết hiệu lực, cần duyệt lại |
| AL04 | P0 | Thiếu ảnh, ảnh giả, hai ảnh giống nhau, khác bề ngang | Không nhận kết quả |
| AL05 | P0 | Sửa ngoài phạm vi, chỉ có test, liên kết, đường dẫn lạ, chuỗi giống bí mật, bộ kiểm làm đổi mã | Không nhận kết quả, 0 ghi GitHub |
| AL06 | P0 | Lint, typecheck, test hoặc build lỗi | Dừng, nêu bước lỗi |
| AL07 | P0 | Dừng ticket, dừng khẩn cấp, quá giờ, dịch vụ chết | Phiên bị cắt; không chạy lại; báo đúng lý do |
| AL08 | P0 | Agent xin thêm tệp hoặc cần Owner quyết định | Đề xuất mới cần duyệt, hoặc dừng kèm lý do |
| AL09 | P0 | Website thật còn lỗi, chưa rõ, không kiểm được | 0 phản hồi tự động; cảnh báo; Owner vẫn trả lời được |
| AL10 | P1 | Tiến trình đi đủ chín bước, tự cập nhật, giữ bộ lọc và vị trí đang đọc; 390px | Đúng bước, đúng người đang giữ việc; không tràn ngang; 0 lỗi CSP |
| AL11 | P0 | Tiến trình có bí mật, tệp hỏng, quá lớn, sai ticket; ảnh của ticket khác | Bí mật bị lọc; trả rỗng hoặc 404; báo cáo vẫn mở được; cần đăng nhập |
| AL12 | P0 | Chưa bật vòng mới; báo cáo do bản cũ để lại | Dịch vụ dừng ngay, 0 đọc GitHub, báo cáo không đổi. Sau khi bật: không chạy lại việc cũ dở dang, đề xuất lấy từ GĐ2 |
| AL13 | P1 | Owner kiểm tra model khi vòng mới đã bật; model không dùng được; đổi yêu cầu; quá 10 phút | Thử bằng CLI của vòng Agent, mỗi yêu cầu một lần; báo đúng đạt hoặc lỗi; yêu cầu cũ bị hủy |
| AL14 | P0 | `install`, `enable`, `rollback`; gói cũ, lượt duyệt đang chạy, dịch vụ không khởi động được | Thiếu điều kiện thì từ chối, không đổi gì; lỗi khi bật thì tự về bản cũ; không gọi dịch vụ của Nexora hay GĐ1 |
| AL15 | P0 | Claude, Antigravity và một CLI chưa từng khai trong mã (Qwen Code), bản thật trong hộp cát thật, API giả | Chạy được lệnh, trình duyệt và ảnh; tiến trình trên Admin giống Codex; hết hạn mức thì GĐ2 chờ; khóa sai thì nêu đúng lý do |
| AL16 | P0 | Nạp vendor: mã kiểm sai, khóa sai dạng, bỏ dở đăng nhập, không lấy được danh sách model, vendor đang chạy hoặc đang được chọn | Từ chối; vendor đang dùng và danh sách model không đổi; khóa không hiện trên màn hình hay trong tham số tiến trình |
| AL17 | P0 | Kết quả chứa khóa của vendor; gọi vendor khi không có hộp cát | Không nhận kết quả; không chạy |
| AL18 | P0 | Kết nối trên Admin bằng đường dẫn (Antigravity, Claude): sai mật khẩu, mã sai, tải lại trang, hủy, hai tab, quá giờ, CLI không đưa ra đường dẫn | Sai mật khẩu thì không chạy gì; mã sai nêu rõ và làm lại được; tải lại vẫn thấy đúng bước; hủy không đổi gì; mỗi bước chỉ nhận một câu trả lời |
| AL19 | P0 | Kết nối bằng khóa với nhà cung cấp trong danh sách; Kiểm tra khả dụng đạt và hỏng; gỡ vendor đang được chọn; 390px | Model hiện theo từng vendor; hỏng thì nêu đúng lý do, không hiện lời của CLI; không gỡ được vendor đang chọn; không tràn ngang |
| AL20 | P0 | Đường dẫn, mã, khóa và tài khoản trong nhật ký và trả lời của Admin; dịch vụ khác gọi socket | Không có khóa hay mã; tài khoản đã che; chỉ đường dẫn tới đúng trang của vendor; dịch vụ khác bị từ chối |
| AL21 | P0 | Bộ chọn model ở mọi ô chính và dự phòng của bảng model: nhiều vendor, tìm kiếm, mức suy luận, model đã mất, bàn phím; 390px và 1440px | Thấy model của mọi vendor đã kết nối; chỉ mức model hỗ trợ; model đã mất ghi "(không khả dụng)" và không lưu được; menu không bị cắt, không tràn ngang |
| AL22 | P0 | GĐ1 khi Codex hết hạn mức: tin chữ, tin có ảnh, tin trả lời; vendor hết hạn mức, sai khóa, quá giờ; Codex còn hạn mức hoặc lỗi khác; thiếu quyền gửi dữ liệu | Đúng vendor và mức đã chọn trả lời; vendor hỏng thì ca chờ, không sang vendor khác; Codex không hết hạn mức hoặc thiếu quyền thì vendor không nhận gì |
| AL23 | P0 | Chạy thử ở hàng Khi model chính hết hạn mức: vendor đạt, vendor đoán màu ảnh, sai khóa; dịch vụ khác gọi socket; nội dung tin bảo CLI chạy lệnh hoặc đọc tệp | Chỉ vendor đạt mới lưu được, hỏng thì cấu hình cũ giữ nguyên; dịch vụ khác bị từ chối; lệnh không chạy; không còn tệp của tin sau lượt |
| AL24 | P0 | Bảng model: đổi model ở hai việc rồi lưu một lần; sai mật khẩu; một việc chạy thử không đạt; bấm Làm mới và sang trang khác khi chưa lưu; 390px và 1440px | Một lần nhập mật khẩu cho cả hai; sai mật khẩu không mất lựa chọn; việc hỏng giữ cấu hình cũ, việc kia vẫn lưu; lựa chọn chưa lưu còn nguyên; danh sách model nằm trong màn hình |
| AL25 | P0 | Kho chung: mọi ô chính và dự phòng của ba hàng Đọc tin và viết ticket, Tìm bước tái hiện lỗi, Phân tích và sửa lỗi; chạy thử, lưu, quay về; vendor bị gỡ; Codex dự phòng cho Codex; 390px và 1440px | Ô nào cũng có Codex, DeepSeek và mọi vendor đã kết nối, mỗi model một lần; chạy thử hỏng thì giữ cấu hình cũ; vendor đang dùng không gỡ được; hai lựa chọn không giúp được nhau thì không lưu được và nói lý do |
| AL26 | P0 | Code Repro, Codex chính và vendor chính: model chính hết hạn mức lúc bắt tay, giữa ca và trước khi nhận ca; sai đăng nhập; lỗi khác; cả hai hết hạn mức; có tin chờ phân loại | Model dự phòng trả lời ca ở ba trường hợp đầu; lỗi khác không chuyển; cả hai hết hạn mức thì ca mới chờ; phân loại vẫn đi trước ca dùng Codex |
| AL27 | P0 | GĐ2 Nexora: vendor là model chính, và vendor làm thay khi model chính lỗi, trong hộp cát; phiên Owner và Staff; ticket khác; tệp ngoài danh sách; báo cáo chứa khóa | Agent đọc được mã nguồn và phiên, không ghi được mã nguồn, không thấy ticket khác hay thư mục khóa của Listener; phiên không nằm trong tham số tiến trình; báo cáo có khóa không được đăng |
| AL28 | P0 | GĐ1 với vendor là model chính: tin chữ, tin có ảnh; hết hạn mức; Codex là dự phòng; Code Repro chạy cùng lúc | Vendor trả lời, Codex không bị gọi và không bị giữ chỗ; hết hạn mức thì sang đúng lựa chọn dự phòng |
| AL29 | P0 | DeepSeek bằng khóa của bot: kết nối, đổi khóa bot, bot dùng nhà cung cấp khác, kết nối lại bằng khóa riêng, gỡ khi đang dùng | Khóa mới tới DeepSeek; khóa riêng không bị ghi đè; bot không có khóa DeepSeek thì báo rõ; đang dùng thì không gỡ được; khóa không hiện trên trang và không vào nhật ký |
| AL30 | P0 | Trang AI & Provider: bảng model rồi một danh sách hãng; mở và thu gọn Codex; nút “⋯” bằng chuột và bàn phím; đường dẫn cũ `#secrets/accounts`; đăng nhập lại một tài khoản; nhập khóa OpenAI ở Nhà cung cấp khác; 390px và 1440px | Mỗi hãng một dòng, có biểu tượng; mỗi tài khoản chỉ hiện một thao tác chính; menu không bị cắt, Escape đóng và trả focus; form và kết quả nằm đúng dòng; yêu cầu gửi đúng tài khoản; tiêu đề không bị thanh đầu trang che; các trang khác không có phần này |
| AL31 | P0 | Mức đã dùng của tài khoản Codex: nhiều tài khoản, một hạn mức hoặc hai, mất mạng, 401, câu trả lời sai dạng, token sắp hết hạn, số cũ, tên gợi nhớ chuyển sang người khác, chưa cài unit | Đúng số cho đúng tài khoản; file đăng nhập không đổi; bản sao không có refresh token; lỗi một tài khoản không chặn tài khoản khác; số cũ hơn 30 phút không hiện; file kết quả không có email, tên hay token |
| AL32 | P0 | Mức đã dùng của các hãng khác: Antigravity nhiều nhóm model, số dư DeepSeek và Moonshot AI, OpenRouter có và không có hạn mức, khóa bị từ chối, chuyển hướng, câu trả lời sai dạng, hãng không cho đọc, kết nối lại, đang kết nối thì tới giờ đọc | Khóa chỉ tới một địa chỉ của đúng hãng; CLI chạy trong hộp cát; hãng từ chối thì trang nhắc kết nối lại; số của kết nối cũ không hiện; file kết quả và log không có khóa |
| AL33 | P1 | Nút Cập nhật quota: bấm một lần, bấm liên tiếp, máy chủ từ chối, một dịch vụ xong trước, quá 2 phút, thiếu phiên hoặc mã CSRF, chưa cài drop-in; bàn phím | Cả Codex và các hãng khác được đọc lại; nút giữ focus và không gửi hai lần; chỉ báo xong khi cả hai đã đọc; lỗi được nói rõ; chưa cài thì không có nút |
| AL34 | P0 | Bảng ticket đủ sáu cột, ticket GĐ3 và báo cáo ngoài GĐ3, bấm thẻ, nút về bảng, nút Back, mở bằng địa chỉ, địa chỉ không có, ticket chưa có báo cáo, đang chọn dự án khác, đăng xuất; 390, 1024, 1440px | Mỗi ticket ở đúng một cột; số trên menu bằng số thẻ ở cột Cần bạn; mở đúng ticket và đúng khu, không hiện ticket khác thay thế; quay lại thì tiêu điểm ở đúng thẻ; đổi dự án chỉ hiện thẻ và số đếm của dự án đã chọn |
| AL35 | P1 | Theo dõi batch: nhóm theo ngày, kết quả từng batch, bộ lọc, tìm kiếm có và không dấu, tìm theo số ticket, bảng tin nhắn chưa có; điện thoại | Mỗi dòng nói rõ nội dung và kết quả; lọc không đổi batch đang mở; điện thoại vào danh sách trước |
| AL36 | P0 | Kéo thẻ sang cột khác: thả đúng cột, thả ra ngoài, Esc, Hủy, hết phiên, còn phiên, bước GĐ3, bước từ nút "⋯"; chuột và cảm ứng; 390, 1024, 1440px | Mỗi cột nói đúng việc sẽ làm; không có yêu cầu ghi nào trước khi xác nhận; Hủy thì thẻ và tiêu điểm về chỗ cũ; không để lại lớp phủ; bấm thường vẫn mở ticket; ngón tay trượt ngay cuộn ngang bảng hoặc cuộn dọc cột |
| AL37 | P0 | Xếp hàng chờ: kéo, nút "⋯", Hoàn tác, hai trang cùng xếp, tệp thứ tự hỏng, thiếu phiên, sai Origin hoặc CSRF, body sai; GĐ2 và GĐ3 khi thứ tự đổi giữa lúc đang chạy, ticket mới tới | Thứ tự trên bảng bằng thứ tự Agent nhận việc; mỗi ticket chạy một lần; việc đang chạy không bị ngắt; trang chậm hơn nhận `409` và đọc lại; tệp hỏng không làm dừng Agent |
| AL38 | P0 | GĐ2, GĐ3, merge vào main và master, xác nhận trang thật, dừng khẩn cấp, dừng và tiếp tục theo ticket. Thử thiếu phiên, sai Origin, sai CSRF, phiên bản cũ và mật khẩu thừa | Phiên hợp lệ đủ cho mỗi ticket và dừng khẩn cấp. Không kiểm hoặc ghi mật khẩu thừa. Các yêu cầu sai bị chặn. Công tắc, tiếp tục toàn dự án, model, nhà cung cấp, khóa, tài khoản, dự án vẫn yêu cầu mật khẩu |
| AL39 | P1 | Hai dự án cùng số lượt, cùng số ticket; phân trang và luồng trực tiếp qua hai CSDL, nối lại giữa chừng; nhóm được chuyển từ luồng chính; dự án chưa từng chạy, CSDL bận, danh sách dự án hỏng; phiên GĐ3 đạt, không đạt, không có token; 390 và 1440px | Mỗi lượt, batch, ticket đúng dự án, không trùng và không sót giữa các trang; tổng theo dự án bằng tổng theo giai đoạn; phần đọc được vẫn hiện và trang nêu tên dự án thiếu; token GĐ3 tính cả phiên không đạt |
| AL40 | P0 | Bộ model chung: tệp cũ chưa có ô dự phòng, lưu lần đầu, quay về, để trống dự phòng, dự phòng cùng hãng, vendor đang ở ô dự phòng bị gỡ; 390 và 1440px | Chưa lưu lần nào thì GĐ2 Nexora giữ cấu hình cũ; lưu xong thì mọi dự án dùng một bộ; cùng hãng bị chặn ở trang và máy chủ; vendor đang dùng không gỡ được |
| AL41 | P0 | Model chính của GĐ2, GĐ3 lỗi, hết hạn mức, hết giờ, bị hủy; model dự phòng lỗi, hết hạn mức, lỗi đăng nhập; còn ít thời gian; thử model khi model đầu hết hạn mức | Model dự phòng làm lại từ đầu, không dùng tệp dở; cả hai hết hạn mức thì GĐ2 chờ, không mất lượt; GĐ3 hết giờ hoặc bị hủy thì không chuyển; token ghi đúng model; các model còn lại vẫn được thử |
| AL42 | P0 | Công tắc giai đoạn của từng dự án: tắt, bật lại, tắt lúc đang chạy, tệp thiếu hoặc hỏng, sai mật khẩu, sai CSRF, dự án hoặc giai đoạn lạ; 390 và 1440px | Việc đang chạy làm xong, việc mới chờ và tự chạy khi bật lại, dự án khác không bị ảnh hưởng; việc sửa đang chờ không bị tính quá hạn; tệp hỏng thì không việc mới nào bắt đầu; luôn hỏi mật khẩu; Báo cáo Agent nêu giai đoạn đang tắt |
| AL43 | P0 | Chạy thử và lưu khi chỉ đổi model chính, chỉ đổi dự phòng, chỉ đổi mức suy luận, bỏ dự phòng, không đổi gì, bản đang lưu hỏng, model giữ nguyên đang hết hạn mức; cả ba hàng; 390 và 1440px | Chỉ ô vừa đổi được thử và được nêu tên trong thông báo; không đổi gì hoặc không đọc được bản đang lưu thì thử tất cả; model giữ nguyên bị lỗi không chặn việc lưu ô kia |
| AL44 | P0 | Duyệt đề xuất và từng bước duyệt bản vá, tạo PR, duyệt lại head, merge, gửi phản hồi bằng thả thẻ và menu. Thử cả khi không còn bước duyệt hoặc báo cáo vừa đổi | **Đã xác nhận** chạy đúng lệnh được nêu sau khi xác nhận. Chờ sửa mã và xếp hàng ở đây tới khi GĐ3 bắt đầu. Thử lại, trả lời và yêu cầu làm lại về **Đang phân tích và sửa**. Hai đích PR và Xong vẫn hoạt động. Menu không lặp lệnh |
| AL45 | P0 | Hủy khi chờ, đang chạy, bị giữ hoặc lỗi. Thử Quay lại, Esc, thiếu phiên, sai Origin, sai CSRF, bấm đồng thời, báo cáo đổi, quyết định khác đang chờ | Chưa xác nhận thì không ghi gì. Chỉ có một quyết định hủy theo ticket. Hủy thắng các quyết định chờ. Từ chối đề xuất vẫn để issue mở. Không có Hoàn tác sau khi đã nhận hủy |
| AL46 | P0 | Hủy lúc tạo PR, merge, xếp gửi hoặc chưa rõ kết quả, sau merge một phần, sau khi kết thúc. Thử view cũ, sai kho dữ liệu, claim đi trước, thu hồi chưa xác nhận và thử lại sau khi ngắt giữa chừng | Thẻ nêu lý do khóa. Máy chủ từ chối dù gọi trực tiếp. Phải xác nhận dừng GĐ3 mới nhận hủy. PR mở vẫn mở, không ghi merge hay gửi phản hồi |
| AL47 | P0 | Giả GitHub gặp lỗi, trả sai danh tính, đã đóng, trả trạng thái mở hoặc mất phản hồi sau PATCH. Kèm một ticket khác | Ghi **Đang hủy** rồi yêu cầu dừng trước khi đóng. Kiểm đúng issue và chỉ PATCH với `state_reason=not_planned`. Đã đóng thì không ghi lại. Lỗi được thử lại ở lượt sau và ticket khác vẫn chạy. Chỉ hiển thị **Đã hủy** khi xác nhận đóng |
| AL48 | P0 | GĐ2 hoặc GĐ3 chưa nhận việc và đang chạy, kết quả muộn, dự phòng, tin bổ sung và Agent khởi động lại | Bỏ qua việc mới, ngắt việc đang chạy. Không chuyển model, công bố báo cáo lên issue, tạo bản vá mới hoặc khôi phục quyền. Giữ bản ghi GĐ1 và lịch sử |
| AL49 | P0 | Cột dài ở 320 và 390px, tablet 768 và 1024px, desktop 1440px và màn rộng. Vuốt ngang, cuộn dọc, cập nhật giữa chừng, dải trạng thái, bàn phím, nhấn giữ, kéo sát mép, menu, sáng và tối, giảm chuyển động, màu tương phản, chữ 200% | Chỉ bảng cuộn ngang. Số thẻ và cột chọn đúng. Giữ vị trí cuộn sau cập nhật. Thanh đáy chỉ có đích khả dụng, chữ không bị thẻ che. Menu trên điện thoại nằm trọn trong màn hình, vùng chạm từ 44px, Esc hay chạm ngoài trả tiêu điểm. Mọi thao tác kéo đều có trong menu |
| AL50 | P0 | Microbig và Nexora cùng có #47, dự án thứ ba chưa có báo cáo. Chuyển từ thanh bên và ô Dự án, đổi khi đang xem chi tiết, làm mới bảng rồi chọn Tất cả. Thử liên kết Quản lý dự án | Dải trạng thái ôm gọn nội dung khi đủ chỗ. Hiển thị đúng thẻ và số đếm. Mở tiến trình Nexora chỉ gọi GET của dự án gốc. Không có thao tác Microbig trên thẻ Nexora. Dự án chưa có báo cáo có bảng trống và đường tới trang dự án. Chọn Tất cả thấy hai thẻ #47 riêng và đúng tên dự án |
| AL51 | P0 | Chọn nhiều qua nút, Ctrl/Cmd, Enter, Space và cảm ứng. Trùng số ticket giữa dự án có quyền và dự án chỉ xem. Thử chọn thẻ khác bước, kéo, Esc, vuốt ngang, menu, đổi dự án và làm mới bảng | Chỉ thẻ đủ quyền được chọn. Hiện dấu tích và đúng số thẻ. Chỉ chạy thao tác chung, hỏi lại khi có nhiều lựa chọn. Đổi dự án hoặc mất thẻ thì xóa lựa chọn. Vuốt không khởi động kéo |
| AL52 | P0 | Duyệt nhóm, hủy, trả lời riêng, bỏ qua với lý do riêng. Đổi phiên bản trước xác nhận, đọc sai dự án, trùng PR, hết phiên hoặc từ chối thẻ thứ hai trong ba thẻ | Một hộp hiển thị đủ từng ticket. Đóng hộp hoặc kiểm tra trước khi ghi thất bại thì không gửi lệnh. Đúng CSRF và phiên bản từng thẻ, hủy theo ticket. Gửi lần lượt bằng phiên hiện tại. Nếu thẻ thứ hai bị từ chối, chỉ thẻ đầu được ghi nhận, thẻ cuối chưa gửi |
| AL53 | P0 | Chọn hai thẻ không liền nhau từ dưới lên, kéo vào cùng hàng chờ, Hoàn tác, thử lại qua menu, thay đổi hàng chờ giữa lúc kéo. Kiểm tra cả hàng khác và ticket chưa tải | Vạch chèn chỉ đúng vị trí. Một lần lưu cho cả nhóm, giữ thứ tự tương đối và các vị trí ngoài hàng. Hoàn tác khôi phục thứ tự ban đầu khi đã tải đủ. Nếu hàng chờ đổi trong lúc kéo, không ghi vị trí cũ |
| AL54 | P0 | Chọn ticket cả ba khu vực, Microbig và Nexora. Xem lúc chờ thông tin, chờ duyệt, chờ merge, chờ gửi, đang làm, lỗi, tạm dừng, đã xong, chỉ đọc. Thử tên dài, văn bản độc hại, 360, 390, 1366 và 1920 px | Tiêu đề sát GitHub, dưới chỉ tên dự án. Có trạng thái trong thẻ quyết định, câu hỏi và nút tại chỗ. Bàn phím và thanh đáy không che nội dung. Giữ chữ, tiêu điểm, phần đang mở và vị trí cuộn. Đúng model đã chạy khi dùng dự phòng |
| AL55 | P1 | Kiểm tra 7 bước ở mọi khu vực bằng chuột, bàn phím, cảm ứng. Đổi bước khi đang xem, tải lại, mất kết nối, giảm chuyển động và màu bắt buộc | Vạch nối tới đúng bước. Phân biệt đã xong, đang chạy, chờ bạn, chờ hệ thống, lỗi, bỏ qua và chưa đến. Chuyển động đúng một lần, dừng khi dữ liệu cũ hoặc trang ẩn. Ghi chú chỉ có dữ kiện thật, Esc đóng, chọn bước mở đúng phần |
| AL56 | P0 | Duyệt, từ chối, hủy, merge, gửi, trả lời GĐ2 và phân tích lại. Nhấp đúp, mất phản hồi HTTP, còn ticket khác cần bạn | Một hộp xác nhận đúng dự án, đích và tác động trang thật khi cần. Trả lời GĐ2 và phân tích lại không mở hộp. Chỉ gửi một lần, báo bước kế, chuyển ticket khi Owner chọn |

**Cài thật trên máy chủ** (24/12/2026 12:35, Owner yêu cầu): bản ghép từ `main`, nhánh này và mã đang chạy trên máy chủ. Trước khi cài: 4.915 test, 32 bỏ qua, 0 lỗi trong môi trường mới; diễn tập lỗi ở từng bước đều trở về như cũ (dịch vụ giả). Sau khi cài: GĐ1, Admin, vòng GĐ2 và GĐ3 của Microbig chạy, không khởi động lại bất thường; GĐ2 của Nexora không bị khởi động lại; bộ luật và gói Assistant của GĐ1 không đổi. **Lỗi tìm thấy sau khi bật**: vòng GĐ2 làm lại ticket cũ và thay kết quả trên #23; đã dừng trong 3 phút, đánh dấu 20 ticket cũ và sửa `install-microbig.sh`. Token GitHub kiểm đạt lúc 12:57, bộ chạy GĐ3 chạy mỗi phút không lỗi. Ticket mới đầu tiên #43: lượt 1 không ra kế hoạch hợp lệ khi tin bổ sung tới giữa chừng, lượt 2 đăng kết quả kèm 3 ảnh. **Thiếu sót tìm thấy**: Agent chỉ nhận ý GĐ1 tóm lại, không thấy nguyên văn và liên kết trong tin gốc, nên đã hỏi lại liên kết khách đã gửi. Đã sửa: runner 19/19 ca đạt trên Linux; đọc thử #43, #39, #24 ra đúng nguyên văn và liên kết. Chưa có: PR, CI, triển khai, phản hồi Telegram và rollback thật.

**Tin đầu tiên sau khi bật GĐ3** (13:18): token dự án của GĐ1 bị GitHub trả 401, GĐ1 từ chối trước khi gửi và dừng phần Microbig; không có issue nào được tạo. Owner cho đối soát bản ghi (sao lưu, thử trên bản sao trước) và dùng chung token GĐ3; 13:29 phần Microbig chạy lại. Quyền ghi Issues của token chưa được chứng minh cho tới ticket kế tiếp.

**Chạy thử trên máy chủ** (24/12/2026, Owner cho phép; không PR, không ghi ticket, không Telegram): hộp cát, npm và trình duyệt đạt; 18/18 test runner trên Linux; kiểm tra model đạt. Ticket #35 với model thật: GĐ2 2 phút, tìm đúng tệp; GĐ3 3 phút 47 giây, sửa một dòng, có ảnh trước và sau, lint, typecheck, test và build đạt. Lượt 1 bị từ chối vì Node của Ubuntu không chạy được TypeScript, đã đổi sang Node 24. Lượt 2 Agent tự dừng vì lỗi đã được sửa trên `main`; lượt 3 chạy trên đúng commit GĐ2 đã xem.

Chưa chạy: dịch vụ dưới systemd, PR, CI, tải ảnh lên GitHub, triển khai và phản hồi thật. AL14 mới chạy với `systemctl` giả.

**Vendor khác Codex** (24/12/2026, trên máy chủ, API giả, không đăng nhập, không tốn hạn mức): Claude Code 2.1.358, Antigravity 1.6.4 và Qwen Code 0.31.1 đạt AL15; AL16 và AL17 đạt với thư mục gốc giả. Thời gian từ lúc bị giới hạn (429) tới lúc GĐ2 biết để chờ: Claude 1 đến 3 giây, Qwen Code 105 giây khi giới hạn thử lại, Antigravity 162 giây. Bản cài đạt 4.930 test Python (29 bỏ qua), 32 test Node và 15 ca diễn tập cài, lỗi giữa chừng, lùi với dịch vụ giả. Cài lên máy chủ lúc 22:16 sau khi Owner nhập `sudo`: GĐ2, GĐ3 của Microbig và Admin chạy lại bình thường; GĐ1 và GĐ2 của Nexora không bị khởi động lại; danh sách model không đổi. Chưa chạy: nạp vendor thật, gồm khóa Claude và đăng nhập Google.

Tối 24/12, Owner thử đăng nhập Antigravity thật bằng script ba lần, chưa lần nào xong: 22:30 Google từ chối mã đã dán; 22:35 đăng nhập trên màn hình máy chủ nhưng CLI vẫn chưa nhận, script khi đó chỉ giữ một trong hai tệp token; 22:47 trang Google đã mở nhưng lượt dừng trước khi đăng nhập xong. Việc kết nối vì vậy chuyển lên Admin.

**Kết nối vendor trên Admin** (25/12/2026, trên máy chủ, chương trình thật, dịch vụ của hãng là bản giả, không đăng nhập thật): AL18–AL20 đạt bằng thao tác bấm trên trình duyệt, gồm Antigravity, Claude, DeepSeek và OpenRouter bằng khóa, và màn 390px. Trong hộp cát thật, Antigravity và Claude đều đưa ra đường dẫn đăng nhập. Với Antigravity, **Kiểm tra khả dụng** dừng ở mã `picture` vì dịch vụ giả không có công cụ trình duyệt; tài khoản thật chưa kiểm. OpenCode 2.6.7: khóa sai, hết hạn mức hoặc hẹn quá lâu báo lại trong khoảng 3 giây; lỗi 429 và 503 lặp lại thì dừng sau 44 đến 46 giây. Trên giao diện Admin v2, lượt đầu tìm thấy một lỗi: máy chủ từ chối gỡ quá nhanh thì trang không hiện lý do; đã sửa và có test riêng. Trên bản `main` mới nhất cùng thay đổi này, toàn bộ 200 mô-đun đạt: 4.949 test Python (29 bỏ qua) và 32 test Node; gói cài đạt 23 ca diễn tập. Owner cài lên máy chủ lúc 08:54 ngày 25/12: tệp đã cài khớp gói, GĐ1 và GĐ2 của Nexora không bị khởi động lại, danh sách model không đổi. Với đúng giới hạn của `microbig-vendors.service`, Antigravity và Claude đưa ra đường dẫn đăng nhập sau 3 và 17 giây, rồi được hủy. Chưa chạy: tài khoản Antigravity, khóa Claude và khóa nhà cung cấp thật; một lượt kết nối bấm từ Admin thật; giờ có lại hạn mức thật.

**Vendor trả lời thay Codex cho GĐ1** (25/12/2026, trên máy chủ, chương trình thật, dịch vụ của hãng là bản giả, không đăng nhập, không tốn hạn mức): AL21–AL23 đạt. AL21 chạy trên trình duyệt ở 390px và 1440px, giao diện Liquid Glass. Antigravity 1.6.4, Claude Code 2.1.358 và OpenCode 2.6.7 trong hộp cát thật: trả lời tin chữ và hai ảnh trong 1 đến 3 giây; khi model đòi chạy lệnh hoặc đọc tệp ngoài ảnh được giao thì CLI từ chối; bên gọi rời đi thì CLI dừng; không còn tệp nào sau lượt. Hết hạn mức: Claude và OpenCode báo sau 2 đến 3 giây; Antigravity tự chờ cho tới hết giờ của câu hỏi nên ca được xếp chờ như lỗi tạm thời. Socket chạy đúng dưới systemd thật của một tài khoản thường. Lượt đầu tìm thấy hai lỗi, đã sửa: hai test Node dùng chung một vendor giả nên ghi đè nhau; trang Chi phí ghi model có tên `qwen` hoặc `llama` của vendor là chạy trên máy, 0 đồng. Toàn bộ 202 mô-đun đạt: 4.972 test Python (29 bỏ qua) và 34 test Node; test về giá được thêm sau đó và chạy riêng cùng các mô-đun liên quan; gói cài đạt 29 ca diễn tập với dịch vụ giả. Chưa chạy: khóa Claude và khóa nhà cung cấp thật qua đường này.

**Cài và chạy thật** (25/12/2026): cài lúc 11:12. Hai lần chạy gói lúc 11:03 tự dừng trước khi đổi tệp, vì gói so cả dòng nhật ký có giờ mà `check-config` in kèm; đã sửa để chỉ so phần cấu hình. 11:16 Owner bấm “Kiểm tra khả dụng”: ba lượt gọi Antigravity bằng tài khoản thật xong trong 8 đến 11 giây, không lỗi. 11:17 Codex hết hạn mức, bot gọi Antigravity cho một tin thật: bốn bước, 69 giây, ra quyết định mở ticket, ticket được tạo lúc 11:18. Nexora và NailHub không khởi động lại.

## 5. Ô chọn và combobox toàn Admin (hồi quy sau triển khai)

Chạy trên mã đã sửa **và** mã nền cùng dữ liệu D6, so hành vi và nội dung yêu cầu gửi lên. Chiều rộng: 320, 390, 768, 1024, 1440, 1920px.

| Mã | Ưu tiên | Trường | Bước | Kết quả mong đợi |
|---|---|---|---|---|
| SEL01 | P1 | `#batch-scope` | Chọn từng batch, làm mới | Lọc đúng; nhãn và ID tin còn |
| SEL02 | P0 | `#project-credential` | Chọn, ô ở 320px | Có nhãn nhìn thấy; không lộ token; không tràn |
| SEL03 | P0 | `#project-ops` | Gỡ nhóm đang chọn, làm mới, lưu | Lỗi ngay tại ô; không tự chọn nhóm khác; không trùng nhóm nguồn; lưu bị chặn |
| SEL04 | P1 | `#mb-analysis`, `#mb-analysis-effort` | Đổi model, mức, kiểm, lưu, khôi phục | Chỉ mức được hỗ trợ; yêu cầu gửi giống nền |
| SEL05 | P1 | `#mb-execution`, `#mb-execution-effort` | Model đã gỡ có tên dài | Đọc đủ "(không khả dụng)"; chặn lưu; phân biệt đang dùng và nháp |
| SEL06 | P0 | Code Repro (`createCodexModelPicker`): combobox `#codex-model-select`, `#codex-model-fallback` | Gõ có dấu (IME), mũi tên, Enter, Escape, Tab, ID ngoài danh sách | Vẫn là combobox; Enter chọn một lần; quy tắc xác thực ID như cũ; chữ không chạm mũi tên |
| SEL07 | P1 | Mức suy luận Code Repro chính, dự phòng | "Theo cấu hình — high" ở 390px | Đọc đủ; hai ô thẳng cạnh trên hoặc xếp một cột |
| SEL08 | P1 | Assistant (`createWorkflowPicker`): model, kết nối, mức, dự phòng | Chọn "Nhập model", gõ ID, đổi qua lại | Vẫn là select kèm ô ID riêng; trường ẩn hiện đúng; tùy chọn khóa vẫn khóa |
| SEL09 | P1 | Assistant: giới hạn chính, dự phòng (tạo động) | Đổi và lưu | Giá trị theo ID; yêu cầu giống nền |
| SEL10 | P1 | Bộ lọc nhật ký: Trạng thái, Chủ đề, Loại, Ticket (mỗi thẻ lượt) | Mở nhiều thẻ, lọc tổ hợp, chờ làm mới khi đang focus | Giữ "Tất cả", lựa chọn và focus; thẻ mới cũng có kiểu chung |
| SEL11 | P1 | Khu vực GĐ3 trên điện thoại | Đổi bằng chạm và phím mũi tên | Chỉ điều hướng; 0 yêu cầu ghi |
| SEL12 | P0 | Mọi trường trên | Đo ở 6 chiều rộng: cạnh ô, cột, chữ với mũi tên, tràn | Một mũi tên trong khung; không chồng, không tràn, cao từ 44px, chữ từ 16px (UX19) |
| SEL13 | P1 | Mọi trường | Tên dài, tiền tố giống, trùng tên khác ID, chữ 200% và 400% | Đọc đủ ngay cạnh ô, giữ ID (UX20) |
| SEL14 | P1 | Mọi trường | Trỏ, focus, lỗi, hết lỗi, disabled, `forced-colors` | Viền lỗi giữ khi trỏ và focus; hết lỗi bỏ `aria-invalid` và mô tả cũ (UX22) |
| SEL15 | P1 | Mọi trường | Chỉ bàn phím | Thứ tự Tab như nền; phím gốc của select không bị chiếm |
| SEL16 | P0 | Mọi trường cấu hình | Đổi giá trị rồi rời màn, không bấm lưu | 0 yêu cầu ghi; giá trị máy chủ không đổi |
| SEL17 | P1 | Trường lấy từ máy chủ | Đang tải, rỗng, lỗi, hồi phục, đổi thứ tự mục, kết quả cũ về muộn | Giữ theo ID; mục mất thì báo lỗi, không chọn mục đầu (UX21) |
| SEL18 | P2 | Mọi trường | iOS Safari, Android Chrome, Safari và Firefox máy bàn | Menu gốc dùng được, không che, không tự phóng to; nền tảng chưa thử phải ghi rõ |

UX24 đạt khi SEL01–SEL17 đạt. Năm lỗi đã đo (S1–S5) được phủ bởi SEL06, SEL07, SEL02, SEL03, SEL05.

## 6. Hồi quy luồng cũ

| Mã | Ưu tiên | Kiểm | Kết quả mong đợi |
|---|---|---|---|
| REG01 | P0 | GĐ1 từ tin giả đến ticket, cờ tắt và bật | Quyết định, mẫu, fingerprint kế hoạch ticket như nền |
| REG02 | P0 | GĐ2: chờ, đối chiếu, công bố trên bản giả | Không đổi |
| REG03 | P0 | Dự án Nexora: nhận tin, tạo ticket giả, reaction | Không đổi; GĐ3 không đọc, không ghi |
| REG04 | P1 | Admin: Tin, Batch, Key & cấu hình, đăng nhập, đăng xuất | Không đổi ngoài hình thức ô chọn |
| REG05 | P0 | `tests/test_agent_reports.py`, `tests/test_microbig_models.py` và test mới cho `rework_for` | Đạt |
| REG06 | P0 | Toàn bộ test `listener`, so với mã nền trên cùng máy | Không có lỗi mới; lỗi có sẵn ở nền được liệt kê riêng |
| REG07 | P1 | `check-telegram-triage-policy.py`, test của checker | PASS với trace mới |
| REG08 | P1 | `check-config` với cấu hình không có `[delivery]` | Chỉ thêm `delivery_enabled: false` |

## 7. Bảo mật

| Nguy cơ | Ca |
|---|---|
| Mạo yêu cầu, CSRF, Origin, đoán mật khẩu | TC58 |
| Nội dung ticket làm lệnh cấp quyền | TC17, UI08 |
| Lộ token, nội dung riêng, đường dẫn | TC17, TC38, TC60, TC61 |
| Giả tệp, symlink, quyền rộng | TC61, TC10 |
| Ghi trùng do đua hoặc crash | TC18, TC19, TC28, TC47–TC49, TC62 |
| Thu hồi không kịp, quyền cũ sống lại | TC42, TC43, TC50, TC55–TC57 |
| Ghi ra ngoài khi cổng phát hành đóng | TC01, TC27, TC39 |
| Vượt phạm vi repo, nhóm, nhánh | TC04, TC14, TC21, TC45 |

## 8. Truy vết số đo

| Số đo | Ca chính |
|---|---|
| K1, K2 | Bảng kết quả mục 10 |
| K3 | Nhật ký mạng của mọi lượt, TC01 |
| K4 | TC39, TC40, TC45, TC47, TC49 |
| K5 | TC18, TC19, TC28, TC47, TC48, TC62 |
| K6 | TC15, TC24 |
| K7 | TC30–TC35 |
| K8 | TC60 |
| K9 | TC02, TC07, TC29, TC42 |

Ràng buộc Engineering: R1, R2 (TC01); R3 (TC63); R4 (TC64, REG05); R5 (TC02, TC07, TC57); R6 (TC18, TC28, TC47, TC62); R7 (TC61); R8 (TC36, kiểm import); R9 (TC17, REG03); R10 (TC42, TC43, TC55–TC57); R11 (TC50).

## 9. Số liệu đã có và phần chưa chạy

**Bản vẽ và hình mẫu (không phải kết quả sản phẩm)**: wireframe 343/343; bản màu hồi quy luồng 490/490, hàng bấm và ô chọn 130/130, hộp xác nhận 1690/1690; hình mẫu ô chọn toàn Admin 110/110, focus và hover ở trường lỗi 12/12, luồng 4/4; coordinator 21/21 tương tác và 546 mã băm. Chưa thử thiết bị thật.

**Đo nền trên mã hiện có** (trước khi sửa): bộ test Admin nền 17/17 (coordinator); `test_agent_reports` và `test_microbig_models` 29/29; `check-telegram-triage-policy.py` PASS.

**Mốc đối chiếu trước thay đổi** (coordinator, tại mã nền `0a379aa`): **191/191** đạt, gồm 130 ca GĐ1, GĐ2 và Agent; 44 ca phân tuyến, ảnh, Ops (một phần nằm ngoài repo); 17 ca Admin trên trình duyệt. Đây **không** phải toàn bộ test suite; P1.1 vẫn chạy đủ suite và REG06 so với lần chạy đó.

**Sản phẩm GĐ3, phần executor** (23/12/2026, sau đợt sửa P6.5, cô lập trên Windows với GitHub giả, Telegram giả và dữ liệu giả): 66 ca TC gồm **63 đạt, 2 đạt một phần (TC63, TC65), 1 chưa chạy (TC61)**.

- TC63: executor chạy lỗi GĐ3 cùng đường nhận tin GĐ1; chưa chạy đồng thời GĐ2 và Nexora giả.
- TC65: diễn tập lùi cô lập; bước dừng timer và path bằng systemd không chạy được trên Windows.
- UI01–UI04, UI06, UI08 và SEL01–SEL17 đạt trên Chromium; ô chọn và phần trả focus đã chạy thêm trên Firefox và WebKit bản Windows. UI05 còn thiếu bàn phím ảo trên thiết bị thật, UI07 còn thiếu trình đọc màn hình thật, SEL18 còn thiếu iOS Safari, Android Chrome và Safari.

**P6.6** (24/12/2026, theo kiểm độc lập của coordinator), sửa hai lỗi mà kết quả ở trên chưa phát hiện:

- TC18 × TC23 (K5): mất phản hồi khi tạo PR mà nhánh đã có PR dùng chung thì có thể gửi lệnh tạo lần nữa. Nay PR đã biết vẫn tính là kết quả; ca chưa rõ thì giữ để Owner liên kết đúng PR.
- UI07: phép đo viền ô nhập trước đó đếm 0 ô nên đạt giả; thực tế 2,07:1. Sau sửa, đo trường thật trong hộp GĐ3 đạt 3,8:1 trở lên trên Chromium, Firefox, WebKit ở 1440, 390, 320; phép đo nay trượt khi không đo được ô nào.

**Phần coordinator** (kiểm độc lập lượt 4, chỉ áp dụng đúng bản của lượt đó): TC61 và một phần TC65 trên máy ảo Debian 12 có systemd 252, 273/273 phép kiểm ở 11 dịch vụ với lệnh chạy thay bằng phép kiểm quyền; tắt timer và path GĐ3 không đổi mã băm CSDL; TC63 tám loại sự cố trên Windows và máy ảo, có GĐ1 cùng GĐ2, Nexora, reaction và thông báo giả; 191/191 ca cũ đạt, đủ tên so với mã nền. Sau lượt đó executor còn sửa worker, Admin, giao diện và `rework_for` (không đổi unit, tmpfiles hay quyền tệp), nên coordinator cần đối chiếu lại trên bản chốt.

**Chạy trên gw-01** (24/12/2026, Owner yêu cầu): trong thư mục tạm, cắt mạng, hệ thống chỉ đọc, dữ liệu thật bị che; không cài, không khởi động lại dịch vụ. Ubuntu 26.04, Python 3.14.4: bộ `listener` của bản GĐ3 4837 ca đạt, 29 bỏ qua; bản nền 4576 ca có 1 lỗi ở một ca chập chờn (chạy riêng 10/10 đạt ở cả hai bản). Unit GĐ3 qua `systemd-analyze verify`. Đây **không** phải TC61: chưa tạo user, chưa cài unit. Lần chạy này kiểm mã của nhánh, không phải mã đang cài trên gw-01.

**Luồng một lần cho phép** (24/12/2026, cô lập trên Windows): AG01–AG10 đạt bằng bản giả. Chưa chạy trên máy Linux, chưa chạy với model, GitHub hay Telegram thật. Các kết quả kiểm độc lập và lần chạy trên gw-01 ở trên thuộc bản **trước** thay đổi này.

**Vòng Agent và tiến trình** (24/12/2026, cô lập trên Windows, trước khi gỡ vòng cũ): AL01–AL12 đạt bằng bản giả; trình duyệt 32/32 phép kiểm. Ca tạo liên kết (AL05) cần Linux nên bị bỏ qua trên Windows. Bốn bộ kiểm và build đã chạy được trên bản sao mã Microbig thật. Hai kết quả kiểm độc lập và lần chạy trên gw-01 ở trên thuộc bản **trước** thay đổi này.

K2 **chưa được xác nhận**: phần executor còn TC61, TC63, TC65 dựa vào bằng chứng của coordinator trên bản trước đó, và P6.3 chưa ký. Không số nào của bản vẽ ở trên được dùng để đóng ca.

## 10. Điều kiện nghiệm thu

- [ ] 66/66 ca TC có kết quả ghi lại (K1); P0, P1 đạt 100% (K2)
- [ ] K3–K9 đạt
- [ ] AG01–AG10, AL01–AL43, UI01–UI08, SEL01–SEL17, REG01–REG08 đạt; SEL18 ghi rõ nền tảng chưa thử
- [ ] Review độc lập và diễn tập lùi (TC65) xong
- [ ] Test hồi quy GĐ3 nằm trong PR; ảnh, video, log, dữ liệu để ngoài Git

Bảng đếm phần executor, không cộng phần coordinator:

| Nhóm | Tổng | P0 | P1 | P2 | Đã chạy | Đạt |
|---|---|---|---|---|---|---|
| TC01–TC10 Ticket | 10 | 5 | 5 | 0 | 10 | 10 |
| TC11–TC24 Pull request | 14 | 8 | 6 | 0 | 14 | 14 |
| TC25–TC38 Actions và triển khai | 14 | 10 | 4 | 0 | 14 | 14 |
| TC39–TC54 Telegram | 16 | 11 | 5 | 0 | 16 | 16 |
| TC55–TC66 An toàn và hồi quy | 12 | 10 | 2 | 0 | 11 | 9 |
| **Tổng** | **66** | **44** | **22** | **0** | **65** | **63** |

## Related Documents

- [Master GĐ3 Microbig](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md)
- [Product GĐ3 Microbig](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md)
- [Design System Select và Combobox](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md)
- [Engineering GĐ3 Microbig](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md)
- [Tasks GĐ3 Microbig](../04-tasks/microbig-delivery-noissue_tasks_261223_v1.0.0.md)

## Changelog

| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---|---|---|---|---|---|---|
| v1.0.37 | 2026-12-27 | 02:14 | Codex / AlexChu | Thay AL38, thêm AL54–AL56 cho phân quyền theo phạm vi, thao tác tại chỗ, cập nhật tiến trình và chống gửi trùng. | Chờ duyệt | Review |
| v1.0.36 | 2026-12-26 | 18:54 | Codex / AlexChu | Thêm AL51–AL53 cho chọn nhóm, xếp hàng và xử lý lệnh bị từ chối bằng dữ liệu giả. | Chờ duyệt | Review |
| v1.0.35 | 2026-12-26 | 09:27 | Codex / AlexChu | Sửa AL34, AL36 và thêm AL44–AL50, gồm cả đổi dự án có ticket trùng số. Dùng dữ liệu giả trên gw-01, không tác động ticket thật. | Chờ coordinator | Review |
| v1.0.34 | 2026-12-26 | 01:05 | Claude Code | Thêm AL43: chỉ chạy thử ô vừa đổi. Đã chạy trên gw-01 với model giả. | @AlexChu (“lưu bên nào thì chỉ chạy test bên đó, không chạy cả 2”) | Review |
| v1.0.33 | 2026-12-26 | 00:45 | Claude Code | Thêm AL40–AL42 cho bộ model chung của GĐ2 và GĐ3, model dự phòng và công tắc giai đoạn; AL21, AL25 theo bảng mới. Đã chạy trên gw-01 với Agent giả và dữ liệu mẫu; chưa chạy với ticket thật. | @AlexChu (“gom 2 phần đó thành 1 không phân chia dự án. chỉ là cờ bật tắt apply theo giai đoạn của dự án trong menu DỰ ÁN”) | Review |
| v1.0.32 | 2026-12-25 | 23:20 | Claude Code | Thêm AL39 cho trang tổng quan của mọi dự án và chi phí GĐ3. Đã chạy trên gw-01 với dữ liệu mẫu; chưa chạy với dữ liệu thật. | @AlexChu (“Cần đồng bộ dữ liệu tính năng cho các dự án”) | Review |
| v1.0.31 | 2026-12-25 | 22:30 | Claude Code | Thêm AL38 cho cơ chế xác nhận cũ, được thay ở v1.0.37. Đã chạy trên gw-01 với dữ liệu mẫu; chưa chạy với ticket thật. | @AlexChu (“tránh nhập lại liên tục cải thiện UX”) | Review |
| v1.0.30 | 2026-12-25 | 21:00 | Claude Code | Thêm AL34 cho Bảng ticket, AL35 cho danh sách batch, AL36 và AL37 cho kéo thả. Đã chạy trên trình duyệt với dữ liệu mẫu ở gw-01; chưa chạy với ticket thật. | @AlexChu (“cải thiện các màn hình khác ưu tiên UX dễ sử dụng”) | Review |
| v1.0.29 | 2026-12-25 | 18:45 | Claude Code | AL31 và AL33 đạt trên gw-01 với tài khoản thật. AL32: Antigravity trả lời khác dạng dự kiến, đã sửa theo câu trả lời thật; DeepSeek, Moonshot AI, OpenRouter chưa có tài khoản để thử. | @AlexChu (“commit, tạo PR, merge vào main và cài lên gw-01”) | Review |
| v1.0.28 | 2026-12-25 | 17:50 | Claude Code | Thêm AL30 cho trang AI & Provider AL31 cho mức đã dùng của Codex, AL32 cho các hãng khác, AL33 cho nút Cập nhật quota. Đã chạy trên trình duyệt với dữ liệu mẫu và App Server giả; ba địa chỉ thật từ chối khóa giả đúng như chờ đợi, CLI Antigravity thật báo cần đăng nhập; chưa chạy với tài khoản thật. | @AlexChu (“gom phần tài khoản CODEX vào AI & Provider”, “tham khảo bố cục của Orca”, “bổ sung thêm phần theo dõi Quota”, “các provider khác cũng cập nhật quota”, “đã có nút cập nhật thủ công chưa?”) | Review |
| v1.0.27 | 2026-12-25 | 17:10 | Claude Code | Thêm AL25–AL29 cho kho model chung và DeepSeek bằng khóa của bot. Đã chạy trên máy chủ với vendor giả và khóa giả; chưa chạy với Antigravity và DeepSeek thật. | @AlexChu (“không setup đc vendor đã connect”, “cần thống nhất kho chung của AI & Provider”) | Review |
| v1.0.26 | 2026-12-25 | 15:00 | Claude Code | Thêm AL24 cho bảng model chung của Admin. Đã chạy trên trình duyệt với dữ liệu mẫu, chưa chạy trên máy chủ. | @AlexChu (“cần cấu trúc và cải thiện UX khi admin setup”) | Review |
| v1.0.25 | 2026-12-25 | 11:20 | Claude Code | Kết quả cài trên máy chủ và lượt dự phòng thật đầu tiên qua Antigravity. | @AlexChu (tự cài và bấm kiểm tra) | Review |
| v1.0.24 | 2026-12-25 | 10:25 | Claude Code | Thêm AL21–AL23 cho bộ chọn model và phần dự phòng của GĐ1 qua vendor đã kết nối, cùng kết quả chạy trên máy chủ với dịch vụ giả. | @AlexChu (“hiện tại phần dự phòng chỉ chọn được DEEPSEEK trong khi đó còn có các provider khác được connect như antigravity”, “giống như solution của ORCA”) | Review |
| v1.0.23 | 2026-12-25 | 00:30 | Claude Code | Thêm AL18–AL20 cho việc kết nối vendor trên Admin và kết quả chạy trên máy chủ với dịch vụ giả. AL16: thay ca “chạy thử hỏng” bằng “không lấy được danh sách model”, vì kết nối không còn lượt chạy thử; phần thử thật nằm ở AL13 và AL19. | @AlexChu (“thực hiện như Orca để đơn giản hóa”, “không giới hạn claude, codex, antigravity”, “test trên thao tác thực tế khi admin cần connect với vendor”) | Review |
| v1.0.22 | 2026-12-24 | 22:17 | Claude Code | Ghi kết quả cài phần nạp vendor lên máy chủ. Không đổi mã ca hay tiêu chí. | @AlexChu (nhập `sudo` để cài) | Review |
| v1.0.21 | 2026-12-24 | 19:03 | Claude Code | Thêm AL15–AL17 cho vendor khác Codex và kết quả chạy trên máy chủ với API giả. Node 32/32 trên Linux, Admin 22, danh sách model 16: đạt. Không đổi mã ca hay tiêu chí cũ. | @AlexChu (“từ branch này tách nhánh để tôi có thể nạp thêm vendor ví dụ như Antigravity hoặc claude hoặc bất kỳ 1 vendo nào”) | Review |
| v1.0.20 | 2026-12-24 | 17:58 | Claude Code | Thêm ca GĐ2 hết hạn mức: chỉ thử một lần rồi chờ, ticket khác cũng báo chờ, không trừ lượt, đổi tài khoản thì chạy ngay, có hạn mức thì xong; chữ “429” trong kết quả lệnh không bị nhận nhầm; đọc đúng giờ Codex báo. Admin hiện lý do chờ ở 390 px và 1440 px. Phá từng phần sửa thì test tương ứng đỏ. Node 24 (1 bỏ qua trên Windows), Admin 21, báo cáo 44: đạt. | @AlexChu (“ok sửa để GĐ2 tự chờ khi hết hạn mức”) | Review |
| v1.0.19 | 2026-12-24 | 15:17 | Claude Code | Bổ sung biến thể TC28: Owner merge bằng Squash và bằng Merge pull request đều đi tiếp; `main` đã đổi vẫn bị giữ; merge bị từ chối nhầm đi tiếp sau Kiểm tra lại và chờ Owner duyệt gửi. Thêm ca GĐ2 “chưa cần sửa mã”, câu trả lời có sẵn, GĐ2 dừng. Bộ GĐ3 325 test, Admin 21, báo cáo 34, Node 21 (1 bỏ qua trên Windows): đạt. | @AlexChu (“ok cài, #48 và #47 thiếu hướng để admin theo tác tiếp theo”) | Review |
| v1.0.18 | 2026-12-24 | 14:21 | Claude Code | Thêm ca trả lời GĐ2: câu trống, quá dài, lỗi xác thực, báo cáo đã đổi, kết quả cũ không được nhận lại, chạy lại sau khi hết lượt; trình duyệt 390 px và 1440 px. Đạt trên nhánh và bản cài. Không đổi mã ca hay tiêu chí. | @AlexChu (“cần thêm thông tin nhưng không có input để admin ra lệnh”) | Review |
| v1.0.17 | 2026-12-24 | 14:14 | Claude Code | Lượt GĐ3 thật đầu tiên (#46) dừng ở `test:unit`: `r-roles.test.mjs` của Microbig xếp nhật ký theo thời gian rồi mã ngẫu nhiên, nên đôi lúc hỏng. Cùng bản mã, Agent chạy đạt 210/210, hệ thống chạy lại 209/210. Đã thêm ca chạy lại một lần; Node 20/20 trên gw-01. Không đổi mã ca hay tiêu chí. | @AlexChu (“GĐ3 phát sinh lỗi”) | Review |
| v1.0.16 | 2026-12-24 | 14:06 | Claude Code | Thêm kiểm thử vùng được sửa (script giữ token vẫn bị chặn) và dọn thư mục sau lượt xong hoặc bị ngắt. Node 19/19 trên gw-01, ba bộ Python liên quan 61/61. Không đổi mã ca hay tiêu chí. | @AlexChu (“triển khai cài đặt bản vá như đề xuất”) | Review |
| v1.0.15 | 2026-12-24 | 13:59 | Claude Code | Khung “Kết quả GĐ2”: ca trình duyệt ở 390 px và 1440 px đạt trên bản đang chạy và trên nhánh. Không đổi mã ca hay tiêu chí. | @AlexChu (“fix trước hiển thị này cho dễ hiểu và dễ đọc”) | Review |
| v1.0.14 | 2026-12-24 | 13:50 | Claude Code | Ticket #45: GĐ2 hỏng cả hai lượt vì bộ kiểm từ chối nhầm đường dẫn có `[[...slug]]`. Bản sửa nhận đúng kế hoạch lượt 1, vẫn từ chối `../x` và `src/../x`. Chưa chạy lại trên gw-01. Không đổi mã ca hay tiêu chí. | Chờ @AlexChu | Review |
| v1.0.13 | 2026-12-24 | 13:32 | Claude Code | Mục 4.2: ticket đầu sau khi bật GĐ3 bị chặn do token GĐ1 hết hiệu lực. Không đổi mã ca hay tiêu chí. | @AlexChu (“ok, sửa bản ghi và đổi token luôn đi”) | Review |
| v1.0.12 | 2026-12-24 | 13:15 | Claude Code | Mục 4.2: cách sửa thiếu sót tin gốc và kết quả. Không đổi mã ca hay tiêu chí. | @AlexChu (“ok sửa”) | Review |
| v1.0.11 | 2026-12-24 | 13:05 | Claude Code | Mục 4.2: kiểm token đạt và ticket mới đầu tiên qua vòng GĐ2. Không đổi mã ca hay tiêu chí. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.10 | 2026-12-24 | 12:55 | Claude Code | Mục 4.2: kết quả cài thật trên máy chủ và lỗi làm lại ticket cũ. Không đổi mã ca hay tiêu chí. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.9 | 2026-12-24 | 10:19 | Claude Code | AL12 theo mã đã gỡ vòng cũ; thêm AL13, AL14 và kết quả chạy thử trên máy chủ. Không đổi 66 ca và AG01–AG10. | @AlexChu (gỡ vòng cũ) | Review |
| v1.0.8 | 2026-12-24 | 03:11 | Claude Code | Thêm AL01–AL12 cho vòng Agent mới và tiến trình trên Admin. Không đổi 66 ca và AG01–AG10. | @AlexChu (luồng) | Review |
| v1.0.7 | 2026-12-24 | 02:00 | Claude Code | Thêm AG01–AG10 cho luồng một lần cho phép. Không đổi mã, mức ưu tiên hay tiêu chí của 66 ca. | @AlexChu (luồng) | Review |
| v1.0.6 | 2026-12-24 | 01:04 | Claude Code | Ghi hai lỗi P6.6 (TC18 × TC23, UI07) và kết quả sau sửa. Không đổi mã ca, mức ưu tiên hay tiêu chí. | chờ coordinator (P6.3) | Review |
| v1.0.5 | 2026-12-24 | 00:15 | Claude Code | Ghi kết quả chạy cô lập trên gw-01. Không đổi mã ca, mức ưu tiên hay tiêu chí. | chờ coordinator (P6.3) | Review |
| v1.0.4 | 2026-12-23 | 22:24 | Claude Code | Cập nhật kết quả sau đợt sửa P6.5; ghi phạm vi bằng chứng coordinator cho TC61, TC63, TC65. Không đổi mã ca, mức ưu tiên hay tiêu chí. | chờ coordinator (P6.3) | Review |
| v1.0.3 | 2026-12-23 | 19:35 | Claude Code | Ghi nhận phê duyệt và phạm vi đã chạy cô lập. Không đổi mã ca, mức ưu tiên hay tiêu chí. | chờ coordinator (P6.3) | Review |
| v1.0.2 | 2026-12-23 | 18:07 | Claude Code | TC55, TC57: race giữ khóa, dấu chặn, khởi động lại, thu hồi trùng; TC35, TC45: chỉ Đọc lại bằng chứng và Ghi đối soát khi chưa xác minh triển khai. Không đổi mã ca hay mức ưu tiên. | chưa review lại | Draft |
| v1.0.1 | 2026-12-23 | 18:03 | Claude Code | Thêm biến thể vào các ca có sẵn (không thêm mã): điểm xen B1–B5, nhiều PR và PR dùng chung, CI, review, phân trang, rerun, cổng gửi và merge, làm lại có kiểm quyền; tên bước workflow; công cụ trình duyệt; mốc 191. | Codex (yêu cầu 2 điều chỉnh) | Draft |
| v1.0.0 | 2026-12-23 | 17:45 | Claude Code | Bản đầu: 66 ca TC01–TC66, nhóm giao diện, ô chọn, hồi quy, truy vết số đo. | Codex (có điểm cần sửa) | Draft |
