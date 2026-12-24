---
type: doc
title: "Tasks GĐ3 Microbig · P1–P7"
status: current
area: platform
created: 2026-12-23
owner: AlexChu
---

# Tasks GĐ3 Microbig · P1–P7

## Metadata

- **Master Doc**: [Master GĐ3 Microbig](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md)
- **Feature ID**: noissue
- **Branch Name**: `feature/noissue_microbig-delivery`
- **File Naming Convention**: `microbig-delivery-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-23 17:46
- **Last Updated**: 2026-12-24 13:20 (giờ Việt Nam)
- **Current Version**: v1.0.12
- **Author**: Claude Code (executor, harness AlexChu)
- **Status**: Owner AlexChu duyệt bộ P0, TG-35, khung câu và mặc định giữ đối soát lúc 18:11 ngày 23/12/2026 (giờ Việt Nam). P1–P5 đã viết mã trong nhánh; P6.5 đã sửa theo kết quả kiểm độc lập; P6.3 chờ coordinator xác nhận trên bản chốt; P7 chưa thuộc lượt này

## Cách đọc

- **Cỡ**: S (một module hoặc một màn nhỏ), M, L (nhiều module và test cô lập). Chưa ước lượng giờ vì chưa có số đo cho loại việc này.
- **Issue**: không có (`noissue`).
- Mốc ở đây là mốc tiến độ của Master, khác mức ưu tiên P0/P1 của ca kiểm.
- Mỗi mốc kết thúc ở trạng thái **chạy được với cờ tắt**: test của mốc đạt, `REG05` và kiểm chính sách đạt, trace trong Business DOCS khớp mã, minh chứng lưu ngoài Git. Đổi hành vi thì cập nhật Business DOCS trong cùng mốc.
- Sổ thu hồi, cổng phát, giữ chỗ và audit được viết **ngay từ thao tác ghi đầu tiên** (P2). P5 hoàn thiện màn hình và chạy ca an toàn.
- Mọi mốc P1–P6 chạy **offline**: bản giả, thư mục tạm, không cần quyền hay dữ liệu của máy đang chạy. Ba cổng phát hành `github_write`, `github_merge`, `telegram_send` giữ đóng.
- Ngay sau khi Owner duyệt đủ bộ, Claude Code thực thi P1–P6; Codex review độc lập và làm P7.

## Tổng quan mốc

| Mốc | Nội dung | Ca TC đóng tại mốc | Số ca | Ca khác |
|---|---|---|---|---|
| P1 | Theo dõi chỉ đọc | TC01–TC07, TC10 | 8 | REG05, REG08 |
| P2 | Duyệt bản vá, PR | TC09, TC11–TC21 | 12 | REG05 |
| P3 | CI, merge, triển khai | TC24–TC38 | 15 | |
| P4 | Phản hồi Telegram | TC08, TC22, TC23, TC39–TC54 | 19 | REG01, REG03 |
| P5 | Admin, an toàn, ô chọn | TC55–TC61, TC66 | 8 | UI01–UI08, SEL01–SEL17 |
| P6 | Test tổng, review, diễn tập | TC62–TC65 | 4 | REG01–REG08, SEL18, chạy lại cả 66 |
| P7 | Commit, push, PR Listener | không | 0 | |
| **Tổng** | | | **66** | |

## Trạng thái thực thi

| Mốc | Trạng thái ngày 23/12/2026 |
|---|---|
| P1–P4 | Đã viết mã; kiểm bằng bản giả trên Windows |
| P5 | Đã viết mã. TC61 chưa chạy vì cần Linux có systemd. P5.5: kiểm tài khoản và nhóm nằm trong `delivery-preflight`, không sửa `deploy/agentfleet_deploy.py` |
| P6 | P6.1, P6.2, P6.4, P6.5 làm trong phạm vi cô lập; ca chưa chạy hoặc mới đạt một phần được ghi riêng trong bằng chứng ngoài Git. P6.3 đã có các lượt kiểm của Codex, **chưa ký trên bản chốt** |
| P6.7 | Luồng một lần cho phép (Owner duyệt 24/12/2026): đã viết mã và kiểm bằng bản giả; chờ coordinator kiểm lại từ đầu trên bản này |
| P6.8 | Vòng Agent dùng lại runner GĐ2, kiểm website thật, tiến trình trên Admin, script cài và lùi: đã viết mã, kiểm bằng bản giả; chạy thử đạt một ticket trên máy chủ, không ghi ra ngoài (24/12/2026); chờ coordinator kiểm trên bản này |
| P6.9 | Gỡ vòng cũ của `review.py`, worker GĐ2 theo dự án cùng test và tài liệu; script giữ bản cũ để lùi: đã làm trong nhánh |
| P7 | Chưa làm, ngoài lượt này |

## P0 · Tài liệu

- [x] Master được Owner duyệt
- [x] Wireframe (16:36) và giao diện màu cùng hình mẫu ô chọn (17:28) được duyệt
- [x] Soạn Engineering, QA, Tasks
- [x] **Owner duyệt đủ bộ Product, Engineering, QA, Tasks** (cổng vào P1; 23/12/2026 18:11)

## P1 · Theo dõi chỉ đọc

**Bắt đầu khi**: cổng P0 đạt.

| ID | Việc | Tệp chính | Người làm | Cỡ |
|---|---|---|---|---|
| P1.1 | Ghi lại nền: **toàn bộ** test `listener`, checker, ảnh và yêu cầu của Admin hiện tại (dùng cho hồi quy); mốc 191 ca chọn lọc chỉ là đối chiếu thêm | test, Admin chạy cục bộ | Claude Code | S |
| P1.2 | Cờ `[delivery] enabled`, mặc định tắt | `config.py`, `config/listener.example.toml` | Claude Code | S |
| P1.3 | Ghi và đọc tệp an toàn, schema hợp đồng | `delivery_files.py` | Claude Code | M |
| P1.4 | CSDL, chính sách, activation, audit; `gate.lock`, sổ thu hồi, vector quyền | `delivery_store.py`, `delivery_gate.py` | Claude Code | M |
| P1.5 | Intake chỉ đọc; test so điều kiện với `review.SQL` | `delivery_intake.py` | Claude Code | M |
| P1.6 | Worker tick: nhận ticket, sinh `view/`; bật và tắt GĐ3 | `delivery_worker.py`, `delivery_flow.py`, `delivery_github.py` (chỉ đọc) | Claude Code | M |
| P1.7 | Admin đọc `view/`; khung 5 khu; lớp ô chọn dùng chung cho ô Khu vực | `delivery_admin.py`, `admin.py`, `admin_static/*` | Claude Code | L |

**Xong khi**: TC01–TC07, TC10 đạt; cờ tắt thì Admin và Listener như nền; 0 lời gọi ghi trong log bản giả.
**Đầu ra**: ticket mới hiện đúng bước, chỉ xem.
**Rủi ro**: intake đọc nhầm CSDL đang ghi; mở bằng `mode=ro`, lỗi thì bỏ lượt.
**Tắt và lùi**: cờ `false`; không chạy unit GĐ3.

## P2 · Duyệt bản vá, tạo hoặc liên kết PR

**Bắt đầu khi**: P1 xong. Quyền ghi `decisions/` trên máy chủ thật là preflight phát hành, không phải điều kiện của P2; P2 kiểm trên máy giả.

| ID | Việc | Tệp chính | Người làm | Cỡ |
|---|---|---|---|---|
| P2.1 | API lệnh: phiên, Origin, CSRF, xác thực lại, revision, mã lỗi | `admin.py`, `delivery_admin.py` | Claude Code | M |
| P2.2 | Hộp xác nhận chung | `admin_static/*` | Claude Code | M |
| P2.3 | Thu hồi từ Admin, thủ tục phát (claim), giữ chỗ, biên nhận, `unknown`, cổng `github_write`; test xen B1–B5 với tạo PR (merge ở P3, gửi ở P4) | `delivery_gate.py`, `delivery_admin.py`, `delivery_store.py`, `delivery_worker.py` | Claude Code | L |
| P2.4 | Duyệt, từ chối bản vá; yêu cầu làm lại có kiểm quyền (`.rework.json`, `rework_for`) | `delivery_flow.py`, `delivery_admin.py`, `tools/microbig_review/review.py` | Claude Code | M |
| P2.5 | Tạo PR: kiểm blob, áp bản vá, lọc nội dung, Git Data API | `delivery_github.py`, `delivery_worker.py` | Claude Code | L |
| P2.6 | Liên kết PR có sẵn; đối soát PR | như trên | Claude Code | M |

**Xong khi**: TC09, TC11–TC21 đạt trên GitHub giả; test `review.py` cũ và test báo cáo không đổi byte đạt.
**Đầu ra**: từ `review-ready` tới PR vào `main`.
**Rủi ro**: sửa `review.py` ảnh hưởng luồng cũ; chỉ thêm một nhánh, test trước khi sửa.
**Tắt và lùi**: tắt GĐ3; khôi phục `review.py` bản trước (bản cũ không đọc `.rework.json`); PR đã tạo giữ nguyên để Owner đóng tay.

## P3 · CI, merge, xác minh triển khai

**Bắt đầu khi**: P2 xong. Tên bước và đường dẫn workflow đã được xác minh, ghi ở [Engineering mục 2.3](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md#23-đã-xác-minh-và-chưa-được-chứng-minh).

| ID | Việc | Tệp chính | Người làm | Cỡ |
|---|---|---|---|---|
| P3.1 | Cổng CI, review, phân trang, gắn đúng PR và base; cổng `github_merge`; kiểm cha và tree sau merge; test xen B1–B5 với merge | `delivery_flow.py`, `delivery_github.py` | Claude Code | M |
| P3.2 | Merge tay, ủy quyền tự merge, `deploy_slot` | `delivery_worker.py` | Claude Code | M |
| P3.3 | Xác minh 5 bằng chứng theo từng PR, bản cuối của ticket, PR dùng chung; cảnh báo 5 và 35 phút | `delivery_flow.py` | Claude Code | M |
| P3.4 | Phát hiện merge ngoài Admin, rollback, bản mới hơn, đối soát | như trên | Claude Code | M |
| P3.5 | Khu PR & triển khai | `admin_static/*` | Claude Code | M |

**Xong khi**: TC24–TC38 đạt.
**Đầu ra**: ticket đạt "đã triển khai" chỉ khi đủ bằng chứng.
**Rủi ro**: workflow hoặc tên bước đổi; `main` không được bảo vệ. Cổng đóng, chuyển đối soát, không nới điều kiện. Đọc lại workflow trước khi bật thật.
**Tắt và lùi**: tắt tự merge hoặc GĐ3; không revert tự động; không chạy D1.

## P4 · Phản hồi Telegram

**Bắt đầu khi**: P3 xong. Owner duyệt [phương án TG-35 và câu mẫu](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md#67-phản-hồi) để đưa vào Business DOCS.

| ID | Việc | Tệp chính | Người làm | Cỡ |
|---|---|---|---|---|
| P4.1 | TG-35, cập nhật TG-17, checker lên TG-35, test checker, trace | Business DOCS, `scripts/` | Claude Code | M |
| P4.2 | Mẫu phản hồi, nháp, sửa nháp | `templates/delivery/replies.md`, `pyproject.toml`, `delivery_flow.py` | Claude Code | S |
| P4.3 | Tác vụ gửi (executor riêng), nhật ký, claim, kiểm tin gốc, topic, phiên bản trang; cổng `telegram_send`; test xen B1–B5 với gửi | `delivery_send.py` | Claude Code | L |
| P4.4 | Gắn vào `run()` ngoài `tasks`; lỗi không làm dừng Listener | `telegram_io.py` | Claude Code | S |
| P4.5 | Đủ nội dung, nhiều PR và nhiều ticket, tự gửi, Ops | `delivery_flow.py`, `delivery_worker.py` | Claude Code | M |
| P4.6 | Khu Phản hồi Telegram | `admin_static/*` | Claude Code | M |

**Xong khi**: TC08, TC22, TC23, TC39–TC54, REG01, REG03 đạt với Telethon giả.
**Đầu ra**: phản hồi đúng tin gốc, tối đa một lần.
**Rủi ro**: gửi trùng, sai nơi, hoặc ảnh hưởng phiên Telegram dùng chung; giữ chỗ, khóa chính theo ticket, không gửi lại, không thêm client. Gửi thật (kể cả tay) còn khóa cho tới khi topic và phiên được kiểm.
**Tắt và lùi**: tắt tự gửi hoặc GĐ3, dừng khẩn cấp; cờ `false` thì Listener không nạp tác vụ gửi.

## P5 · Admin, an toàn, audit, ô chọn

**Bắt đầu khi**: P4 xong.

| ID | Việc | Tệp chính | Người làm | Cỡ |
|---|---|---|---|---|
| P5.1 | Tổng quan, Cấu hình & lịch sử, công tắc, dừng và tiếp tục | `admin_static/*`, `delivery_admin.py` | Claude Code | L |
| P5.2 | Audit đầy đủ, trạng thái dữ liệu cũ, thiếu quyền | `delivery_store.py`, `delivery_worker.py` | Claude Code | M |
| P5.3 | Chuẩn ô chọn và combobox cho toàn Admin, sửa S1–S5 | `app.css`, `index.html`, `app.js` | Claude Code | L |
| P5.4 | Sửa câu cũ về "bộ chọn native cho model" của Code Repro trong [Engineering Key & cấu hình](../02-engineering/secret-ui-noissue_engineering_261127_v1.0.0.md) (Vòng K) | tài liệu đó | Claude Code | S |
| P5.5 | Unit, tmpfiles, drop-in, preflight chỉ đọc | `systemd/`, `deploy/agentfleet_deploy.py` | Claude Code | M |

**Xong khi**: TC55–TC61, TC66, UI01–UI08, SEL01–SEL17 đạt. TC61 chạy trên Linux cô lập.
**Đầu ra**: vận hành và dừng được từ Admin; ô chọn đồng nhất.
**Rủi ro**: CSS dùng chung làm lệch màn cũ; đổi theo từng nhóm trường, đo lại sau mỗi nhóm.
**Tắt và lùi**: phần ô chọn là thay đổi giao diện, không nằm sau cờ GĐ3. Để lùi riêng được, giữ trong commit riêng. Phần GĐ3 tắt bằng cờ.

## P6 · Test tổng, review độc lập, diễn tập phục hồi

**Bắt đầu khi**: P5 xong; mã không đổi trong lúc chạy.

| ID | Việc | Người làm | Cỡ |
|---|---|---|---|
| P6.1 | Chạy đủ 66 ca, UI, SEL, REG trên bản kiểm cố định; ghi kết quả và SHA | Claude Code | L |
| P6.2 | Tiêm lỗi và khởi động lại (TC62, TC63), luồng cũ (TC64) | Claude Code | M |
| P6.3 | Review độc lập trên diff, không dựa kết luận của executor | Codex | M |
| P6.4 | Diễn tập lùi và khôi phục (TC65) | Claude Code | M |
| P6.5 | Sửa lỗi, chạy lại ca bị ảnh hưởng | Claude Code | M |
| P6.7 | Luồng một lần cho phép: worker, `review.py`, Admin, giao diện, AG01–AG10, tài liệu | Claude Code | L |
| P6.8 | Vòng Agent GĐ2 và GĐ3 cho Microbig, kiểm website thật, tiến trình trên Admin, AL01–AL13, tài liệu | Claude Code | L |
| P6.9 | Gỡ vòng cũ sau khi chạy thử đạt, AL12, AL14 | Claude Code | M |

**Xong khi**: K1–K9 đạt; không còn lỗi P0, P1 mở.
**Đầu ra**: biên bản kết quả ngoài Git, test hồi quy trong repo.
**Rủi ro**: thiếu thiết bị thật; ghi rõ "chưa thử", không tính đạt.
**Tắt và lùi**: như trên.

## P7 · Commit, push, mở PR Listener

**Bắt đầu khi**: P6 đạt và có lệnh của Owner qua coordinator.

| ID | Việc | Người làm | Cỡ |
|---|---|---|---|
| P7.1 | Rà diff: không token, không đường dẫn máy, không dữ liệu thật | Codex | S |
| P7.2 | Commit, push, mở PR vào `main` | Codex | S |

**Xong khi**: PR mở. **Không merge, không deploy, không bật chạy thật** trong đợt này.
**Tắt và lùi**: đóng PR.

## Dependencies & Blockers

| Phụ thuộc hoặc chặn | Ảnh hưởng | Người gỡ | Trạng thái |
|---|---|---|---|
| Owner duyệt đủ bộ tài liệu | Chặn P1 | Owner | Đã duyệt 18:11 ngày 23/12/2026 |
| Câu phản hồi và TG-35 | Chặn P4 | Owner | Đã duyệt 18:11 ngày 23/12/2026 |
| Máy Linux cô lập có systemd | Chặn TC61 và bản đầy đủ của TC63 | Coordinator | Chưa xác nhận |
| Trình duyệt kiểm thử | Ca trình duyệt | Executor | Node Playwright 1.66 và Chromium 1254 chạy được trên Windows; không cần Playwright cho Python. Firefox, WebKit chưa xác nhận |
| Thiết bị iOS, Android thật | SEL18 | Owner | Chưa xác nhận |
| Token và quyền GitHub, đọc lại workflow và branch protection, quyền `decisions/` và drop-in máy chủ, kiểm topic và phiên Telegram | Chặn bật thật, không chặn P1–P7 | Owner | Ngoài đợt này |
| Gói nền trên gw-01 (24/12) có các nhánh #78–#86 và phần chưa có trong git, `main` không chứa. Dịch vụ Admin còn gắn đè `admin.py` và ba tệp giao diện từ thư mục riêng (log 23/12), nên gói nền không cho biết bốn tệp đó đang chạy bản nào: ghép thử GĐ3 với gói nền xung đột ở bốn tệp, ghép thử với phần gắn đè đang chạy không xung đột văn bản (chưa phải kiểm tích hợp) | **Chặn cài GĐ3** đến khi đối chiếu đúng namespace của dịch vụ đang chạy. Giữ cả phần gắn đè và gói nền; đưa mã đang chạy vào `main`, ghép GĐ3 lên, kiểm và review lại | Owner, coordinator | Trước P7 |
| PR, CI, triển khai và phản hồi thật | Chưa chứng minh trọn luồng GĐ3 Microbig | Owner bật GĐ3 trong Admin, rồi có ticket mới | Đã cài trên gw-01 ngày 24/12/2026, hai dịch vụ chạy dưới systemd; phần còn lại chờ ticket đầu tiên |
| Agent GĐ2, GĐ3 không thấy nguyên văn và liên kết trong tin gốc (thấy ở #43) | Hỏi lại điều khách đã gửi | Owner đã duyệt | Đã cài trên gw-01 lúc 13:09 ngày 24/12/2026; chờ ticket mới đầu tiên để thấy với model thật |
| Bản đang chạy trên gw-01 là bản ghép (`main`, nhánh này, mã có sẵn trên máy) và chưa nằm trong `main` | Lần cài sau từ `main` sẽ làm mất phần này | Owner cho phép mở PR | Chưa làm |
| Bộ test `listener` cần `agentfleet-common`; trên Windows mất khoảng 21 phút và có lỗi sẵn ở `test_process_lock` | So kết quả với nền | Executor | Đã biết |

## Related Documents

- [Master GĐ3 Microbig](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md)
- [Product GĐ3 Microbig](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md)
- [Design System Select và Combobox](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md)
- [Engineering GĐ3 Microbig](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md)
- [QA GĐ3 Microbig](../03-qa/microbig-delivery-noissue_qa_261223_v1.0.0.md)

## Changelog

| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---|---|---|---|---|---|---|
| v1.0.12 | 2026-12-24 | 13:20 | Claude Code | Đã cài phần Agent đọc tin gốc trên máy chủ. Không đổi phạm vi hay tiêu chí. | @AlexChu (“ok sửa”) | Review |
| v1.0.11 | 2026-12-24 | 13:15 | Claude Code | Đã viết phần Agent đọc tin gốc. Không đổi phạm vi hay tiêu chí. | @AlexChu (“ok sửa”) | Review |
| v1.0.10 | 2026-12-24 | 13:05 | Claude Code | Cổng ghi GitHub đã mở; thêm thiếu sót Agent không thấy tin gốc. Không đổi phạm vi hay tiêu chí. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.9 | 2026-12-24 | 12:55 | Claude Code | Đã cài trên máy chủ; cổng GitHub còn đóng, chờ token. Không đổi phạm vi hay tiêu chí. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.8 | 2026-12-24 | 10:19 | Claude Code | Chạy thử đạt một ticket trên máy chủ, không ghi ra ngoài; gỡ vòng cũ (P6.9). Không đổi phạm vi hay tiêu chí. | @AlexChu (gỡ vòng cũ) | Review |
| v1.0.7 | 2026-12-24 | 03:11 | Claude Code | Thêm P6.8 (vòng Agent và tiến trình trên Admin). P6.3 phải kiểm trên bản có P6.8. | @AlexChu (luồng) | Review |
| v1.0.6 | 2026-12-24 | 02:00 | Claude Code | Thêm P6.7 theo luồng Owner duyệt. P6.3 phải kiểm trên bản có P6.7. | @AlexChu (luồng) | Review |
| v1.0.5 | 2026-12-24 | 01:02 | Claude Code | Đính chính điểm chặn: Admin gắn đè bốn tệp, phải đối chiếu đúng namespace của dịch vụ. Không đổi mốc, scope hay ánh xạ ca. | chờ coordinator (P6.3) | Review |
| v1.0.4 | 2026-12-24 | 00:15 | Claude Code | Thêm điểm chặn: mã đang chạy trên máy chủ lệch `main`. Không đổi mốc hay ánh xạ ca. | chờ coordinator (P6.3) | Review |
| v1.0.3 | 2026-12-23 | 22:24 | Claude Code | Ghi trạng thái P6.3 và P6.5. Không đổi mốc hay ánh xạ ca. | chờ coordinator (P6.3) | Review |
| v1.0.2 | 2026-12-23 | 19:35 | Claude Code | Ghi nhận phê duyệt P0 và trạng thái thực thi. Không đổi mốc hay ánh xạ ca. | chờ coordinator (P6.3) | Review |
| v1.0.1 | 2026-12-23 | 18:03 | Claude Code | Thêm cổng quyền `delivery_gate.py` và ba cổng phát hành; bỏ chặn P2 bằng quyền máy thật và chặn P3 bằng tên bước; công cụ trình duyệt; phạm vi offline và vai trò thực thi. Ánh xạ 66 ca giữ nguyên. | chưa review lại | Draft |
| v1.0.0 | 2026-12-23 | 17:46 | Claude Code | Bản đầu: P1–P7, điều kiện, đầu ra, ánh xạ 66 ca, rủi ro và cách lùi. | Codex (có điểm cần sửa) | Draft |
