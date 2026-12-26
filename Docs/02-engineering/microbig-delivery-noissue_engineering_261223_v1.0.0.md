---
type: doc
title: "Engineering GĐ3 Microbig · Delivery worker, Admin, phản hồi Telegram và ô chọn"
status: current
area: platform
created: 2026-12-23
owner: AlexChu
---

# Engineering GĐ3 Microbig · Delivery worker, Admin, phản hồi Telegram và ô chọn

## Metadata

- **Feature ID**: noissue
- **Branch Name**: `feature/noissue_microbig-delivery`
- **File Naming Convention**: `microbig-delivery-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-23 17:43
- **Last Updated**: 2026-12-26 18:54 (giờ Việt Nam)
- **Current Version**: v1.0.33
- **Author**: Claude Code (executor, harness AlexChu)
- **Status**: Owner AlexChu duyệt bộ P0, TG-35, khung câu và mặc định giữ đối soát lúc 18:11 ngày 23/12/2026 (giờ Việt Nam). Mã đã viết theo tài liệu, chờ kiểm độc lập P6.3; đã cài trên máy chủ ngày 24/12/2026, cổng ghi GitHub mở từ 24/12/2026 12:57, cổng merge đóng
- **Mã nền**: `0a379aa3349ae90808e45d4f8d35c3171759a012`
- **Nguồn đã chốt**: [Master](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md), [Product](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md), [Design System Select và Combobox](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md)

## 1. Tóm tắt và ràng buộc

GĐ3 là phần **cộng thêm**: một tiến trình riêng nhận ticket đã có bản vá `review-ready`, đưa qua PR, CI, merge, xác minh triển khai và phản hồi. Stack giữ nguyên: Python 3.11+ (thư viện chuẩn), SQLite, systemd, Telethon đang chạy, JavaScript và CSS thuần dưới CSP `default-src 'self'`. Không thêm framework, không thêm dependency.

Ràng buộc không được vi phạm, mỗi dòng phải có ca kiểm trong [QA Doc](../03-qa/microbig-delivery-noissue_qa_261223_v1.0.0.md):

| Mã | Ràng buộc |
|---|---|
| R1 | Mặc định tắt ở mọi lớp: cờ cài đặt, công tắc **Bật GĐ3**, cổng ghi GitHub, cổng merge và cổng gửi Telegram |
| R2 | Khi cờ cài đặt tắt: không chạy thêm tiến trình, không tạo hay đọc dữ liệu GĐ3, không tác vụ Telegram, không gọi mạng; báo cáo Agent cũ giữ nguyên |
| R3 | Lỗi, treo, hàng đợi đầy, khởi động lại hay đổi tài khoản của GĐ3 không chặn GĐ1, GĐ2, Nexora |
| R4 | Luồng Agent hiện có (đề xuất, duyệt, thực thi, tải bản vá, chọn model) giữ nguyên hành vi |
| R5 | Không replay, không backfill, không chạy bù |
| R6 | Mỗi thao tác ghi ra ngoài: giữ chỗ trong giao dịch, phát một lần, lưu biên nhận; không tự thử lại |
| R7 | Token ghi GitHub của GĐ3 chỉ delivery worker đọc được |
| R8 | Delivery worker không gọi model AI. Model chỉ chạy trong vòng Agent ở mục 6.10 |
| R9 | Không sửa web Microbig, tài khoản, hạ tầng ngoài phạm vi; không tự chạy migration D1 |
| R10 | Lệnh thu hồi được chấp nhận thì mọi yêu cầu **chưa phát** bị chặn ngay, không đợi worker; bật lại không khôi phục quyền cũ |
| R11 | Thiếu, hỏng hoặc cũ dữ liệu quyền thì **đóng** (không ghi ra ngoài) |

## 2. Giải pháp so với mã hiện có

### 2.1 Hành vi hiện có

| Khu vực | Tệp và hàm | Hành vi GĐ3 dựa vào |
|---|---|---|
| Agent Microbig | `listener/tools/microbig_review/review.py`: `route`, `token`, `candidates(floor)`, `check_issue`, `ticket_digest`, `decision_for`, `handle_decision`, `make_patch`, `verify_patch` | Chỉ nhóm nguồn và repo Microbig, generation cố định, `start.json` giữ floor. Báo cáo `issue-{n}.json` và `issue-{n}.patch` trong `/var/lib/microbig-review` (0700, `tglistener`). `review-ready` có `main`, `patch_sha`, `changed`; chỉ sửa tệp đã có, không thêm hay xóa tệp |
| Service Agent | `microbig-review.service` và `.timer` (60 giây, oneshot, `User=tglistener`, khóa `flock`) | Không ghi GitHub, không gửi Telegram |
| Admin API | `listener/src/tg_triage/admin.py`: `_Sessions.context/reauthenticate`, `_Handler.do_POST`, `_agent_decision`, `_save_decision`, `_report`, `_decision_actions`, `_report_file` | Session, Origin trùng Host, `X-CSRF-Token`, xác thực lại, khóa tạm, quyết định bất biến theo `sha256` của báo cáo |
| Admin UI | `admin_static/app.js`: `request`, `renderReports`, `renderAgentReport`, `refreshAgentReports` (15 giây), `syncView`; `index.html` `#agent-dashboard` | `request()` không coi `reauth_failed` của `/api/agent-reports/` là hết phiên |
| Telegram | `telegram_io.py`: `run`, `make_client`, `make_group_notice_sender`, `_reply_target`, `_supervise_repro_effect`, `_in_thread` | Một phiên Telethon; task nào trong danh sách `tasks` kết thúc thì `run` dừng Listener |
| Route dự án | `project_router.py` `ProjectRouter`; `projects.py` `ProjectRegistry`, `project-routes.json` (0600) | Mỗi lần kích hoạt dự án tạo generation mới |
| Nguồn GĐ1 | `store.py` bảng `messages`, `cases`, `groups`; `followup_store.py` bảng `followup_roots`, `followup_jobs` | Liên kết tin gốc với issue bằng `followup_roots`; thời điểm ISO UTC; không lưu topic |
| Quy tắc kênh | `listener/rules/channels.md` | Nhóm nguồn chỉ nhận reaction |

### 2.2 Thay đổi cần làm

| Tệp | Loại | Nội dung |
|---|---|---|
| `src/tg_triage/delivery_files.py` | Mới | Ghi tệp nguyên tử, đọc an toàn, kiểm schema |
| `src/tg_triage/delivery_gate.py` | Mới | Khóa `gate.lock`, sổ thu hồi, vector quyền, thủ tục phát (mục 5.3); Admin, worker, tác vụ gửi và `review.py` dùng chung |
| `src/tg_triage/delivery_store.py` | Mới | SQLite của worker, giao dịch, phục hồi |
| `src/tg_triage/delivery_flow.py` | Mới | State machine, điều kiện từng cổng (hàm thuần) |
| `src/tg_triage/delivery_github.py` | Mới | Client GitHub giới hạn đường dẫn, kích thước, phân trang |
| `src/tg_triage/delivery_worker.py` | Mới | Một lượt `tick` |
| `src/tg_triage/delivery_intake.py` | Mới | Đọc báo cáo Agent, CSDL GĐ1, route; xuất `inbox/` |
| `src/tg_triage/delivery_send.py` | Mới | Tác vụ gửi trong Listener và nhật ký gửi riêng |
| `src/tg_triage/delivery_admin.py` | Mới | Đọc `view/`, ghi thu hồi và lệnh |
| `src/tg_triage/__main__.py` | Sửa | Lệnh con `delivery-worker`, `delivery-intake`, `delivery-preflight` |
| `src/tg_triage/config.py`, `config/listener.example.toml` | Sửa | `[delivery] enabled`, `telegram_send` (mặc định `false`), từ chối khóa lạ |
| `src/tg_triage/telegram_io.py` | Sửa nhỏ | Khởi tạo và hủy tác vụ gửi **ngoài** danh sách `tasks` |
| `src/tg_triage/admin.py` | Sửa | 4 đường `/api/delivery…` |
| `tools/microbig_review/review.py` | Sửa | Đóng đúng issue theo quyết định hủy của Owner (mục 6.10). Nhận quyết định làm lại có kiểm quyền (mục 6.4); giao việc cho vòng Agent và kiểm kết quả (mục 6.10). Vòng phân tích và sửa qua App Server đã gỡ |
| `project_gd2.py`, `tg-gd2-project@.service` | Gỡ | Worker GĐ2 cũ của Microbig, thay bằng `microbig-gd2.service` |
| `admin_static/index.html`, `app.js`, `app.css` | Sửa | 5 khu GĐ3, hộp xác nhận, chuẩn ô chọn toàn Admin |
| `templates/delivery/replies.md` | Mới | Khung phản hồi GĐ3; khai báo trong `pyproject.toml` |
| `systemd/tg-delivery-*.{service,timer,path}`, tmpfiles, drop-in | Mới | Mục 9 |
| Business DOCS, `scripts/check-telegram-triage-policy.py` và test của nó | Sửa | Mục 9.4 |

Module mới đặt **phẳng** trong `src/tg_triage/` vì bộ kiểm chính sách chỉ quét `src/tg_triage/*.py`. Khung phản hồi là tệp mới, không thêm vào `group-replies.md`, để không đổi fingerprint kế hoạch ticket GĐ1.

### 2.3 Đã xác minh và chưa được chứng minh

**Đã xác minh** (coordinator đọc GitHub chỉ đọc lúc 17:48–17:50 ngày 23/12/2026; executor đọc thêm tệp workflow tại cùng SHA):

- [`prototype.yml` tại `dafac6a`](https://github.com/PersonalProjectJob/microbig/blob/dafac6a429f8087673e1faf5fbafdac9ab78a117/.github/workflows/prototype.yml): workflow `Prototype CI and deploy` chạy cho `pull_request` và `push` vào `main`, không lọc đường dẫn; job `Verify prototype`.
- Tên bước chính xác: `Deploy the tested site and protected Admin to Pages` và `Verify deployed commit, public routes, media and Admin authentication`.
- [Run PR 51117491993](https://github.com/PersonalProjectJob/microbig/actions/runs/51117491993): thành công, hai bước trên `skipped`. [Run push 51119406758](https://github.com/PersonalProjectJob/microbig/actions/runs/51119406758): thành công, hai bước trên `success`. Cả hai attempt 1.
- Bước `Check current main and apply pending migrations to prototype only` của run push **thất bại nếu `main` đã tiến** khỏi SHA của run; hai bước triển khai và smoke chỉ chạy khi bước này đạt.
- Nhóm `concurrency` của run push theo ref, không hủy run đang chạy; GitHub chỉ giữ một run đang chờ, run mới hơn hủy run chờ cũ. Run PR cũ bị hủy khi head mới đến.
- `main` **không** bật branch protection; repo cho squash; nhánh mặc định `release/1.0.0`.

Vì `main` không được bảo vệ, GitHub không ép điều kiện nào: các cổng của GĐ3 là cổng duy nhất khi merge qua Admin, còn merge tay trên GitHub có thể vượt qua và chỉ được phát hiện sau.

**Chưa được chứng minh** (là điều kiện phát hành, không chặn viết và kiểm mã trên máy cô lập):

| Điều kiện | Khi nào kiểm | Nếu chưa đạt |
|---|---|---|
| Token GitHub riêng cho GĐ3 và quyền ở mục 9.3 | Trước khi mở cổng ghi | Cổng đóng |
| Workflow, tên bước, branch protection tại đỉnh `main` lúc đó còn đúng như trên | Ngay trước khi bật thật | Cổng đóng, rà lại |
| Admin trên máy chủ ghi được `decisions/`. Unit trong repo đặt `ProtectSystem=strict` và chưa khai `ReadWritePaths` cho thư mục này | Preflight phát hành. P2 kiểm trên máy giả | Không bật |
| Trả lời bằng `reply_to` rơi đúng topic trên nhóm thử được Owner cho phép; hành vi phiên và gửi lại nội bộ của Telethon | Trước khi đặt `telegram_send = true` | Không gửi, kể cả gửi tay |
| Phương án TG-35 và câu mẫu được Owner duyệt trong Business DOCS | P4 | Không gửi |

## 3. Kiến trúc

### 3.1 Tiến trình

| Tiến trình | Danh tính | Mạng | Đọc | Ghi |
|---|---|---|---|---|
| `tg-triage-delivery-intake` (oneshot, 60 giây) | `tglistener` | Không (`PrivateNetwork=yes`) | Trạng thái Agent, CSDL GĐ1 `mode=ro`, route | `inbox/` |
| `tg-triage-delivery` (oneshot, 60 giây và khi có lệnh) | `tgdelivery` (mới) | GitHub API, trang Pages | `inbox/`, `commands/`, `revoke/`, `receipts/` | `db/`, `view/`, `outbox/`, `claims/`, `policy/` |
| Admin (đang có) | `tglistener` | Như hiện nay, không thêm | `view/`, `inbox/`, `policy/`, `claims/`, `receipts/` | `revoke/`, `commands/`, `decisions/` của Agent |
| Listener, tác vụ gửi | `tglistener` | Phiên Telegram đang có, đọc phiên bản trang | `outbox/`, `revoke/`, `policy/`, route | `receipts/`, nhật ký gửi riêng |

```mermaid
flowchart LR
    R["Agent review-ready"] --> I["intake"]
    G["CSDL GĐ1, chỉ đọc"] --> I
    I -->|"inbox"| W["delivery worker"]
    A["Admin"] -->|"thu hồi"| L["sổ thu hồi, gate.lock"]
    A -->|"lệnh"| W
    L --> W
    L --> S["tác vụ gửi trong Listener"]
    W -->|"view"| A
    W <-->|"API"| H["GitHub, Pages"]
    W -->|"permit trong outbox"| S
    S -->|"claim, biên nhận"| W
    S --> T["Telegram"]
```

GĐ1, GĐ2 và Nexora không nằm trên đường nào ở trên. Worker không mở CSDL GĐ1.

### 3.2 Thư mục và quyền

Gốc `/var/lib/microbig-delivery`, nhóm mới `mbdelivery` cho `tgdelivery` và `tglistener`. Các unit cấp nhóm bằng `SupplementaryGroups=`; **không** thêm `tglistener` vào `/etc/group`, để tiến trình khác cùng uid không nhận nhóm. Tạo bằng tmpfiles, không dùng `StateDirectory`.

| Đường dẫn | Chủ, quyền | Ghi | Ghi chú |
|---|---|---|---|
| `gate.lock` | `root:mbdelivery` 0640 | không ai | Mọi bên mở chỉ đọc rồi `flock(LOCK_EX)` |
| `db/` | `tgdelivery` 0700 | worker | `delivery.sqlite3` 0600 |
| `inbox/` | `tglistener:mbdelivery` 2750 | intake | Tệp 0640 |
| `commands/` | `tglistener:mbdelivery` 2750 | Admin | Tệp 0640; Admin phải `fchmod` vì `UMask=0077` |
| `revoke/` | `tglistener:mbdelivery` 2750 | chỉ Admin | `ledger.json` và dấu chặn `pending/`: chỉ **thu hẹp** quyền |
| `policy/` | `tgdelivery:mbdelivery` 2750 | worker | `state.json`: nơi duy nhất **cấp** quyền |
| `view/`, `outbox/`, `claims/` | `tgdelivery:mbdelivery` 2750 | worker | |
| `fixes/` | `tgdelivery:mbdelivery` 2750 | worker | Yêu cầu sửa CI; `review.py` chỉ đọc (mục 6.9) |
| `receipts/` | `tglistener:mbdelivery` 2750 | Listener | Claim và kết quả gửi |

Ngoài gốc này: `/etc/tg-delivery/gates.toml` (`root:root` 0644) giữ cổng phát hành của worker.

Listener, Admin và Agent cùng chạy uid `tglistener`, nên quyền tệp không tách được chúng. Tách bằng mount namespace:

- `tg-triage.service`: `InaccessiblePaths=` cho `commands/`, `inbox/`, `db/`; `ReadWritePaths=` chỉ thêm `receipts/`.
- `tg-triage-admin.service`: `ReadWritePaths=` chỉ `commands/`, `revoke/` và `/var/lib/microbig-review/decisions` (Admin chạy `ProtectSystem=strict`, đúng chủ và quyền Unix vẫn không ghi được nếu thiếu dòng này); `SupplementaryGroups=mbdelivery`.
- `microbig-review.service`: drop-in thêm `SupplementaryGroups=mbdelivery`, chỉ đọc được `gate.lock`, `revoke/`, `policy/`, `fixes/`; các thư mục còn lại `InaccessiblePaths=`.
- `tg-gd2-*`: `InaccessiblePaths=/var/lib/microbig-delivery`.

Drop-in chỉ được cài cùng GĐ3 và đặt tiền tố `-`, để gỡ GĐ3 thì dịch vụ cũ khởi động như trước. Bên đọc kiểm owner đúng uid mong đợi, tệp thường, `nlink == 1`, không symlink, trong giới hạn kích thước (cùng cách `_report_file`), và quyền **không rộng hơn 0640** với tệp trao đổi (`gates.toml` không rộng hơn 0644 và phải cùng chủ thư mục; tệp token không rộng hơn 0640). Thiếu hay sai thì coi như không có. Ghi bằng tệp tạm, `fsync`, rồi `os.link` (lệnh, dấu chặn, claim, biên nhận: không ghi đè) hoặc `os.replace` (sổ thu hồi, state, view).

Bên ghi dọn tệp của mình sau 7 ngày, chỉ với mục đã có trong `history.json` hoặc đã kết thúc; `ledger.json` và dấu chặn chưa áp không bao giờ bị dọn. Chống trùng dựa vào CSDL và nhật ký gửi, không dựa vào việc tệp còn hay mất.

**Rủi ro còn lại**: tiến trình chiếm được Admin có thể giả lệnh duyệt. Đây cũng là mức tin cậy của quyết định Agent hiện nay. Lệnh giả vẫn phải qua mọi cổng ở worker.

## 4. Hợp đồng dữ liệu (Shared)

Mọi tệp là JSON UTF-8, có `schema: 1`, từ chối khóa lạ. Hai loại hash tách riêng: `source_sha` là hash **tin gốc đọc từ Telegram**, `draft_sha` là hash **văn bản phản hồi** sẽ gửi.

### 4.1 `inbox/issue-{n}.json` (intake ghi)

```json
{"schema":1,"number":0,"generation":"<hex32>","route":{"live":true,"group":-1,"ops_group":null},
 "issue_id":0,"ticket_digest":"<sha256>","gd1_created_at":"<ISO UTC>",
 "source":{"chat_id":-1,"message_id":0,"text":"<tối đa 2000 ký tự, chỉ để hiển thị>",
           "received_at":"<ISO UTC của tin gốc>"},
 "followups_open":0,
 "report":{"state":"review-ready","revision":"<sha256>","main":"<sha1>","patch_sha":"<sha256>",
           "changed":["src/..."],"title":"<đã lọc>","rework_command":null},
 "at":0}
```

Kèm `inbox/issue-{n}-{patch_sha}.patch` (tối đa 65.536 byte). Intake dùng cùng điều kiện liên kết như `review.SQL`, có test so hai bên trên cùng dữ liệu giả. Đọc `project-routes.json` để kiểm route nhưng **không xuất token**. Ticket `number <= start.json.floor` bị bỏ qua.

### 4.2 `revoke/ledger.json` (chỉ Admin ghi)

```json
{"schema":1,"ledger_id":"<hex32>","stop":0,"disable":0,"auto_merge_off":0,"auto_send_off":0,"ops_off":0,
 "tickets":{"905":{"ticket":0,"reply":0}},"applied":[],"at":0,"actor":"admin-ui.<hex12>"}
```

Mọi bộ đếm chỉ tăng. Không có giá trị "bật" trong tệp này. `ledger_id` sinh ngẫu nhiên khi tạo tệp. Sổ chưa có thì Admin tạo dưới `gate.lock` ở lệnh đầu tiên, kể cả lệnh bật. Sổ chỉ được đọc rồi sửa khi đang giữ `gate.lock`. `applied` giữ `marker_id` đã cộng vào sổ mà tệp dấu chặn chưa xóa.

Dấu chặn `revoke/pending/{marker_id}.json` (chỉ Admin ghi, tạo độc quyền), dùng khi không lấy được khóa:

```json
{"schema":1,"marker_id":"<uuid4 hex>","counter":"stop|disable|auto_merge_off|auto_send_off|ops_off|ticket|reply",
 "ticket":null,"command":{"command_id":"","action":"","ticket":null,"revision":0,"payload":{},"actor":"","at":0}}
```

### 4.3 `policy/state.json` (chỉ worker ghi)

```json
{"schema":1,"store_id":"<hex32>","ledger_id":"<hex32>","generation":"<hex32>",
 "enabled":false,"enabled_disable":0,"resumed_stop":0,
 "auto_merge":false,"auto_merge_off":0,"auto_send":false,"auto_send_off":0,"ops_alert":false,"ops_off":0}
```

Worker ghi nhớ trong CSDL hash của tệp nó vừa ghi. Tệp thiếu, hỏng hoặc khác bản đó (kể cả bản cũ được chép lại) nghĩa là trạng thái đã mất: GĐ3 **tự tắt**, ủy quyền đang chờ bị hủy, có cảnh báo `state_lost`; chỉ Owner bật lại mới chạy tiếp. Cài mới chưa có tệp thì không tính là mất.

Mỗi công tắc lưu **giá trị bộ đếm tại lúc Owner bật**. Hiệu lực được tính, không lưu:

- GĐ3 bật = `ledger_id` khớp và `enabled` và `enabled_disable == ledger.disable`.
- Đang dừng = `ledger.stop > resumed_stop`.
- Tự merge, tự gửi, cảnh báo Ops = GĐ3 bật, công tắc `true` và bộ đếm lưu bằng bộ đếm trong sổ.

### 4.4 `commands/{command_id}.json` (Admin ghi)

```json
{"schema":1,"command_id":"<sha256>","action":"approve_patch","ticket":0,"revision":0,"payload":{},
 "ledger":{"ledger_id":"","stop":0,"disable":0,"auto_merge_off":0,"auto_send_off":0,"ops_off":0,
           "tickets":{"0":{"ticket":0,"reply":0}}},
 "actor":"admin-ui.<hex12>","at":0,"store":"<store_id của view Admin đã đọc>"}
```

`ledger` là ảnh chụp sổ **tại lúc Admin chấp nhận lệnh**, sau khi đã áp phần thu hồi của chính lệnh đó; trình duyệt không gửi trường này. `command_id = sha256(store | action | ticket | revision | payload chuẩn hóa)`. Lệnh cấp quyền có `store` khác CSDL đang chạy bị từ chối `store_changed`, nên tệp lệnh còn lại sau khi mất CSDL không bật lại được gì, và lần bấm mới cùng `revision` không bị coi là lệnh cũ. Lệnh thu hẹp quyền vẫn được áp. Gửi lại đúng nội dung trả cùng `command_id` (nhấn đúp chỉ một yêu cầu). Worker xử lý xong lệnh nào, dù nhận hay từ chối, đều tăng `revision` của đối tượng.

### 4.5 `view/` (worker ghi)

- `overview.json`: `store_id`, `revocable{enabled,auto_merge,auto_send,ops_alert}` (số ticket đang giữ quyền mà tắt công tắc đó sẽ thu hồi), `policy{enabled,auto_merge,auto_send,ops_alert,stopped,revision}` (giá trị hiệu lực), `gates{github_write,github_merge}` (Admin tự thêm `telegram_send` từ cấu hình, vì worker không đọc `listener.toml`), `heartbeat_at`, `capabilities{github_read,github_write}`, `actions[]`, `alerts[]`, `tickets[]` rút gọn.
- `tickets/{n}.json`: `store_id` (Admin chỉ hiển thị và nhận lệnh khi khớp `overview.store_id`; tệp của CSDL đã mất vẫn nằm trên đĩa nhưng trả `404`), `state`, `revision`, `step` (1–7), `blocked[]` (mã lý do), `actions[]`, `pr[]`, `linked_tickets[]`, `proofs[5]` (`pass|fail|wait`), `release{final_sha,status,reason}`, `source`, `draft{revision,text,draft_sha,needs_description}`, `receipt`, `inflight[]`, `history[]`, `last_command{id,status,code}`.
- `history.json`: 200 dòng audit mới nhất.

Admin chỉ vẽ nút có trong `actions[]`. Worker vẫn kiểm lại toàn bộ điều kiện khi nhận lệnh.

### 4.6 `outbox/{id}.json` (permit), claim và biên nhận

```json
{"schema":1,"id":"<uuid4 hex>","kind":"send","ticket":0,"store_id":"","generation":"",
 "chat_id":-1,"message_id":0,"topic_id":null,"text":"","draft_revision":0,"draft_sha":"",
 "source_sha":"","final_sha":"<sha1>","origin":"owner","approval_id":0,"inbox_at":0,
 "vector":{"ledger_id":"","stop":0,"disable":0,"tickets":{"0":{"ticket":0,"reply":0}},
           "auto_merge_off":null,"auto_send_off":null,"ops_off":null},
 "created_at":0,"expires_at":0}
```

`kind` còn có `verify` (chỉ đọc tin gốc: không `text`, không `vector`) và `ops` (vector gồm `ops_off`). `expires_at = created_at + 60`.

```json
{"schema":1,"id":"<id outbox>","kind":"send","ticket":0,"at":0}
```

Tệp trên là `receipts/{id}.claim.json`. Kết quả ở `receipts/{id}.json`:

```json
{"schema":1,"id":"<id outbox>","status":"verified|sent|not_sent|unknown","code":"ok",
 "message_id":0,"topic_id":null,"source_sha":"","draft_sha":"","at":0}
```

`code` thuộc: `ok`, `expired`, `stopped`, `disabled`, `revoked`, `send_disabled`, `stale_intake`, `lock_busy`, `delayed`, `route_changed`, `version_changed`, `source_missing`, `source_changed`, `topic_changed`, `not_group`, `forbidden`, `flood_wait`, `duplicate`, `timeout`, `transport`, `reply_mismatch`.

Claim của worker cho thao tác GitHub ở `claims/{uuid4}.json`: `{schema, op_key, kind, tickets[], at}`. Khi đã biết chắc kết quả (`done` hoặc `not_sent`), worker ghi thêm `claims/{uuid4}.result.json`; claim chưa có tệp kết quả được Admin coi là đang ở ngoài máy.

## 5. BE: cơ sở dữ liệu, state machine, quyền

### 5.1 SQLite của worker

`journal_mode=WAL`, `synchronous=FULL`, `foreign_keys=ON`, `busy_timeout=2000`, giao dịch ghi bằng `BEGIN IMMEDIATE`. `PRAGMA user_version=1`; phiên bản lạ thì worker thoát, không tự sửa.

```sql
CREATE TABLE policy(id INTEGER PRIMARY KEY CHECK(id=1), store_id TEXT NOT NULL, ledger_id TEXT,
  enabled INTEGER NOT NULL DEFAULT 0, enabled_disable INTEGER NOT NULL DEFAULT 0,
  resumed_stop INTEGER NOT NULL DEFAULT 0,
  auto_merge INTEGER NOT NULL DEFAULT 0, auto_merge_off INTEGER NOT NULL DEFAULT 0,
  auto_send INTEGER NOT NULL DEFAULT 0, auto_send_off INTEGER NOT NULL DEFAULT 0,
  ops_alert INTEGER NOT NULL DEFAULT 0, ops_off INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  CHECK(enabled=1 OR (auto_merge=0 AND auto_send=0 AND ops_alert=0)));
CREATE TABLE activations(id INTEGER PRIMARY KEY, generation TEXT NOT NULL, floor INTEGER NOT NULL,
  enabled_at TEXT NOT NULL, disabled_at TEXT);
CREATE TABLE tickets(number INTEGER PRIMARY KEY, activation_id INTEGER NOT NULL REFERENCES activations,
  issue_id INTEGER NOT NULL UNIQUE, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
  topic_id INTEGER, source_sha TEXT, state TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0, reason TEXT,
  ticket_digest TEXT NOT NULL, report_revision TEXT, patch_sha TEXT, revision INTEGER NOT NULL DEFAULT 1,
  auto_merge_grant TEXT, auto_send_grant TEXT,   -- vector JSON, NULL nếu không được cấp
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(chat_id,message_id));
CREATE TABLE approvals(id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES tickets,
  kind TEXT NOT NULL CHECK(kind IN('patch','merge','reply','execute')), pr INTEGER, head_sha TEXT, base_sha TEXT,
  draft_revision INTEGER, binding_sha TEXT NOT NULL, vector TEXT NOT NULL, command_id TEXT NOT NULL,
  actor TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('active','used','void')), at TEXT NOT NULL);
CREATE TABLE prs(number INTEGER PRIMARY KEY, head_sha TEXT NOT NULL, base_sha TEXT NOT NULL,
  branch TEXT NOT NULL, state TEXT NOT NULL, created_by_gd3 INTEGER NOT NULL,
  auto_eligible INTEGER NOT NULL DEFAULT 0, merge_sha TEXT, merge_parent TEXT, base_ok INTEGER,
  merged_at TEXT, checked_at TEXT);
CREATE TABLE ticket_prs(ticket INTEGER NOT NULL REFERENCES tickets, pr INTEGER NOT NULL REFERENCES prs,
  head_sha TEXT NOT NULL, scope TEXT NOT NULL,   -- tệp của bản vá đã duyệt
  PRIMARY KEY(ticket,pr));
CREATE TABLE operations(op_key TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN('create_ref','create_pr','merge','update_ref')),
  ticket INTEGER, pr INTEGER, payload_sha TEXT NOT NULL, vector TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('reserved','done','not_sent','unknown','reconciled')),
  reserved_at TEXT NOT NULL, finished_at TEXT, result TEXT);
CREATE TABLE deploy_slot(id INTEGER PRIMARY KEY CHECK(id=1), pr INTEGER, merge_sha TEXT, taken_at TEXT);
CREATE TABLE deployments(merge_sha TEXT PRIMARY KEY, pr INTEGER NOT NULL, run_id INTEGER,
  attempt INTEGER, job_ok INTEGER, pages_ok INTEGER, smoke_ok INTEGER, version TEXT,
  status TEXT NOT NULL CHECK(status IN('waiting','verified','unverified','superseded')),
  verified_at TEXT);   -- ghi một lần lúc đủ bằng chứng, không xóa khi trang tiến tiếp
CREATE TABLE releases(ticket INTEGER PRIMARY KEY REFERENCES tickets, final_sha TEXT,
  status TEXT NOT NULL CHECK(status IN('waiting','ready','hold')), reason TEXT, checked_at TEXT NOT NULL);
CREATE TABLE drafts(ticket INTEGER NOT NULL REFERENCES tickets, revision INTEGER NOT NULL,
  text TEXT NOT NULL, draft_sha TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN('template','owner','agent')),
  reply_seq INTEGER NOT NULL, at TEXT NOT NULL, PRIMARY KEY(ticket,revision));
CREATE TABLE sends(ticket INTEGER PRIMARY KEY REFERENCES tickets, outbox_id TEXT NOT NULL UNIQUE,
  draft_revision INTEGER NOT NULL, draft_sha TEXT NOT NULL, source_sha TEXT NOT NULL,
  final_sha TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN('owner','auto')),
  status TEXT NOT NULL CHECK(status IN('permitted','sent','not_sent','unknown')),
  message_id INTEGER, at TEXT NOT NULL);
CREATE TABLE fixes(request_id TEXT PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES tickets,
  permit INTEGER NOT NULL, pr INTEGER NOT NULL, head TEXT NOT NULL, new_head TEXT,
  status TEXT NOT NULL CHECK(status IN('requested','sending','applied','failed','void')), code TEXT,
  at TEXT NOT NULL, UNIQUE(ticket,pr,head));   -- mỗi head lỗi chỉ xin Agent sửa một lần
CREATE TABLE commands(command_id TEXT PRIMARY KEY, action TEXT NOT NULL, ticket INTEGER,
  status TEXT NOT NULL CHECK(status IN('accepted','rejected')), code TEXT, actor TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE alerts(alert_key TEXT PRIMARY KEY, ticket INTEGER, kind TEXT NOT NULL,
  first_at TEXT NOT NULL, cleared_at TEXT);
CREATE TABLE audit(id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  ticket INTEGER, pr INTEGER, before TEXT, after TEXT, detail TEXT);
```

`sends` có khóa chính theo ticket: mỗi ticket tối đa **một** phản hồi hoàn thành; chỉ dòng `not_sent` được thay bằng permit mới. `audit` chỉ thêm (trigger chặn `UPDATE`, `DELETE`). `detail` không chứa token, mật khẩu hay nội dung tin.

Nhật ký gửi của Listener (`/var/lib/agentfleet/tg/delivery-send.sqlite3`, 0600, tạo khi cờ bật):

```sql
CREATE TABLE sends(generation TEXT NOT NULL, ticket INTEGER NOT NULL, outbox_id TEXT NOT NULL UNIQUE,
  draft_sha TEXT NOT NULL, source_sha TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('reserved','sent','not_sent','unknown')),
  message_id INTEGER, at TEXT NOT NULL, PRIMARY KEY(generation,ticket));
CREATE TABLE ops(outbox_id TEXT PRIMARY KEY, status TEXT NOT NULL, at TEXT NOT NULL);
```

Dòng `not_sent` cho phép một `outbox_id` mới của cùng ticket thay thế. `reserved`, `sent`, `unknown` thì không.

### 5.2 Trạng thái ticket

Nhãn và nút theo [Product mục 5.4](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md#54-trạng-thái-ticket-và-thao-tác).

| `state` | Nhãn Product | Lệnh cho phép | Sang |
|---|---|---|---|
| `tracking` | Theo trạng thái Agent (GĐ1, GĐ2, Đề xuất) | `execute` (qua nút Duyệt và thực thi, mục 6.9), `stop_ticket` | `patch_pending` khi `review-ready` |
| `patch_pending` | Chờ duyệt bản vá | `approve_patch`, `rework`, `reject_patch` | `pr_pending`, `tracking`, `rejected` |
| `pr_pending` | Chưa có PR | `create_pr`, `link_pr` | `pr_creating`, `ci_wait` |
| `pr_creating` | Đang chờ hệ thống | không | `ci_wait`, `pr_unknown`, `approval_void` |
| `pr_unknown` | Chưa rõ kết quả tạo PR | `recheck`, `reconcile`, `link_pr` | `ci_wait`, `pr_pending` |
| `ci_wait` | PR đang chờ CI | `recheck`, `stop_ticket` | `merge_wait`, `merge_queued`, `pr_blocked` |
| `pr_blocked` | PR bị chặn; `reason=agent_fixing` là Agent đang sửa lỗi CI | `recheck`, `rework`, `reconcile`, `stop_ticket` | `ci_wait`, `tracking` |
| `approval_void` | Phê duyệt đã hủy | `approve_head`, `rework` | `ci_wait`, `tracking` |
| `merge_wait` | Chờ merge thủ công | `merge`, `stop_ticket` | `merge_queued` |
| `merge_queued` | Xếp hàng merge | `stop_ticket` | `merging`, `merge_wait` |
| `merging`, `merge_unknown` | Đã gọi merge, chưa có biên nhận | `recheck`, `reconcile` | `deploy_wait`, `merge_hold` |
| `merge_hold` | Đối soát: chưa merge | `recheck`, `stop_ticket` | `deploy_wait` khi thấy đã merge; `ci_wait` khi head mới |
| `deploy_wait` | Chờ triển khai | `recheck`, `stop_ticket` | `content_wait`, `reply_wait`, `deploy_unverified` |
| `deploy_unverified` | Chưa xác minh triển khai | `recheck`, `reconcile` | `deploy_wait` (chỉ khi đọc lại đủ bằng chứng) |
| `content_wait` | Chờ đủ nội dung | `link_pr`, `stop_ticket` | `reply_wait`, `deploy_unverified` |
| `reply_wait` | Chờ duyệt phản hồi | `approve_send`, `edit_draft`, `skip`, `self_replied`, `stop_ticket` | `reply_queued`, `deploy_unverified` |
| `reply_queued` | Xếp hàng gửi | `edit_draft`, `stop_ticket` | `replied`, `reply_unknown`, `reply_held`, `reply_wait`, `deploy_unverified` |
| `reply_held` | Giữ: chưa xác minh tin gốc | `verify_source`, `self_replied`, `skip` | `reply_wait` |
| `reply_unknown` | Gửi chưa rõ kết quả | `reconcile` | `replied`, `reply_hold_final` |
| `reply_hold_final` | Giữ sau đối soát gửi | `self_replied`, `skip` | `self_replied`, `skipped` |
| `replied`, `self_replied`, `skipped`, `rejected` | Kết thúc | không | |

`link_pr` còn dùng được trong "Thao tác khác" từ `ci_wait` đến `reply_wait` để liên kết thêm PR khi chưa gửi phản hồi. `edit_draft` được phép từ sau khi duyệt bản vá (khu Phản hồi Telegram). `approve_send` chỉ có khi nháp đã có mô tả của ticket. `paused=1` là "Đang dừng (theo ticket)": chỉ còn `resume_ticket`. Cảnh báo "chưa thấy run" (5 phút) và "chạy quá lâu" (35 phút) là dòng trong `alerts`, không đổi `state`.

Bản mới hơn, rollback và revert (Product mục 13 giao Engineering nêu cách hiển thị) dùng đúng trạng thái "Chưa xác minh triển khai" của [Product 5.4](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md#54-trạng-thái-ticket-và-thao-tác) kèm lý do: giữ để đối soát, không gửi, chỉ có **Đọc lại bằng chứng** (`recheck`) và **Ghi đối soát** (`reconcile`). "Đã tự trả lời" và "Bỏ qua" chỉ có ở các trạng thái phản hồi Telegram như Product 5.4, 5.5. Ticket chờ lượt merge hiện nút mờ kèm "đang có bản khác triển khai".

`reply_hold_final` là quyết định Q2: đối soát "Không thấy" không mở lại đường gửi. Không lệnh nào chuyển ticket thành "đã triển khai" bằng tay.

### 5.3 Quyền, thu hồi và phát lệnh

**Ba giai đoạn** của một thao tác ghi:

| Giai đoạn | Nghĩa | Thu hồi |
|---|---|---|
| Lệnh mới | Admin đã chấp nhận, worker chưa lập permit hay giữ chỗ | Chặn được |
| Giữ chỗ | Permit đã nằm trong `outbox/`, hoặc worker đã kiểm xong nhưng chưa claim | Chặn được |
| **Đã phát** | Claim đã ghi dưới `gate.lock` | Không gọi về được; chỉ đọc kết quả và đối soát |

**Điểm đồng bộ** giữa Admin, worker, tác vụ gửi và `review.py` là một khóa duy nhất `gate.lock`. Thu hồi và claim đều làm dưới khóa đó, nên hoặc thu hồi ghi trước (claim bị từ chối), hoặc claim ghi trước (Admin thấy và báo "đã phát"). Khi Admin không lấy được khóa thì chặn bằng **dấu chặn** và chưa coi là đã thu hồi. Khóa chỉ bao các thao tác đọc ghi tệp và CSDL cục bộ, **không bao giờ** giữ khi gọi mạng.

**Lệnh thu hẹp quyền** và bộ đếm tương ứng (tăng dưới `gate.lock` trước khi trả `202`; chưa lấy được khóa thì đặt dấu chặn cùng phạm vi):

| Lệnh | Bộ đếm | Thu hồi được gì |
|---|---|---|
| `emergency_stop` | `stop` | Mọi thao tác ghi của mọi ticket, cả Ops |
| `set_policy enabled=false` | `disable` | Mọi thao tác ghi |
| `set_policy auto_merge=false` | `auto_merge_off` | Chỉ merge **tự động** |
| `set_policy auto_send=false` | `auto_send_off` | Chỉ gửi **tự động**; gửi Owner đã duyệt tay vẫn còn |
| `set_policy ops_alert=false` | `ops_off` | Chỉ cảnh báo Ops |
| `stop_ticket`, `reject_patch`, `rework`, `skip`, `self_replied` | `tickets[n].ticket` | Mọi thao tác ghi của riêng ticket đó |
| `edit_draft`, `link_pr` | `tickets[n].reply` | Permit gửi theo nháp cũ |

Lệnh cấp quyền (bật, duyệt, merge, tiếp tục) **không** ghi vào sổ; chỉ worker cấp, qua `state.json` và CSDL.

**Vector của permit** là giá trị các bộ đếm tại lúc quyền được cấp, không phải lúc thực thi:

| Loại | Thành phần |
|---|---|
| `create_ref`, `create_pr` | `ledger_id`, `stop`, `disable`, `ticket[n]` |
| merge tay | `ledger_id`, `stop`, `disable`, `ticket[n]` của **mọi** ticket liên kết |
| merge tự | như merge tay, thêm `auto_merge_off` |
| gửi tay | `ledger_id`, `stop`, `disable`, `ticket[n]`, `reply[n]` |
| gửi tự | như gửi tay, thêm `auto_send_off` |
| Ops | `ledger_id`, `stop`, `disable`, `ops_off` |

Quyền tay lấy vector từ `commands.ledger` (ảnh lúc Admin chấp nhận). Quyền tự lấy lúc ticket được nhận, chỉ khi GĐ3 đang hiệu lực và không dừng; bộ đếm công tắc lấy từ `state.json`. `reply` của permit là `drafts.reply_seq` của đúng bản nháp được dùng. Vì bộ đếm chỉ tăng, tiếp tục hoặc bật lại không làm quyền cũ sống lại: ticket đã từng bị dừng, làm lại hoặc bị dừng khẩn cấp thì mất ủy quyền tự và đi tiếp bằng tay.

**Thủ tục thu hồi (Admin)**:

```text
kiểm phiên, Origin, CSRF, xác thực lại, schema, lệnh hợp trạng thái (dừng khẩn cấp không cần view mới)
khóa trong tiến trình Admin, rồi thử gate.lock tối đa 2 giây

có khóa:
  đọc ledger; thiếu hoặc hỏng -> tạo ledger mới với ledger_id mới (mọi quyền cũ mất hiệu lực)
  áp mọi dấu chặn đang chờ
  tăng bộ đếm của lệnh này; ghi tệp tạm, fsync, os.replace (ghi lỗi -> sang nhánh không có khóa)
  liệt kê claim chưa có kết quả trong phạm vi -> inflight[]
  ghi commands/; nhả khóa; trả 202 {command_id, revocation: "confirmed", inflight}

không có khóa (không đọc-sửa-ghi ledger):
  tạo revoke/pending/{marker_id}.json bằng os.link; fsync tệp và thư mục
  liệt kê claim chưa có kết quả đang thấy được -> inflight[] (có thể chưa đủ)
  trả 202 {command_id, revocation: "pending", inflight}: CHƯA xác nhận thu hồi

không tạo được dấu chặn:
  trả 503 revoke_failed: không xác nhận được việc thu hồi, không cam kết đã dừng
```

**Áp dấu chặn** (chỉ khi đang giữ `gate.lock`, từng dấu):

1. `marker_id` chưa có trong `ledger.applied` thì tăng bộ đếm đúng phạm vi, thêm `marker_id`, ghi sổ một lần bằng `os.replace` và `fsync`. Có rồi thì không tăng nữa.
2. Ghi `commands/{command_id}.json` từ nội dung trong dấu, với ảnh sổ mới (`rework` thì ghi thêm `.rework.json`). Tệp đã có thì giữ.
3. Chỉ sau đó mới xóa dấu chặn; lần ghi sổ sau bỏ khỏi `applied` các dấu không còn tệp.

Admin áp dấu khi khởi động, đầu mỗi lệnh có khóa, và thử lại mỗi giây khi còn dấu. Lệnh **cấp quyền** (bật, duyệt, merge, tiếp tục) luôn lấy khóa và áp hết dấu trước khi chụp sổ; không được thì trả `503 unavailable`. Hai thu hồi trùng nhau tạo hai dấu, mỗi dấu áp đúng một lần; bộ đếm chỉ tăng và mọi dấu được áp trước lần cấp quyền kế tiếp, nên không hồi sinh quyền cũ và không chạm quyền ngoài phạm vi.

**Dấu chặn liên quan** là dấu có bộ đếm và ticket nằm trong vector của thao tác (bảng trên): `stop`, `disable` chặn mọi thao tác; `auto_merge_off`, `auto_send_off` chỉ chặn loại tự động; `ticket`, `reply` chỉ chặn ticket đó. Dấu hỏng hoặc thư mục `pending/` không đọc được thì chặn tất cả. Khi còn dấu liên quan, worker không lập permit, không cấp ủy quyền tự và không giữ chỗ trong phạm vi đó. Yêu cầu trong phạm vi đã claim mà chưa có kết quả được coi là **đã hoặc có thể đã phát**: không gọi lại; có biên nhận thì ghi theo biên nhận, không có thì thành `unknown` và đi đối soát theo trạng thái sẵn có (`pr_unknown`, `merge_unknown`, `reply_unknown`).

**Thủ tục phát (worker cho GitHub, tác vụ gửi cho Telegram)**:

```text
đọc dữ liệu mạng cần kiểm, ngoài khóa, không quá 10 giây tuổi
có dấu chặn liên quan -> bỏ lượt, không phát
lấy gate.lock (không chờ quá 2 giây; không được thì bỏ lượt)
  đọc ledger, state.json, cổng phát hành, đọc lại dấu chặn liên quan (có thì không claim)
  kiểm: tệp hợp lệ; ledger_id khớp state và permit; từng bộ đếm trong vector bằng ledger;
        GĐ3 hiệu lực; không dừng; permit còn đúng hash và chưa hết hạn; chưa có claim hay dòng giữ chỗ
  ghi giữ chỗ vào SQLite của bên phát và tệp claim; fsync
nhả khóa
nếu quá 5 giây từ lúc claim mà chưa gọi -> không gọi, ghi not_sent (delayed)
(trong khóa, tại chính lúc claim) đọc lại: cổng phát hành đúng loại; route còn live, đúng generation; dữ liệu intake của từng ticket còn mới, đúng generation, đúng issue, báo cáo chưa bị thay
(sau lời đọc mạng cuối) tác vụ gửi đọc lại route; worker đọc lại run qua `GET /actions/runs/{id}` và issue của từng ticket liên kết
đọc dấu chặn lần cuối ngay trước lời gọi; có dấu liên quan -> không gọi, ghi not_sent (revoked)
gọi ra ngoài đúng một lần; ghi biên nhận
```

Worker lập permit gửi (ghi vào `outbox/`) cũng dưới `gate.lock` sau khi xử lý hết `commands/`. Với GitHub, giữ chỗ và claim là một bước: `BEGIN IMMEDIATE` bên trong `gate.lock`.

- `op_key`: `create_ref:{ticket}:{patch_sha}`, `create_pr:{ticket}:{patch_sha}`, `merge:{pr}:{head_sha}`. Một PR cho nhiều ticket chỉ có một `merge`.
- `not_sent` chỉ dùng khi chắc chắn yêu cầu chưa được nhận (chưa gọi, hoặc HTTP 401, 403, 404, 405, 409, 422). Timeout, lỗi mạng sau khi mở kết nối, 5xx là `unknown`.
- Khởi động: `reserved` còn lại, và claim chưa có kết quả, đổi thành `unknown`. `unknown` chỉ được **đọc** để tìm kết quả; thấy thì `done`. Dòng `not_sent` chỉ được giữ chỗ lại khi Owner ra lệnh mới.
- Worker một thể hiện: `flock` trên `db/lock`. Lỗi của một ticket được bắt riêng, không chặn ticket khác.

**Đóng khi không chắc (fail closed)**:

| Tình huống | Kết quả |
|---|---|
| `ledger.json` thiếu, hỏng, sai chủ, schema lạ | Không claim nào được ghi |
| `ledger_id` khác `state.json` (sổ bị tạo lại) | GĐ3 coi như tắt; Owner phải bật lại |
| `state.json` thiếu, hỏng hoặc bị thay bằng bản cũ | GĐ3 tự tắt, ủy quyền chờ bị hủy, cảnh báo `state_lost`; bật lại mới chạy tiếp |
| CSDL worker mất (`store_id` mới) | GĐ3 khởi tạo ở trạng thái tắt, cảnh báo `store_lost`; lệnh, permit, yêu cầu làm lại và view ticket của CSDL cũ đều vô hiệu; nhật ký gửi vẫn chặn gửi lại; dừng khẩn cấp trong sổ còn nguyên |
| Route, intake hoặc báo cáo của một ticket thiếu, quá 180 giây, lệch generation hay đã đổi | Không tạo ref, PR, merge hay permit cho ticket đó |
| `gates.toml` hoặc cờ `telegram_send` thiếu, hỏng | Cổng đóng |
| `inbox` cũ hơn 180 giây | Worker không lập permit; tác vụ gửi từ chối `stale_intake` |
| Không lấy được `gate.lock` | Bỏ lượt |
| Còn dấu chặn liên quan chưa áp, dấu hỏng, hoặc `pending/` không đọc được | Không lập permit, không claim, không gọi |
| Dừng rồi khởi động lại | `stop > resumed_stop` còn nguyên trên đĩa, vẫn dừng |

Sổ thu hồi **không** được khôi phục từ bản sao lưu; mất thì để hệ thống tạo sổ mới.

## 6. BE: từng luồng

### 6.1 Bật, tắt, dừng

| Lệnh | Admin làm ngay | Worker làm sau |
|---|---|---|
| Bật GĐ3 | Ghi lệnh kèm ảnh sổ | Kiểm preflight đọc; đọc số issue mới nhất làm `floor`; thêm `activations`; lưu `ledger_id`, `enabled_disable`. `ledger_id` khác lần trước thì đặt `resumed_stop = 0` và tắt 3 công tắc con, để lần dừng trên sổ mới vẫn có hiệu lực. Đọc lỗi thì từ chối |
| Tắt GĐ3 | Tăng `disable` | Đóng activation, tắt 3 công tắc con, `void` ủy quyền chờ, gỡ permit chưa claim |
| Bật tự merge, tự gửi, Ops | Ghi lệnh kèm ảnh sổ | Lưu bộ đếm tại lúc Owner bật |
| Tắt tự merge, tự gửi, Ops | Tăng bộ đếm tương ứng | Xóa ủy quyền tự cùng loại, đưa ticket đang xếp hàng về chờ tay. Loại còn lại không đổi |
| Dừng khẩn cấp | Tăng `stop` (chạy được cả khi worker chết hoặc view cũ) | `void` quyền chờ; công tắc giữ nguyên cho ticket nhận sau |
| Tiếp tục | Ghi lệnh kèm ảnh sổ | Ghi `resumed_stop` bằng **giá trị trong ảnh**; có lần dừng mới hơn thì vẫn dừng |

"Tăng" ở cột Admin làm ngay theo thủ tục mục 5.3: chưa lấy được khóa thì đặt dấu chặn cùng phạm vi và báo chưa xác nhận thu hồi.

Ủy quyền tự động cấp **một lần lúc ticket được nhận**. Bật công tắc sau không cấp cho ticket cũ. Ticket đủ điều kiện nhận khi: GĐ3 hiệu lực, không dừng, route live đúng generation của activation, `number > floor`, và **cả** `gd1_created_at` **lẫn** thời điểm nhận tin gốc (`source.received_at`) đều nằm trong khoảng bật. Thiếu hay sai định dạng thì không nhận. Đổi generation thì chặn mọi ghi của ticket generation cũ.

### 6.2 Duyệt bản vá

`approve_patch` gửi `{report_revision, patch_sha, main}`. Worker so với `inbox/`, đọc lại issue (`ticket_digest` không đổi, còn mở, không `needs-human`), rồi ghi `approvals(patch, sha256(report_revision|patch_sha|main|ticket_digest))`. Quyết định duyệt đề xuất chỉ thay lần duyệt này khi mang quyền `execute` (mục 6.9).

Sau khi duyệt: báo cáo `review-ready` mới thay bản đã duyệt thì ticket chưa merge quay về `patch_pending` (`report_changed`), mọi quyền cũ bị hủy. Issue bị đóng hoặc gắn `needs-human` thì chặn tạo PR và merge. Nội dung issue đổi thì chặn **tự** merge; Owner vẫn merge tay được. PR đã merge không bị kéo lại.

### 6.3 Tạo hoặc liên kết PR

Tạo (`create_pr`):

1. Đọc `GET /git/ref/heads/main` và tree. Blob hiện tại của từng tệp trong `changed` phải bằng blob tại `report.main`; khác thì `approval_void`, yêu cầu làm lại.
2. Từ chối đường dẫn ngoài `changed`, tệp bị `is_denied`, thư mục bắt đầu bằng dấu chấm (kể cả `.github/`), nội dung `contains_secret`.
3. Áp bản vá trên thư mục tạm bằng `git apply` với môi trường cô lập như `verify_patch`; đọc kết quả.
4. `POST /git/blobs`, `POST /git/trees` (`base_tree`), `POST /git/commits` (cha là đỉnh `main`). Ba bước này chưa đổi ref. Vẫn là ghi: cần cổng `github_write` và kiểm quyền trước khi gọi.
5. Claim `create_ref`, `POST /git/refs` cho `refs/heads/microbig-delivery/{n}-{patch_sha[:8]}`. Ref đã có mà khác commit thì dừng và báo.
6. Claim `create_pr`, `POST /pulls` với `base=main`. Tiêu đề `Microbig: thay đổi cho #{n}`; thân gồm `Refs #{n}` (không dùng từ khóa đóng issue), danh sách tệp, SHA256 bản vá. Không đưa tiêu đề ticket, tin Telegram hay đường dẫn máy.

PR do GĐ3 tạo cho một ticket, head đúng bằng commit GĐ3 ghi, có `auto_eligible=1`.

**Kết quả `POST /pulls` chưa rõ**: đọc **mọi trang** `GET /pulls?state=all&base=main&head={owner}:{nhánh}`. PR đã có trong CSDL vẫn được tính; chỉ bỏ qua PR đã ghi trước khi gửi yêu cầu **và** không còn mở (số của chúng lưu trong `payload.before` lúc giữ chỗ). Đúng một PR có head bằng commit đã ghi và chưa gắn với ticket nào thì tự liên kết. Không còn ứng viên nào (sau khi đã đọc hết) thì mới được coi là không thấy. Nhiều ứng viên, chỉ có PR khác head, hoặc có ứng viên đã nằm trong CSDL (ví dụ Owner đã liên kết cho ticket khác): không đổi gì đã ghi, `ambiguous`, giữ `pr_unknown`, cảnh báo `pr_ambiguous`, từ chối cả `done` lẫn `not_seen`; Owner dùng **Liên kết PR** để chỉ đúng PR. Đọc không hết 10 trang thì không kết luận. Không `POST` lần hai.

**Liên kết** (`link_pr {pr}`): PR đang mở, đúng repo (head không phải fork), `base=main`, và tệp thay đổi **giao** với phạm vi bản vá đã duyệt của ticket. Không đòi mọi tệp thuộc ticket này, để PR dùng chung liên kết được từ ticket đầu tiên. Mỗi dòng `ticket_prs` ghi `head_sha` và phạm vi của ticket. PR không tự được nhận; chỉ Owner liên kết. PR liên kết luôn `auto_eligible=0`.

**PR dùng chung** chỉ merge được khi đủ cả:

1. Mỗi tệp của PR thuộc phạm vi của ít nhất một ticket liên kết còn hiệu lực (đã duyệt bản vá, chưa bị từ chối). Còn tệp lạ thì bị chặn, nêu tên tệp.
2. **Mọi** ticket đã liên kết đều ở trạng thái đi tiếp được. Một ticket đang dừng, bị từ chối, đang làm lại hoặc bị giữ thì không ai merge được PR đó, kể cả từ ticket khác.
3. Mỗi ticket có approval merge riêng gắn `(pr, head_sha, base_sha)`. Hộp merge liệt kê từng ticket; lệnh `merge` mang `tickets[{number, revision}]` và tạo approval cho từng ticket.
4. Head đổi thì mọi approval của PR `void`; duyệt lại head mới phải nêu lại từng ticket. Liên kết của ticket bị giữ chỉ rời PR khi head mới không còn tệp nào thuộc riêng ticket đó.
5. Làm lại **không** xóa liên kết: liên kết được đánh dấu đã rút, PR bị chặn (`shared_blocked`) tới khi ticket đó được duyệt bản vá mới và Owner liên kết lại, hoặc head mới không còn tệp riêng của nó. Tập ticket của PR đổi thì mọi lần bấm merge trước đó mất hiệu lực cho cả nhóm.

### 6.4 Yêu cầu làm lại

Thay đổi duy nhất trong Agent hiện có:

- Admin chấp nhận `rework` (GĐ3 hiệu lực, không dừng, ticket ở trạng thái cho phép, `revision` đúng `sha256` báo cáo `review-ready`): tăng `tickets[n].ticket`, rồi ghi `decisions/{n}-{revision}.rework.json` bằng cùng cơ chế `os.link`: `{number, revision, actor, at, command_id, vector{ledger_id, stop, disable, ticket}, store_id}`.
- `review.py` thêm `rework_for(dest, number)`. **Không có** tệp `.rework.json`: không đọc gì của GĐ3, báo cáo không đổi một byte. **Có** tệp: lấy `gate.lock`, đọc sổ và `state.json`, chỉ nhận khi GĐ3 hiệu lực, không dừng, vector khớp, `store_id` bằng của `state.json` và không có dấu chặn liên quan; thiếu quyền đọc hay lệch thì bỏ qua, báo cáo giữ nguyên.
- Khi nhận, báo cáo mới ghi `rework{command_id, from_revision}`. Worker thấy `rework_command` khớp thì `void` approval bản vá cũ và đưa ticket về `tracking`.

Tên tệp riêng nên `review.py` bản cũ không nhìn thấy quyết định này; `decision_for`, `_decision_actions` và nút của luồng cũ không đổi. `review.py` được cài riêng tại `/usr/local/libexec`, nên phát hành phải cập nhật bản cài và có bản lùi.

### 6.5 CI và merge

Mọi danh sách (run, job, review, tệp PR, PR) đọc **hết trang** (`per_page=100`, theo `Link: rel="next"`, tối đa 10 trang; vượt thì đóng cổng).

Cổng merge, kiểm lại toàn bộ ngay trước khi claim:

| Điều kiện | Cách đọc |
|---|---|
| PR mở, `base.ref == main`, `head.sha` bằng head đã duyệt | `GET /pulls/{n}` |
| Không draft; `mergeable` là true; `mergeable_state` không phải `dirty`, `blocked`, `draft`, `unknown` | như trên |
| Không còn yêu cầu sửa: với mỗi người review, lấy bản mới nhất **trong các loại** `APPROVED`, `CHANGES_REQUESTED`, `DISMISSED`; `COMMENTED` sau đó không xóa yêu cầu sửa | `GET /pulls/{n}/reviews` |
| Head chứa đỉnh `main` lúc kiểm (`behind_by == 0`) | `GET /compare/main...{head}` |
| Run CI gắn đúng PR và base: `event=pull_request`, `path=.github/workflows/prototype.yml`, `head_sha` là head, `head_branch` và repo của head đúng PR, `pull_requests[]` có đúng số PR với `base.ref=main` | `GET /actions/workflows/460593277/runs` |
| Lấy run mới nhất của head và **attempt hiện tại** của nó: `completed`, `success`; job `Verify prototype` `success` của đúng attempt đó. Đang chạy lại thì chờ, không dùng kết quả cũ. Sau khi đọc job, đọc lại chính run đó; attempt, trạng thái, kết luận hay head đã khác thì không dùng | `GET /actions/runs/{id}`, `.../attempts/{a}/jobs` |
| Mọi ticket liên kết đủ điều kiện ở mục 6.3; quyền còn hiệu lực theo mục 5.3; cổng `github_merge` mở | CSDL, sổ |

`behind_by == 0` cho biết head đã chứa đỉnh `main` **tại lúc kiểm**, nên run trên head đã kiểm đúng nội dung đó. Đây **không phải bảo đảm tuyệt đối**: `PUT /pulls/{n}/merge` chỉ khóa head (`sha`), `main` có thể tiến giữa lần kiểm và lần gọi. Vì vậy:

- Merge bằng `PUT` với `{"sha": head, "merge_method": "squash"}`.
- Sau khi merge, đọc commit `M`: cha phải là `[base_sha đã kiểm]` (Squash and merge) hoặc `[base_sha đã kiểm, head]` (Merge pull request), và tree của `M` phải bằng tree của head. Sai thì `base_ok=0`, ticket vào `deploy_unverified` với lý do "merge trên base khác bản đã kiểm"; không gửi phản hồi.
- Owner bấm **Kiểm tra lại** thì GĐ3 đọc lại merge đã bị từ chối. Nếu đúng luật trên, ticket quay về `deploy_wait`. Quyền tự gửi đã thu lại không tự trở lại, Owner duyệt gửi.
- Hệ quả: sau mỗi merge, PR khác phải cập nhật nhánh trên GitHub (GĐ3 không tự cập nhật), head đổi và cần duyệt lại.

**Tuần tự**: `deploy_slot` giữ từ lúc claim merge tới khi PR đó `verified` hoặc Owner đối soát. Trong lúc giữ, GĐ3 không tự merge và nút merge trên Admin bị mờ kèm lý do. Lý do: workflow không triển khai commit đã cũ, nên merge tiếp lúc run trước chưa xong làm bản trước mất bằng chứng. Tự merge chỉ áp dụng cho PR `auto_eligible`.

Merge làm tay trên GitHub được phát hiện khi đọc PR: ghi `merge_sha`, kiểm cha và tree như trên, vẫn xác minh. Head lúc merge khác head đã duyệt thì `deploy_unverified` với lý do "merge ngoài phê duyệt".

Đối soát merge "chưa thấy merge": ticket sang `merge_hold`. GĐ3 không gọi lại merge cho head đó; Owner merge trên GitHub hoặc đẩy head mới.

### 6.6 Xác minh triển khai

**Theo từng PR.** Gọi `M = merge_commit_sha`. Đạt cả 5 **tại cùng một lượt đọc** thì ghi `deployments.verified_at` và giữ bằng chứng đó, không xóa khi trang tiến tiếp:

1. `M` thuộc `main` (`GET /compare/{M}...main` là `identical` hoặc `ahead`).
2. Run `event=push`, `head_branch=main`, `head_sha=M` của workflow `460593277`, attempt hiện tại, `success`.
3. Job `Verify prototype` `success`.
4. Trong job đó, bước `Deploy the tested site and protected Admin to Pages` và bước `Verify deployed commit, public routes, media and Admin authentication` đều `success`. Thiếu tên, `skipped` hay `failure` đều không đạt. Blob của `prototype.yml` tại `M` phải bằng blob đã ghim lúc rà; khác thì đóng cổng.
5. `GET https://microbig-prototype.pages.dev/prototype-version.txt` (không theo chuyển hướng, chống cache, tối đa 200 byte) bằng đúng `M`.

Thiếu mục nào sau khi run đã kết thúc (kể cả run bị hủy, hay bước release thất bại vì `main` đã tiến): `deploy_unverified`.

**Bản cuối của ticket.** Không thể đòi trang khớp nhiều SHA cùng lúc, nên khi ticket có một hay nhiều PR:

1. **Mọi** PR của ticket đã có `verified_at`, `base_ok` và head lúc merge đúng head đã duyệt.
2. `F` là merge SHA đã xác minh mà mọi `M` khác là tổ tiên của nó.
3. Thay đổi còn được giữ: với mỗi tệp do PR của ticket sửa, blob tại `F` và tại đỉnh `main` bằng blob tại PR cuối cùng của ticket đã sửa tệp đó.
4. Run push của `F` ở attempt hiện tại vẫn `success` với hai bước `success`.
5. Phiên bản trên trang **đúng bằng** `F`.

Đủ cả thì `releases.status='ready'` và ticket mới được sang bước phản hồi. Trang ở bản khác (mới hơn ngoài phạm vi, rollback), tệp bị đổi hay revert, run chạy lại chưa đạt, hoặc thiếu bằng chứng: `hold`, ticket vào `deploy_unverified`, không gửi, chỉ có Đọc lại bằng chứng và Ghi đối soát. Đối soát (`op_key = deploy:{merge_sha}`) chỉ ghi nhận phát hiện, **không** đổi thành đã triển khai.

**Đổi sau khi kiểm.** Worker chạy lại 5 mục trên ngay trước khi lập permit; tác vụ gửi đọc lại phiên bản trang ngay trước khi claim và đòi bằng `final_sha`; permit sống 60 giây. Sau khi gửi, worker đọc lại và cảnh báo nếu trang đã đổi. GĐ3 **không khóa được** trang ngoài: một lần triển khai xảy ra giữa lần đọc cuối và lúc Telegram nhận tin vẫn có thể xảy ra, và chỉ được phát hiện sau.

### 6.7 Phản hồi

Điều kiện đủ nội dung: `releases.status='ready'`; không còn `followup_jobs` của root ở trạng thái khác `done`. Nếu `ticket_digest` đổi sau khi duyệt bản vá: cảnh báo trong hộp duyệt gửi và **tắt tự gửi** cho ticket đó; Owner duyệt là xác nhận đã đủ.

**Nội dung.** Khung cố định trong `templates/delivery/replies.md`, không chèn tiêu đề ticket, tin Telegram hay tên người. Với ticket đã được cho phép, Agent soạn phần `{mô tả}` lúc kết thúc lượt sửa; `review.py` và worker cùng kiểm bằng `flow.check_text`, sai thì bỏ. Còn lại nháp có chỗ trống và Owner viết bằng **Sửa nháp**. `edit_draft.text` là cả câu và phải giữ đúng khung, chỉ khác phần mô tả; sai khung thì từ chối. Còn chỗ trống thì không có nút gửi và không tự gửi. Văn bản tối đa 400 ký tự, văn bản thuần; từ chối liên kết, `@`, địa chỉ thư, chuỗi giống token hay đường dẫn. Kiểm tự động không nhận ra được tên riêng: Owner chịu trách nhiệm khi duyệt. Một PR cho nhiều ticket: nháp riêng từng ticket.

**Tự gửi** khi ticket có quyền tự gửi, cấp bởi lần cho phép (mục 6.9) hoặc bởi công tắc lúc nhận ticket, và bản nháp được dùng đã có mô tả do Owner hoặc Agent viết trước khi ticket đủ điều kiện. Không có mô tả thì ticket chờ duyệt tay. Sửa nháp khi đang xếp hàng tự gửi thì bỏ ủy quyền và về duyệt tay.

**Phương án TG-35** (Owner duyệt 18:11 ngày 23/12/2026; điều 3 và 4 đổi ngày 24/12/2026, bản hiện hành ở Business DOCS):

> **TG-35 · Phản hồi hoàn thành GĐ3 Microbig.**
> 1. Chỉ nhóm nguồn Microbig-DEV, repo ID 1498903305, ticket nhận sau khi bật. Đây là ngoại lệ duy nhất với quy tắc nhóm nguồn chỉ nhận reaction.
> 2. Chỉ gửi khi mọi PR của ticket đã đủ bằng chứng, trang đang ở đúng bản cuối, tin gốc còn nguyên và đúng topic.
> 3. Tối đa một phản hồi hoàn thành mỗi ticket, reply đúng tin gốc. Mặc định Owner duyệt từng tin. Tự gửi chỉ khi Owner bật và đã viết mô tả cho ticket đó.
> 4. Câu theo khung; phần mô tả do Owner viết. Không nêu tên người, liên kết, mã, đường dẫn. Bot xưng "Em", gọi "Anh/Chị" cho mọi người nhận (ngoại lệ so với TG-28: không tra bio, không cá nhân hóa lúc gửi, để gửi đúng nội dung đã duyệt).
> 5. Không chắc thì giữ, không gửi. Gửi chưa rõ không gửi lại. Lỗi nội bộ không vào nhóm nguồn.
>
> Khung: `Em đã cập nhật {mô tả} và kiểm tra trên website. Anh/Chị xem lại giúp Em nhé.`
>
> Ví dụ đầy đủ: `Em đã cập nhật phần hiển thị ảnh sản phẩm trên điện thoại và kiểm tra trên website. Anh/Chị xem lại giúp Em nhé.`

Câu minh họa ở Q5 của Product dùng "mình/Bạn"; phương án trên đổi sang xưng hô theo TG-28.

**Trình tự gửi**:

1. Worker ghi outbox `verify`. Tác vụ gửi đọc tin gốc bằng `client.get_messages`, trả `topic_id` và `source_sha` (hash của văn bản, thời điểm sửa và định danh tệp đính kèm đọc từ Telegram).
2. `approve_send` mang `{draft_revision, draft_sha, source_sha}`; approval gắn thêm `chat_id`, `message_id`, `topic_id`. Quyền tự gửi dùng cùng bộ giá trị lúc lập permit.
3. Worker xử lý hết lệnh, đọc lại bản phát hành, rồi ghi permit `send` dưới `gate.lock`.
4. Tác vụ gửi kiểm: cờ và `telegram_send`, route (`id`, `mode=live`, `groups`, `generation`), `chat_id` đúng nhóm Microbig-DEV và là group, `inbox_at`, tin gốc (`source_sha`, `topic_id`), `draft_sha` đúng với `text`, phiên bản trang. Sau đó claim theo mục 5.3 và gọi `send_message(reply_to=message_id, parse_mode=None, link_preview=False)` với timeout 20 giây.
5. Thành công ghi `sent` và `message_id`; tin trả về không trỏ đúng tin gốc, hoặc nêu rõ một topic khác, thì `code=reply_mismatch`, cảnh báo và không gửi lại. Lỗi Telegram từ chối rõ (không có quyền ghi, mã tin sai, giới hạn tốc độ trả về ngay) là `not_sent`. Timeout, mất kết nối, lỗi khác là `unknown`.

Không dùng `make_group_notice_sender` vì hàm đó cá nhân hóa xưng hô lúc gửi. Không gửi reaction. Lỗi nội bộ không vào nhóm nguồn. Outbox `ops` chỉ gửi tới nhóm Ops của dự án trong route, khác nhóm nguồn, mỗi cảnh báo một lần.

### 6.8 Tích hợp vào Listener

Tác vụ GĐ3 dùng chung client Telegram với GĐ1, nên giới hạn rủi ro như sau:

- `run()` chỉ import và khởi tạo khi `config.delivery_enabled` và `projects` khác `None`, sau `projects.start()`. Khởi tạo trong `try`; lỗi thì ghi log và bỏ tác vụ gửi, Listener chạy tiếp. **Không** mở client hay phiên thứ hai.
- Tác vụ có vòng lặp riêng 5 giây, bắt mọi `Exception` như `_supervise_repro_effect`, **không** nằm trong `tasks`, được `cancel` và chờ trong `finally` trước khi đóng client.
- Đọc ghi tệp, SQLite, `flock` và đọc phiên bản trang chạy trên **executor riêng một luồng**, không dùng chung luồng với GĐ1. Lấy khóa không chờ vô hạn.
- `telegram_send = false` (mặc định): chỉ đọc tin gốc; mọi lệnh gửi, **kể cả gửi tay**, trả `send_disabled`. Chỉ đặt `true` sau khi topic và hành vi phiên được kiểm trên nhóm thử.
- Tối đa một lần gửi mỗi 30 giây. Gặp giới hạn tốc độ thì tác vụ GĐ3 nghỉ hết thời gian đó, không tự ngủ bên trong lời gọi (đặt ngưỡng tự chờ bằng 0 cho lời gọi này, hoặc kiểm hành vi của phiên bản Telethon đang cài).
- Lời gọi đã giao cho Telethon không gọi về được; hết hạn chờ thì ghi `unknown`.

### 6.9 Một lần cho phép và sửa CI

**Cho phép.** Owner bấm **Duyệt và thực thi**; Admin lưu quyết định như trước rồi ghi lệnh `execute {report_revision}`. Worker ghi approval `execute` gắn đúng đề xuất đó cùng vector quyền, và cấp `auto_send_grant` cho ticket. Không ghi được lệnh thì quyết định vẫn còn, ticket đi luồng từng bước và giao diện báo rõ.

**Tới PR** (`_proceed`). Khi bản vá `review-ready` có `decision.revision` trùng approval và mọi tệp nằm trong `plan.findings`, worker tự duyệt bản vá và tạo PR bằng đúng các bước ở mục 6.2, 6.3. Lỗi tạm (cổng đóng, dữ liệu cũ, route) thì chờ. Mọi từ chối khác, gồm GitHub trả 4xx, ghi lý do vào ticket, cảnh báo `held` và **không** thử lại.

**CI lỗi** (`_fixes`). Chỉ khi điểm chặn duy nhất là CI, PR do GĐ3 tạo cho một ticket và head đúng bản đã ghi:

1. Worker ghi `fixes/{n}.json`: `request_id`, bản vá hiện tại, tên bước lỗi, tối đa 8.000 ký tự nhật ký quanh lỗi đầu tiên đã lọc bí mật, vector, `store_id`. Tối đa 2 lượt cho mỗi lần cho phép; hết hạn sau 30 phút.
2. `review.py` (`fix_for`) kiểm quyền dưới `gate.lock`, giao một việc `repair` (mục 6.10) trên bản sao có sẵn bản sửa trước, chỉ trong các tệp đã duyệt, rồi ghi `fix-{n}.json` và bản vá mới. Báo cáo đã duyệt không đổi một byte. Bị ngắt giữa chừng thì ghi `interrupted`, không chạy lại.
3. Intake chuyển kết quả vào `inbox/`. Worker áp bản vá lên gốc của PR, tạo commit có cha là head bị lỗi, giữ chỗ `update_ref:{n}:{head}` rồi `PATCH /git/refs/heads/...` với `force=false`. Nhánh đã có commit khác thì GitHub từ chối và không gì bị ghi đè.
4. Kết quả `PATCH` chưa rõ: chỉ đọc lại ref và đối soát, không gửi lần hai. GitHub còn báo head cũ trong 10 phút đầu thì chờ, không coi là commit lạ.

**Thu hồi.** Dừng ticket, dừng khẩn cấp, tắt GĐ3, làm lại hoặc mất CSDL đều hủy approval `execute` và quyền trả lời. Mỗi lần ghi vẫn kiểm vector ngay trước khi gọi. Khi công tắc tự gửi đang bật, permit của ticket đã cho phép cũng mang bộ đếm của công tắc, nên tắt là thu hồi ngay cả tin đã xếp hàng.

Agent không giữ token GitHub, không gọi GitHub để ghi và không gửi Telegram.

### 6.10 Vòng Agent của GĐ2 và GĐ3 (Microbig)

**Dùng lại.** `listener/gd2-native/` là runner GĐ2 đang chạy cho Nexora (`gd2-runner.mjs`, `codex-agent.mjs`, `mcp-client.mjs`, `publish.mjs`), thêm vài tham số tùy chọn; không truyền thì hành vi như cũ. Phần riêng của Microbig là bốn tệp `microbig-*`, ba tệp vai trò `MICROBIG-GD2.md`, `MICROBIG-GD3.md`, `MICROBIG-LIVE.md`, cùng `vendor-agent.mjs`, `add-vendor.sh` và `providers.json` cho vendor khác Codex. Mỗi việc là một phiên CLI có trình duyệt Playwright: `codex exec`, hoặc CLI của vendor Owner chọn; hệ thống không xen vào giữa phiên.

**Công tắc.** Thư mục `/var/lib/microbig-review/jobs`, chỉ `enable` tạo. Không có thư mục thì `review.py` dừng ngay, không đọc GitHub và không đổi báo cáo. Báo cáo do bản cũ để lại: `new`, `waiting-gd2`, `retry`, `running`, `waiting-model` được lập đề xuất lại từ GĐ2; `executing` không có tên việc thành `interrupted`; các trạng thái khác giữ nguyên.

**GĐ2.** Agent đọc `/microbig` (bản `main` chỉ đọc), tái hiện, ghi `RESULT.md` cho ticket và `PLAN.json` (`ready` hoặc `unclear`; tóm tắt, tệp, cách sửa, cách kiểm, câu hỏi). `review.py` (`propose`) kiểm tệp có thật trên `main` rồi đưa thành **Chờ duyệt**; `unclear` hoặc tệp không hợp lệ thành `gd2-unclear` và không có nút duyệt. Ticket có thông tin mới thì GĐ2 chạy lại và đề xuất cũ hết hiệu lực, trừ ticket đã có quyết định hủy.

**Giao việc GĐ3.** `review.py` ghi `jobs/{n}-{fix|repair|live}-{16 hex}.json` sau khi đã ghi tên việc vào báo cáo. `microbig-gd3.mjs` tạo `.started`, chạy đúng một lần, ghi `.result` và ảnh. Dừng ticket, dừng khẩn cấp hoặc tắt GĐ3 thì tạo `.cancel` và phiên bị cắt trong vài giây. Dịch vụ chết giữa chừng: `interrupted`, không chạy lại.

**Token của GĐ3.** Mỗi phiên có số token thêm một dòng vào `/var/lib/microbig-review/gd3-usage.jsonl` (cùng dạng với `gd2-usage.jsonl`, `phase` là `gd3_fix`, `gd3_repair` hoặc `gd3_live`, `state` là kết quả), kể cả khi bản sửa bị từ chối. Lần khởi động đầu tiên chưa có tệp này thì lấy lại số liệu từ các `.result` còn giữ (30 ngày; chỉ phiên đạt có token). Lần thử model không ghi.

**Admin đọc nhiều dự án.** `admin_sources.py` lấy danh sách dự án từ `project-routes.json` và đọc CSDL của từng dự án ở chế độ chỉ đọc. Số lượt công khai là `mã dự án × 10^9 + run_id`, luồng chính giữ nguyên số cũ. Trang sau (`before`) và `Last-Event-ID` ghi vị trí riêng trong từng CSDL, dạng `120,48213:7`. CSDL dự án bận hoặc hỏng thì tên dự án nằm trong `missing`; CSDL chính bận thì trả `503` như trước. `?project=` nhận `legacy` hoặc ID repo.

| Việc | Agent phải để lại | Hệ thống kiểm trước khi nhận |
|---|---|---|
| `fix` (45 phút) | `RESULT.json`, `before.png`, `after.png`, mã đã sửa | Ảnh PNG hợp lệ, cùng bề ngang và khác nhau; chỉ tệp đã duyệt cộng test mới `tests-unit/*.test.mjs`, tối đa 8; không liên kết, không bí mật; lint, typecheck, test, build đạt và không làm đổi mã |
| `repair` (30 phút) | Mã đã sửa theo lỗi CI | Như trên, trừ ảnh |
| `live` (10 phút) | `live.png`, `fixed`, `still` hoặc `unsure` | Ảnh hợp lệ. Chỉ `fixed` mới được tự gửi |

`review.py` đối chiếu lại kết quả với `main` thật trước khi tạo bản vá; bản sửa thêm ký tự ẩn hoặc đảo chiều chữ thì không nhận. Agent xin thêm tệp (`needs_scope`) thì thành đề xuất mới, cần duyệt lại.

**Hủy theo ticket.** Quyết định `cancel` độc lập với phiên bản báo cáo. Admin và tiến trình giao hàng không đóng issue. Chỉ `review.py` được dùng token sẵn có của dự án để đóng đúng issue Microbig, không đổi quyền token giao hàng.

1. Admin kiểm phiên, Origin, CSRF, xác nhận mật khẩu và đọc lại ticket. Khóa nếu đã kết thúc, đã merge bất kỳ PR nào, có lần ghi chưa xác định kết quả, hoặc đang ở `pr_creating`, `pr_unknown`, `merging`, `merge_unknown`, `reply_queued`, `reply_unknown` hay các bước sau merge. Khi bắt đầu ghi GitHub, worker đánh dấu `outcome_pending` trong bản xem của ticket dưới `gate.lock` để che khoảng trống giữa lúc claim hoàn tất và lúc công bố kết quả mới.
2. Nếu GĐ3 đã nhận ticket, `DeliveryAdmin.stop_for_cancel` dùng `stop_ticket` để thu hẹp quyền kể cả lúc GĐ3 tắt. Phải có `revocation=confirmed`, dữ liệu còn mới và không có claim dở dang. Đọc lại dưới `gate.lock` rồi ghi dấu dừng bền vững `revoke/{n}.cancel`. Dấu này chặn cả quyền cấp muộn và trường hợp tạo lại CSDL. Nếu chưa xác nhận được, trả lỗi và không ghi quyết định. Có thể thử lại nếu bị ngắt sau khi thu hồi.
3. Admin công bố độc quyền `decisions/{n}.cancel.json` với `number`, `action`, `actor`, `at`. Dấu này có ưu tiên trước mọi quyết định theo phiên bản. Admin và intake hiển thị `cancelling` ngay. GĐ2 và GĐ3 kiểm trước khi nhận việc, theo dõi khi chạy, ngắt bằng `AbortSignal` và kiểm lại trước khi công bố. Intake không chuyển tiếp bản sửa hoặc ảnh mới. Worker hủy quyền chờ và không nhận lại ticket.
4. Mỗi lượt, `review.py` xử lý yêu cầu hủy trước. Ghi bền vững `cancelling` và giữ lịch sử trong báo cáo, tạo `jobs/{job}.cancel` cho việc GĐ3 chưa có kết quả, rồi kiểm repo, nguồn GĐ1, `check_issue` và ID issue. Khi hủy trước kết quả GĐ2 đầu tiên, ghi ID trước lần PATCH đầu. Issue đã đóng là thành công. Issue đang mở phải khớp cả nhãn nguồn và dấu tin gốc, kể cả khi có nhãn `needs-human`. Chỉ ghi `PATCH /issues/{n}` với `state=closed` và `state_reason=not_planned`.
5. Phải đọc được đúng issue đã đóng mới ghi `cancelled`. Khi sai danh tính không ghi GitHub. Khi mất phản hồi, lượt sau đọc lại trước khi thử đóng, vẫn xử lý ticket khác. Không đóng PR, không cho merge hoặc gửi tiếp, không có lệnh mở lại. Kết quả muộn và tin mới không khôi phục quyền.

Cài bản `review.py` riêng ở `/usr/local/libexec/microbig-review.py` lúc không chạy, sau đó hai vòng Agent khi rảnh, cuối cùng Listener gồm Admin, intake, worker và cổng gửi. Các tệp mới nằm trong thư mục đã được cấp quyền.

**Thứ tự nhận việc.** `decisions/queue-order.json` (`{order, actor, at}`) là các ticket Owner đã xếp trên Bảng ticket. GĐ2 và GĐ3 của Microbig nhận ticket có tên trong đó trước, theo đúng thứ tự, rồi tới số ticket nhỏ nhất. Sau mỗi việc chúng đọc lại, nên ticket vừa được đưa lên là việc kế tiếp; việc đang chạy không bị ngắt. Tệp không có hoặc hỏng thì chạy theo số ticket. Trước 25/12/2026 GĐ2 làm hết `bug` rồi mới tới `task` và `feedback`; nay chỉ theo thứ tự trên. Runner GĐ2 của Nexora không đổi.

**Kiểm website thật.** Khi ticket đủ điều kiện trả lời, worker ghi `fixes/live-{n}.json` một lần cho mỗi bản cuối. Kết quả nằm trong bảng `live_checks`. Không phải `fixed` thì cảnh báo `live_check` và chờ Owner. Quá 30 phút chưa bắt đầu hoặc quá 3 giờ đang chạy thì tính là không kiểm được.

**Kiểm tra model.** `review.py` giao việc `0-probe-{16 hex}`, không gọi App Server, vì App Server và vòng Agent chạy hai phiên bản CLI khác nhau. Runner thử từng lựa chọn bằng đúng CLI, đăng nhập và hộp cát của việc thật: Agent phải chạy được một lệnh ghi tệp. Việc này có hàng đợi riêng nên không chờ một lượt sửa đang chạy. Owner đổi yêu cầu hoặc quá 10 phút thì tạo `.cancel`.

**Hộp cát.** `microbig-sandbox.sh` (bubblewrap) bọc CLI của Agent, trình duyệt, npm và các bộ kiểm. Bên trong chỉ có thư mục của ticket, mã nguồn chỉ đọc, công cụ và mạng; không có token GitHub, phiên Telegram, dữ liệu Listener hay ticket khác. Đăng nhập Codex là bản không có refresh token. Vendor khác chỉ thấy chương trình và đăng nhập của chính nó; khóa đi qua pipe nên không nằm trong tham số tiến trình. Kho mã được chép ra không kèm lịch sử hay địa chỉ remote.

**Tiến trình.** Runner ghi `progress/{gd2|gd3}/ticket-{n}.json` theo đúng định dạng GĐ2. Bước của GĐ3 suy ra từ tệp Agent đã để lại (chưa có `before.png` là đang tái hiện, có rồi là đang sửa, có `after.png` là đang kiểm chứng); Agent không phải báo cáo tiến trình.

**Giới hạn.** Hộp cát có mạng, nên nội dung ticket độc có thể khiến Agent gửi ra ngoài thứ nó thấy: mã nguồn Microbig, nội dung ticket đó và đăng nhập Codex ngắn hạn. Với vendor khác, đó là khóa hoặc đăng nhập của vendor ấy, thường không tự hết hạn, nên cần khóa hoặc tài khoản riêng có đặt hạn mức chi tiêu. Kết quả chứa khóa đã nạp bị từ chối như mọi bí mật khác.

**Kiểm `PLAN.json`.** Đường dẫn chỉ bị từ chối khi `..` là cả một tầng thư mục, nên thư mục kiểu `[[...slug]]` của Next.js hợp lệ. Kế hoạch sai dạng thì lượt đó hỏng và lý do cụ thể hiện trên Admin (ví dụ `plan: findings phải là danh sách, tối đa 6 tệp`). Giới hạn được ghi trong `MICROBIG-GD2.md`.

**Hiển thị kết quả GĐ2.** Admin vẽ Markdown của Agent thành các hàng có nhãn, “Kết luận” đứng đầu; chữ đậm và đường dẫn được định dạng. “Đề xuất xử lý”, “Cần xác nhận”, “Cách kiểm thử” dùng cùng cách và thành danh sách khi có từ hai mục. Trang chỉ tạo nút DOM, thẻ HTML trong nội dung vẫn là chữ.

**Vùng GĐ3 được sửa.** Ngoài mã và nội dung, kế hoạch được duyệt có thể gồm tệp có sẵn trong `scripts/` và `tests/` (`.mjs`, `.ts`). Vẫn chặn các script giữ token triển khai hoặc đổi tài khoản và dữ liệu đã đăng: `scripts/prototype/published.mjs`, `scripts/content-*.mjs`, `scripts/staff-bootstrap.mjs`, `scripts/lib/db.mjs`. Kiểm thử có sẵn chỉ được sửa khi nằm trong phạm vi đã duyệt.

**Dọn sau mỗi lượt.** GĐ3 xong, dừng, lỗi hay bị ngắt đều xóa bản sao mã, thư viện, bản build, ngữ cảnh và ảnh tạm của lượt đó. Chỉ giữ `logs/` và `RESULT.json` trong 30 ngày; ảnh trước và sau đã chuyển sang thư mục việc trước khi dọn. Một bộ thư viện dùng chung được giữ để lượt sau không phải tải lại.

**Kiểm thử hỏng ngẫu nhiên.** Khi `npm run test:unit` không đạt, GĐ3 chạy lại toàn bộ lệnh đúng một lần; hỏng cả hai lần thì dừng. Nhật ký lần đầu được giữ ở `logs/check-test-unit-first.log`, lý do dừng nêu tên bài test. Các bước kiểm khác không chạy lại. CI vẫn chạy lại tất cả.

**Kết quả “chưa cần sửa mã” và câu trả lời có sẵn.** `PLAN.json` có `status=ready` và `findings=[]` là kết quả hợp lệ: GĐ2 đã hiểu việc nhưng không có tệp nào phải sửa lúc này. Báo cáo vẫn ở `gd2-unclear` với `plan.idle=true`, không có nút duyệt. `options` (tối đa 4 câu, mỗi câu 300 ký tự) hiện thành nút để điền vào ô trả lời; Admin thêm sẵn hai câu chung, hoặc câu “Phân tích lại” khi GĐ2 dừng. Thẻ “Việc tiếp theo” của ba tình huống (cần thông tin, chưa cần sửa mã, GĐ2 dừng) luôn có **Trả lời GĐ2** và **Dừng ticket này**.

**GĐ2 chờ hạn mức.** Mọi ticket GĐ2 dùng chung tài khoản của model đang chọn (Codex hoặc vendor khác) nên khi hết hạn mức thì cả hàng đợi dừng. Chỉ lỗi do chính CLI báo (với Codex là `error`, `turn.failed`) được tính là hết hạn mức; chữ “429” hay “quota” trong trang web hoặc kết quả lệnh không được tính. Lượt bị cắt không trừ vào hai lượt của ticket và chạy lại từ đầu. `gd2-state.json` giữ mục `quota` (dấu của tài khoản và model, giờ có lại hạn mức nếu CLI báo, giờ thử tiếp) nên khởi động lại dịch vụ vẫn chờ tiếp. GĐ2 thử lại 15 phút một lần (`GD2_QUOTA_WAIT_MS`) hoặc ngay sau giờ CLI báo; đổi tài khoản, đổi model trên Admin hoặc nạp lại vendor thì thử ngay. `progress.json` có `status=queued`, báo cáo giữ `waiting-gd2` với `gd2_state=quota`, Admin ghi “Chờ hạn mức” cùng lý do. Ticket đã hỏng đủ hai lượt trước bản này không tự chạy lại. Có model dự phòng thì hàng đợi chỉ chờ khi cả hai cùng hết hạn mức, hoặc model chính hết hạn mức và model dự phòng lỗi đăng nhập. GĐ3 không chờ: hết hạn mức mà không có dự phòng thì lượt sửa dừng, Admin nêu rõ lý do.

**Model chung và dự phòng.** `decisions/microbig-models.json` giữ bốn ô: `analysis`, `execution`, `analysis_fallback`, `execution_fallback`; hai ô sau được là `null`. `stage-settings.mjs` là chỗ duy nhất của phần Node đọc tệp này, cho cả `gd2-runner.mjs` (Nexora), `microbig-gd2.mjs` và `microbig-gd3.mjs`. Tệp cũ chưa có hai khóa `_fallback` nghĩa là chưa dùng chung (`shared: false`): GĐ2 của Nexora khi đó vẫn đọc `assistant-models`. Dự phòng phải khác hãng, trang và `microbig_models.validate` cùng chặn. Trước khi model thứ hai của GĐ2 chạy, `PLAN.json` và `RESULT.md` của lượt hỏng bị xóa. GĐ3 dựng lại bản mã sạch rồi mới giao cho model thứ hai; phải bắt đầu và xong trong 75 phút (`fix`), 55 phút (`repair`), 22 phút (`live`) kể từ đầu việc, để `review.py` không bỏ việc giữa chừng. Còn dưới 10 phút, hết giờ hoặc bị hủy thì không chuyển. `gd3-usage.jsonl` có một dòng cho mỗi model đã chạy. Đề xuất chỉ ghim hai model chính, nên `review.py` không đổi.

**Công tắc giai đoạn.** `decisions/stage-switches.json` có dạng `{"off": {"legacy": ["gd2"], "1498903305": ["gd2", "gd3"]}, "actor", "at"}`. Không có tệp thì mọi giai đoạn đều chạy; tệp hỏng thì không việc mới nào bắt đầu. Runner đọc tệp trước mỗi ticket, không cần khởi động lại. GĐ3 tắt chỉ giữ lại việc `fix` chưa bắt đầu và làm mới giờ của tệp việc để `review.py` không tính là quá hạn; `repair`, `live` và lần thử model vẫn chạy.

**Owner trả lời GĐ2 trên Admin.** Báo cáo có trường `answerable` khi GĐ2 cần thêm thông tin, GĐ2 dừng vì lỗi, đề xuất đang chờ duyệt hoặc GĐ3 dừng. Admin gửi quyết định `answer` kèm `note` (1–2000 ký tự) qua cùng đường, cùng mật khẩu và cùng mã phiên bản báo cáo như duyệt. `review.py` ghi vào `answers/<số ticket>.json`. GĐ2 đưa câu trả lời vào `context/owner.md`, tính lại mã phiên bản công việc nên chạy lại cả khi đã hết lượt. `progress.json` ghi số câu trả lời đã đọc; kết quả của lượt chưa đọc câu mới nhất bị coi là chưa xong. GĐ3 nhận cùng tệp, phạm vi sửa vẫn theo đề xuất đã duyệt. Câu trả lời không gửi lên Telegram hay GitHub.

**Nguyên văn tin gốc.** `context/request.md` chỉ là bản GĐ1 tóm lại. Trước mỗi lượt, GĐ2 đọc issue và ghi `context/messages.md`: phần “Tin gốc” cùng các bổ sung do chính tài khoản tạo issue ghi, khôi phục liên kết như người gửi viết, tối đa 40.000 ký tự. Bình luận của người khác không được lấy. Đọc lỗi thì lượt đó hỏng và được thử lại, không chạy thiếu dữ liệu. GĐ3 dùng lại đúng tệp của GĐ2 nên không thấy tin đến sau lúc duyệt. Liên kết không mở được thì Agent nêu rõ cần cấp quyền.

**Vendor khác Codex.** Mỗi vendor là một thư mục `/data/agent-vendors/<tên>` gồm `vendor.json` (mô tả), `program/` (CLI) và `login/` (khóa hoặc tệp đăng nhập, chỉ tài khoản dịch vụ đọc được). `vendor-agent.mjs` gọi CLI theo mô tả, luôn trong hộp cát, rồi đổi sự kiện của nó sang dạng của Codex. Nhờ vậy GĐ2, GĐ3, tiến trình, chờ hạn mức và kiểm tra model dùng chung một đường. `microbig_models.py` đọc thư mục này theo lịch; trong cấu hình, model của vendor có dạng `vendor:model`, Admin xếp theo từng vendor.

**Mức đã dùng của Codex.** `tg-codex-quota.service` chạy `tg_triage.codex_quota` bằng `codexapp`, theo `tg-codex-quota.timer` (5 phút) và `tg-codex-quota.path` (khi danh sách tài khoản đổi). Với mỗi tài khoản, nó tạo `CODEX_HOME` tạm chứa bản đăng nhập đã bỏ refresh token, hỏi App Server ghim `account/rateLimits/read` rồi xóa thư mục tạm. Thư mục tài khoản chỉ được đọc (`ProtectSystem=strict`, không có `ReadWritePaths`), nên không cần khóa phiên. Kết quả ở `/run/tg-codex-quota/quota.json` chỉ có mã băm của tài khoản, phần trăm và giờ làm mới; Admin ghép vào danh sách tài khoản. Chưa cài unit này thì trang chỉ không hiện mức đã dùng. Cài: chép ba unit vào `/etc/systemd/system`, `systemctl daemon-reload`, `systemctl enable --now tg-codex-quota.timer tg-codex-quota.path`.

**Mức đã dùng của các hãng khác.** `tg-vendor-quota.service` chạy `tg_triage.vendor_quota` bằng `tglistener`, chủ của `/data/agent-vendors/*/login`; Admin không có Internet nên không tự hỏi được. Timer 5 phút, `tg-vendor-quota.path` chạy lại khi một hãng được kết nối hoặc gỡ. Có hai cách đọc:

| Cách | Hãng | Chi tiết |
|---|---|---|
| Lệnh `usage` trong `vendors/<hãng>.json` | Antigravity | `antigravity usage --json` chạy qua `microbig-sandbox.sh --vendor`, nên CLI chỉ có bản sao của đăng nhập. Bộ đọc câu trả lời khai trong `COMMANDS` |
| Một địa chỉ HTTPS cố định | DeepSeek `/user/balance`, Moonshot AI `/v1/users/me/balance`, OpenRouter `/api/v1/key` | Khóa lấy từ `login/env`, gửi trong header, không theo chuyển hướng, không qua proxy. Khai trong `ADDRESSES` |

Kết quả ở `/run/tg-vendor-quota/quota.json` (0600) chỉ có trạng thái, phần trăm, số tiền và giờ. Mất mạng một lần thì giữ số cũ tới 30 phút. Kết nối lại tạo thư mục mới, nên số của tài khoản cũ bị bỏ ngay (so inode). Dịch vụ chờ `add-vendor.sh` làm xong; `add-vendor.sh` chờ tối đa 10 giây nếu CLI đang được hỏi. Cài như trên với ba unit `tg-vendor-quota.*`, và chép `add-vendor.sh`, `vendors/antigravity.json` vào `/opt/agentfleet/gd2/microbig`.

**Đọc ngay.** Nút **Cập nhật quota** gọi `POST /api/quota` (cần phiên và mã CSRF). Admin ghi file `/run/tg-triage-admin/quota-asked`, hai unit `.path` thấy file đổi thì chạy hai dịch vụ đọc. Các lần bấm trong 15 giây tính là một. Trang hỏi lại mỗi 2 giây, tối đa 2 phút, tới khi cả hai file kết quả mới hơn lúc bấm. Cài thêm `tg-triage-admin.service.d/quota.conf` rồi khởi động lại Admin; chưa có thư mục này thì trang ẩn nút.

**Kết nối trên Admin.** Mục **Hãng AI & tài khoản** ở trang **AI & Provider** làm theo luồng kết nối của Orca: mở trang của hãng, dán mã, xong là dùng được.

| Vendor | Owner làm gì | Thứ được giữ trên máy chủ |
|---|---|---|
| Codex | Nhập mã thiết bị ở dòng **Codex**, nút **Thêm** hoặc **Đăng nhập lại** | Như trước |
| Antigravity | Đăng nhập trang Google, dán mã; có nhiều gói thì chọn một gói | Hai tệp token của CLI |
| Claude | Đăng nhập trang claude.ai, dán mã; hoặc dán khóa | Khóa dài hạn do `setup-token` cấp, hoặc khóa API |
| 280 nhà cung cấp khác | Chọn trong danh sách, dán một khóa API | Khóa API; OpenCode gọi model |

Admin không có Internet và không được cài chương trình, nên `vendor_connect.py` làm thay. systemd khởi động nó bằng root khi Admin gọi `/run/microbig-vendors/vendors.sock` (`microbig-vendors.socket`, `microbig-vendors.service`). Nó chỉ nhận yêu cầu từ dịch vụ Admin và tự thoát sau 60 giây không có việc. Nó chạy `add-vendor.sh`, đọc đường dẫn và câu hỏi CLI in ra, rồi chuyển câu trả lời của Owner vào CLI. Mỗi lúc chỉ một lượt; tải lại trang vẫn thấy bước đang dở. Lượt dừng khi CLI không đưa ra đường dẫn sau 60 giây, hoặc Owner chưa đăng nhập xong sau 10 phút.

Đường dẫn, mã và khóa không vào nhật ký. Admin chỉ nhận đường dẫn tới đúng tên miền `login.host` và tài khoản đã che. Lời báo lỗi của CLI chỉ nằm trong nhật ký, đã lọc khóa và tài khoản; trang hiện câu do hệ thống viết.

`add-vendor.sh` có hai bước: tải chương trình và đối chiếu mã kiểm (gói npm thì cài trong hộp cát), rồi đăng nhập và lấy danh sách model. Đủ cả hai thì thư mục mới vào chỗ và Admin hiện model ngay, không có lượt chạy thử. Hỏng hoặc hủy thì vendor đang dùng giữ nguyên. Vendor đang xử lý ticket thì script không chạy. Owner thử bằng **Kiểm tra khả dụng**: với vendor khác Codex, Agent phải chạy một lệnh và chụp một trang Microbig. Khi hỏng, `model-check.json` chỉ ghi model và một trong các mã `quota`, `login`, `timeout`, `result`, `picture`.

Mỗi lượt Agent nhận một bản sao riêng của đăng nhập và bỏ những gì CLI ghi thêm. Vì vậy chỉ dùng được đăng nhập không tự đổi sau mỗi lần dùng: khóa API, khóa `setup-token`, refresh token của Google.

Root cũng chạy được script trong terminal:

| Lệnh | Việc |
|---|---|
| `add-vendor.sh TÊN` | Như Admin, với vendor có mô tả trong `vendors/` hoặc nhà cung cấp có trong `providers.json` |
| `add-vendor.sh TÊN MÔ_TẢ.json [THƯ_MỤC]` | CLI bất kỳ, từ mô tả tự viết; thêm thư mục khi chương trình không tải về được. Sau đó vendor có hàng riêng trên Admin |
| `add-vendor.sh bot-key` | Chép khóa DeepSeek mới của bot sang kết nối DeepSeek, chỉ khi kết nối đó dùng khóa của bot. `microbig-bot-key.path` tự gọi khi khóa đổi |
| `add-vendor.sh remove TÊN` | Gỡ; từ chối khi GĐ1, GĐ2, GĐ3 (cả ô dự phòng) hoặc Code Repro còn chọn model của vendor đó |

Mã thoát 10 nghĩa là dòng cuối dành cho người dùng, Admin hiện nguyên dòng đó.

| Trường của `vendor.json` | Ý nghĩa |
|---|---|
| `label` | Tên hiện trên Admin; bỏ trống thì lấy tên thư mục, viết hoa chữ đầu |
| `npm`, hoặc `download` và `checksum` | Nguồn chương trình: gói npm kèm phiên bản, hoặc liên kết https kèm `sha256:…` hay `sha512:…` |
| `login` | `keys`: biến môi trường nhận khóa và phần đầu của khóa. Hoặc `command`: lệnh đăng nhập, kèm `host` (tên miền của trang đăng nhập), `terminal` (CLI cần màn hình terminal), và `keep` (mọi tệp CLI cần để nhận ra đăng nhập, kể cả tệp rỗng) hoặc `token` (biến môi trường và mẫu của khóa CLI in ra). `hint`: câu hướng dẫn |
| `command`, `stdin`, `files` | Cách gọi CLI, nội dung đưa vào, tệp cấu hình đặt trong thư mục home của phiên. Chỗ thay: `{program}`, `{provider}`, `{model}`, `{effort}`, `{variant}` (`#medium`, rỗng khi model không có mức), `{prompt}`, `{work}`; máy chủ MCP theo dạng `{mcp}`, `{servers}` hoặc `{local}` (OpenCode) |
| `output` | `claude` (Claude Code, Qwen Code), `antigravity`, `opencode`, `codex`, hoặc `text` cho CLI khác. Với `text`, Admin chỉ thấy đang chạy và kết quả, không thấy từng bước |
| `chat` | Cách gọi CLI khi chỉ cần một câu trả lời, không có công cụ: `command`, `stdin`, `files` như trên, và `pictures`: `blocks` (ảnh nằm trong tin nhắn), `files` (tham số `--file`) hoặc `read` (CLI tự mở từng ảnh). Không có `chat` thì GĐ1 không gọi được vendor đó |
| `models`, `list` hoặc `catalog` | Model kèm mức `low`, `medium`, `high`, để trống khi model không có mức; lệnh hỏi CLI danh sách model của tài khoản; hoặc danh mục công khai theo dạng của OpenCode, chỉ lấy model gọi được công cụ và xem được ảnh |

Ví dụ một địa chỉ chuẩn OpenAI không có trong danh sách, chạy qua Qwen Code:

```json
{
  "npm": "@qwen-code/qwen-code@0.31.1",
  "login": {"hint": "Khóa API của nhà cung cấp.", "keys": {"OPENAI_API_KEY": ""}},
  "command": ["env", "OPENAI_BASE_URL=https://api.example.com/v1", "{program}/node_modules/.bin/qwen", "--auth-type", "openai",
    "--model", "{model}", "--output-format", "stream-json", "--yolo"],
  "files": {".qwen/settings.json": "{\"general\":{\"enableAutoUpdate\":false},\"model\":{\"generationConfig\":{\"maxRetries\":1}},\"mcpServers\":{servers}}"},
  "output": "claude",
  "models": {"ten-model": ["medium"]}
}
```

Tên model gồm chữ, số và `. _ - : / @ ~`, tối đa 90 ký tự. Nên giới hạn số lần CLI tự thử lại: Qwen Code để mặc định thì sau 9 phút vẫn chưa báo hết hạn mức. Hệ thống chỉ chuyển sang model ở ô dự phòng; đề xuất đã lập giữ model chính của nó. GĐ2 của Nexora chạy bản riêng, xem bên dưới.

**DeepSeek bằng khóa của bot.** Hàng DeepSeek trên Admin có thêm cách `bot` khi `/etc/tg-triage/secrets/model-key.json` có `scope` bắt đầu bằng `deepseek|https://api.deepseek.com`. Admin không đọc khóa: `add-vendor.sh` chạy bằng root, nhận câu trả lời `bot`, chép khóa vào `login/env` và đặt dấu `login/bot`. Kết nối bằng khóa khác thì dấu này mất và `bot-key` không đụng tới. Danh mục công khai hiện cho `deepseek-flash`; model chỉ đọc chữ không được liệt kê.

**Vendor cho GĐ1.** Khi model chính là vendor, hoặc khi model chính hết hạn mức và Owner đã chọn vendor ở mục **Khi model chính hết hạn mức**, bot gọi vendor đó qua `/run/tg-vendor-chat/chat.sock`. systemd mở một tiến trình `vendor-chat.mjs` cho mỗi câu hỏi (`tg-vendor-chat.socket`, `tg-vendor-chat@.service`) dưới tài khoản dịch vụ của vòng Agent, không đọc được dữ liệu của bot. Chỉ bot và `tg-triage-secretd` mở được socket.

| Phía | Việc |
|---|---|
| `vendor_chat.py` (GĐ1) | Đứng vào chỗ kết nối App Server trong `bind_decide_chat`, nên lời dẫn, vòng công cụ của Listener, giới hạn và bộ kiểm giữ nguyên. CLI không bị ép theo schema, nên schema đi kèm câu hỏi và Listener kiểm kết quả |
| `vendor-chat.mjs` | Nhận một dòng JSON (`model`, `effort`, `prompt`, `images`, `seconds`), gọi CLI trong hộp cát theo `chat`, trả một dòng `text`, `thinking`, `usage` hoặc `error` (`rate_limited`, `auth`, `unsupported`, `transient`). Bên gọi rời đi thì CLI dừng. Thư mục tạm bị xóa sau mỗi câu |

Mỗi model vendor có bộ ngắt mạch riêng và không tính vào hạn mức chung với Code Repro. Một câu tối đa 120 giây, một lượt tối đa 180 giây. Lựa chọn nằm ở `assistant-limits`: `connection` là `vendor`, `model` dạng `vendor:model`, `effort` bắt buộc. `app_server` cũng được nhận, và chỉ được gọi khi model chính là vendor. Tệp này chỉ GĐ1 đọc. Model chính nằm ở `assistant-models.primary`, có hiệu lực sau khi thử và ghi nhật ký như model Codex (`ANSWERS_CHAT`). Khi model chính là vendor, GĐ1 không giữ chỗ trên hạn mức Codex; hạn mức của vendor đó nghỉ riêng trong `_vendor_quotas`.

**Vendor cho Code Repro.** `codex-model` nhận `vendor:model mức` ở cả hai bên dấu `|`. `repro_app_server.py` chỉ mở kết nối của model nào khi cần tới nó (`_ByModel`): Codex qua App Server, vendor qua `vendor_chat.connect`. Model chính báo `rate_limited` hoặc `auth`, hay vendor báo thêm `invalid_endpoint` hoặc `unsupported`, thì ca chuyển sang model dự phòng. Mỗi lượt của vendor tối đa 120 giây, mỗi ca 300 giây. `vendor_quota(model)` cho từng model nghỉ 15 phút sau các lỗi đó. `RouteReader.next_taker` cho biết ai sẽ nhận ca kế tiếp, nên hàng đợi chỉ chờ khi không ai nhận được. `model_usage` ghi tên vendor.

**Vendor cho GĐ2 Nexora.** Khi đã lưu bộ model chung, `options()` của `gd2-runner.mjs` lấy hai ô `analysis` và `analysis_fallback`; phần dưới về `assistant-models` chỉ còn đúng tới lúc đó. `assistant-models` nhận `connection: vendor` ở cả hai ô. `gd2-runner.mjs` chạy ô `primary`, lỗi thì chạy ô `fallback`; hai ô trùng model hoặc ô đầu đã là Flash thì không chạy lại. Worker Python cũ (`gd2_cases.py`) từ chối model chính của vendor. Với vendor, runner gọi `runAgent` trong `microbig-sandbox.sh` với hai tùy chọn mới: `--pass TỆP ĐƯỜNG_DẪN` chép phiên đăng nhập QA vào thư mục riêng trong hộp cát qua bộ mô tả tệp, không qua tham số tiến trình; `--see ĐƯỜNG_DẪN` cho đọc mã nguồn, CodeGraph và skill. `GD2_VENDOR_SEES` và `GD2_VENDOR_SANDBOX` đổi được hai mặc định này. Trước khi đăng, `RESULT.md` có khóa hoặc token thì bị từ chối.

`vendor_tool_probe` thử vendor ở cả hai ô: một lượt gọi công cụ và một kết luận, qua đúng `chat.sock`. Lượt thử không mở trình duyệt.

**Cài cho Nexora.** `agentfleet_deploy.py` không cài `/opt/agentfleet/gd2/native`. Chép `AGENT.md`, `gd2-runner.mjs`, `codex-agent.mjs`, `flash-agent.mjs`, `mcp-client.mjs`, `publish.mjs`, `stage-settings.mjs`, `vendor-agent.mjs` (0644) và `microbig-sandbox.sh` (0755), giữ bản cũ, rồi khởi động lại `tg-gd2-native.service`. `/opt/agentfleet/gd2/microbig` cũng cần bản mới của `stage-settings.mjs`, `vendor-agent.mjs`, `microbig-gd2.mjs`, `microbig-gd3.mjs`, `microbig-sandbox.sh`, `gd2-runner.mjs` và `add-vendor.sh`. `add-vendor.sh` cũ báo lỗi khi ô dự phòng là `null`, nên phải cài trước lần lưu bộ chung đầu tiên. Cài hai thư mục này trước gói Listener: runner cũ gặp lựa chọn vendor sẽ gửi tên model đó tới DeepSeek và hỏng. Chép thêm `microbig-bot-key.path` và `microbig-bot-key.service` vào `/etc/systemd/system` rồi bật unit `.path`. Sau khi cài, Owner kết nối DeepSeek một lần trong Admin.

**Bảng model của Admin.** `createModelUnit` trong `app.js` vẽ ba hàng theo việc: đọc tin và viết ticket, tìm bước tái hiện lỗi, phân tích và sửa lỗi. Mỗi phần vẫn gửi tới nơi cũ: `assistant-models` cùng `assistant-limits` (hàng đầu), `codex-model` qua dịch vụ ghi key, còn model của GĐ2 và GĐ3 qua `/api/agent-reports/models`. Khi bộ chung chưa được lưu lần nào, hàng cuối có nút **Dùng chung cho mọi dự án**. Trang gửi lần lượt và đợi kết quả từng hàng, vì dịch vụ ghi key chỉ nhận một việc một lúc. Mật khẩu nằm trong bộ nhớ trang tới khi lượt lưu kết thúc. Hàng cuối lưu xong thì trang gửi tiếp `check` với `revision` mới.

**Chỉ thử ô vừa đổi.** Dịch vụ ghi key tự so lựa chọn mới với bản đang lưu, không tin trang: `_untried` cho `assistant-models` và `assistant-limits`, `in_use` trong `_run` cho `codex-model`. Giống hệt bản đang lưu thì thử tất cả; không đọc được bản đang lưu cũng thử tất cả. Model chính của Assistant chỉ được bỏ qua khi trùng `active_assistant_choice()`, vì cặp lưu dự kiến chưa từng chạy. Ô tin có ảnh vừa đổi luôn được thử với ảnh, kể cả khi trùng model của ô tin chữ. Quay về của Assistant theo cùng quy tắc. Với GĐ2 và GĐ3, trang gửi `check` kèm `only` (danh sách ô, chỉ ô có model); `microbig_models.change` kiểm, `check_by_job` chỉ giao các ô đó; thiếu `only` thì thử cả bốn. Bỏ ô dự phòng thì lưu ngay, không thử.

**Kho chung.** `modelEntries()` là một danh sách duy nhất, lấy từ danh mục của `microbig-models.service`, cho mọi ô. Kết nối `deepseek` trực tiếp của bot chỉ còn hiện ở các ô dự phòng khi DeepSeek chưa được kết nối, hoặc ở ô đang lưu nó. Router chỉ hiện nếu đang được lưu. Trang chặn hai trường hợp: hai ô của một việc trùng model, và Codex dự phòng cho Codex khi hết hạn mức.

**Chạy thử** ô dự phòng của GĐ1 hỏi vendor qua đúng đường này: hợp đồng quyết định, dữ kiện nhóm và, với ô tin có ảnh, màu của hai ảnh ngẫu nhiên theo thứ tự. Các câu chạy cùng lúc; hỏng câu nào thì không lưu.

`providers.json` giữ một mô tả chung cho OpenCode và danh sách `"mã": ["tên", "BIẾN_KHÓA"]`, 20 nhà cung cấp hay dùng đứng đầu. Có trong danh sách khi chỉ cần một khóa và có ít nhất một model gọi được công cụ, xem được ảnh. Anthropic đã có hàng Claude; nơi cần nhiều thông tin như Amazon Bedrock hay Azure chưa nối được bằng cách này. Khi nâng OpenCode, lập lại `providers` từ `catalog` bằng `jq -f`:

```jq
def usable: .type == "chat" and .status != "deprecated" and .capabilities.tools.supported == true
  and any(.modalities.input[]?; startswith("image")) and any(.modalities.output[]?; . == "text");
["openrouter", "google", "openai", "xai", "deepseek", "moonshotai", "zai", "alibaba", "minimax", "mistral", "xiaomi",
 "groq", "cerebras", "togetherai", "fireworks-ai", "huggingface", "nvidia", "vercel", "github-copilot", "opencode"] as $first
| [to_entries[] | .value as $p | (if .key == "google" then ["GEMINI_API_KEY"] elif .key == "zenifra" then $p.env[:1] else $p.env // [] end) as $keys
   | select((.key | test("^[a-z][a-z0-9-]{0,30}$")) and .key != "anthropic" and ($keys | length) == 1 and any($p.models[]; usable))
   | {key, value: [$p.name, $keys[0]]}]
| sort_by(.key as $id | ($first | index($id)) // 999, (.value[0] | ascii_downcase)) | from_entries
```

OpenCode tự thử lại không giới hạn, nên runner dừng nó ở lần thử thứ 8 hoặc khi dịch vụ hẹn quá 2 phút, rồi báo đúng lỗi của dịch vụ.

## 7. Admin API

| Phương thức, đường dẫn | Trả về | Ghi chú |
|---|---|---|
| `GET /api/delivery` | `{configured, stale, overview, csrf_token}` | `configured:false` khi cờ tắt, không đọc đĩa |
| `GET /api/delivery/tickets/{n}` | `view/tickets/{n}.json` và bản vá từ `inbox/` | `404` nếu không có |
| `GET /api/delivery/history` | `view/history.json` | |
| `GET /api/agent-reports/{n}/progress` | `{number, state, gd2, gd3}` | Đọc tối đa 4 MB mỗi tệp, 150 bước; chỉ trả trường đã chọn, cắt độ dài, lọc bí mật. Tệp hỏng trả `null`, không làm hỏng báo cáo. `running` mà việc đã có kết quả hoặc đã hủy thì trả `failed` |
| `GET /api/agent-reports/{n}/before.png`, `after.png`, `live.png` | Ảnh PNG | Tên việc lấy từ báo cáo và phải đúng số ticket |
| `POST /api/agent-reports/{n}/decision` (đang có) | Thêm `delivery: bool` trong kết quả khi yêu cầu có `delivery` | Khóa tùy chọn `delivery: true` chỉ đi với `approve`, chỉ trang đã nêu phạm vi GĐ3 mới gửi. Không có khóa: như trước |
| `POST /api/agent-reports/{n}/decision` với `action=cancel` | `202` khi ghi được quyết định duy nhất. `409` nếu bị khóa, đã nhận hoặc chưa xác nhận được thu hồi | Cho phép `confirm_password` theo phiên 30 phút. Không cần `revision`, bỏ qua nếu gửi đúng định dạng. Không nhận `note` hoặc `delivery`. Xem mục 6.10 |
| `GET /api/agent-reports` (đang có) | Thêm `order`, `csrf_token` khi Admin ghi được `decisions/`, `actions`, `answerable`, `can_cancel` khi phù hợp và `line: {stage, running}` cho ticket mà GĐ2 hoặc GĐ3 đang có việc | `stage`: `gd2`, `gd3`. `running` lấy từ tiến trình GĐ2 hoặc tệp `.started` của GĐ3 |
| `POST /api/agent-reports/confirm-end` | `204` | Kết thúc ngay thời gian dùng lại mật khẩu của phiên này. Kiểm phiên, Origin, CSRF; không có body |
| `POST /api/agent-reports/order` | `{order}` | Body đúng `order` và `seen` (thứ tự trang đang thấy), mỗi danh sách tối đa 100 số khác nhau, ticket phải có báo cáo. Kiểm phiên, Origin, CSRF; **không cần mật khẩu** vì không cấp quyền, không khởi chạy và hoàn tác được. `409 order_changed` khi `seen` không còn đúng |
| `GET /api/agent-reports/stages` | `{configured, projects, csrf_token}` | `projects`: theo dự án (`legacy`, `1498903305`), mỗi giai đoạn `true` hoặc `false`. Chỉ có giai đoạn mà dự án có chương trình chạy |
| `POST /api/agent-reports/stages` | `{projects}` sau khi ghi | Body đúng `project`, `stage`, `on`, `confirm_password`. Kiểm phiên, Origin, CSRF và luôn cần mật khẩu, không dùng thời gian xác nhận 30 phút. `GET /api/agent-reports` có thêm `off` khi có giai đoạn đang tắt |
| `GET /api/agent-reports/vendors` | `{configured, vendors, providers, job, csrf_token}` | `configured:false` khi chưa cài phần kết nối. `job` là lượt đang chạy hoặc vừa xong; trang hỏi lại 1,5 giây một lần khi lượt còn chạy |
| `POST /api/agent-reports/vendors` | `202` và cùng nội dung | `action`: `connect` (`vendor`, `way`, `key`) và `remove` (`vendor`) cần `confirm_password`; `answer` (`job`, `turn`, `text`) và `cancel` (`job`) chỉ có tác dụng với lượt đang chạy nên không cần. Phiên, Origin và CSRF kiểm như mọi lệnh. Lỗi riêng: `400 bad_format`, `409 busy`, `job_expired`, `job_not_found`, `503 helper_unavailable` |
| `POST /api/delivery/commands` | `202 {accepted, command_id, revocation, inflight}` (`revocation`: `confirmed`, `pending`, hoặc `null` với lệnh cấp quyền) | Body tối đa 8192 byte |

**Lọc theo dự án.** `GET /api/gd2/progress?board=1` trả danh sách mã và tên dự án từ `admin_sources`, tên dự án gốc, mã dự án báo cáo, tình trạng đọc danh mục và tối đa 50 thẻ GĐ2 của dự án gốc. Mỗi thẻ chỉ có số ticket, trạng thái, tóm tắt đã che thông tin nhạy cảm và thời điểm cập nhật. Không gửi token hay cấu hình dự án. Ô chọn trên bảng và thanh bên dùng chung `activeProjectId`. Thẻ của dự án gốc dùng khóa `legacy-N` và chỉ đọc `GET /api/gd2/progress/N?project=legacy`. Địa chỉ cũ `#agent-reports/N` vẫn mở đúng ticket Microbig. Không có lệnh ghi theo số ticket của dự án khác.

**Bảng ticket.** Danh sách GĐ3 trả thêm `cancel_reason` và `open_pr`. Bảng ghép các nguồn Microbig theo số ticket, ưu tiên `cancelling` và `cancelled` ở **Đã hủy**. **Đã xác nhận** giữ `queued` và hàng GĐ3 chưa có `.started`. Một đích thả tương ứng đúng một lệnh. Cột xác nhận chạy `approve` hoặc bước duyệt đang chờ trong `approve_patch`, `create_pr`, `approve_head`, `merge`, `approve_send`. Các bước `refresh`, `answer`, `rework` thuộc **Đang phân tích và sửa**. Giữ đích cũ của **PR và triển khai** và **Xong**. Menu lấy cùng danh sách, bỏ lệnh trùng rồi thêm phần xếp hàng. Lấy lại chi tiết trước khi mở hộp xác nhận. Không tự đổi lệnh nếu báo cáo vừa đổi.

**Nhóm thẻ.** `boardSelection` chứa khóa theo dự án và số ticket. `boardGroup` lấy giao các cặp thao tác và cột đích. Một thẻ bị khóa thì cả nhóm bị khóa ở bước đó. Nếu thẻ rời bảng hoặc mất hết khả năng thao tác, bỏ lựa chọn và báo cho Owner. Chỉ xếp nhóm khi mọi thẻ cùng một hàng chờ. `placeInLine` giữ thứ tự tương đối và vị trí của các ticket ngoài hàng, gửi một yêu cầu `order` kèm `seen`.

Đọc lại đúng dự án và số của từng thẻ trước khi mở một hộp xác nhận. Kiểm tra cả nhóm trước lần ghi đầu tiên, chặn PR trùng khi duyệt head hoặc merge. Gửi lần lượt qua API từng ticket với CSRF, dữ liệu và phiên bản tương ứng. Hủy vẫn theo ticket. Chỉ gửi mật khẩu đã nhập cùng lệnh đầu, các lệnh sau dùng phiên xác nhận của máy chủ. Kiểm tra lại từng bước trước khi gửi. Nếu có lỗi, dừng tại thẻ đó, nêu những lệnh đã được chấp nhận và không tự gửi lại.

Sáu cột dùng một hàng CSS Grid với `scroll-snap` ngang và vùng cuộn dọc từng cột. Khung hẹp cho mỗi cột 86% bề rộng. Dải trạng thái dùng `width: fit-content` và `max-width: 100%`, hỗ trợ phím mũi tên, Home, End và `aria-current`. Khi vẽ lại giữ vị trí của dải, bảng và từng danh sách. Hộp thoại menu nằm trên lớp trên cùng để thoát vùng cuộn. Chỉ hiện thanh đích thả nếu có đích khả dụng bị khuất, cuộn ngang khi kéo chuột sát mép.

**Xác nhận dùng lại.** `_Sessions.confirm` giữ trong RAM, theo phiên và địa chỉ IP, giờ hết hạn = lúc nhập đúng + `CONFIRM_SECONDS` (1800). Dùng không làm kéo dài. Không có token mới ở trình duyệt: cookie phiên `HttpOnly`, Origin và `X-CSRF-Token` vẫn kiểm ở từng lệnh. Chỉ hai nơi dùng: `/decision` của một ticket và `/api/delivery/commands` có `ticket` là số hoặc là `emergency_stop`; ở đó được bỏ `confirm_password`. `set_policy`, `resume`, model, key, tài khoản, hãng AI, dự án gọi `reauthenticate`: thiếu mật khẩu là `400`, nhập đúng không mở thời gian này. Mất khi hết giờ, đăng xuất, hết phiên, khởi động lại Admin, hoặc yêu cầu tới từ IP khác. `GET /api/agent-reports` trả `confirm_seconds` (số giây còn lại) để trang biết khi nào hiện ô mật khẩu; máy chủ vẫn là nơi quyết định.

Body POST đúng 4 trường: `action`, `ticket` (số hoặc `null`), `revision`, `payload`, cùng `confirm_password` khi cần. Kiểm theo thứ tự như `_agent_decision`: phiên, Origin, CSRF, semaphore `delivery_posts` (2), đọc body, xác thực lại (dùng chung bộ đếm khóa tạm), phiên còn hiệu lực, cờ, độ mới của view, `revision`, `action` có trong `actions[]`, schema `payload`. Sau đó mới thu hồi (mục 5.3) và ghi lệnh.

| HTTP | `error` | Khi |
|---|---|---|
| 400 | `bad_request` | Thiếu, thừa trường hoặc sai kiểu |
| 401 | `unauthorized`, `reauth_failed`, `reauth_required` | Hết phiên; sai mật khẩu; không gửi mật khẩu và không còn lần xác nhận nào có hiệu lực |
| 403 | `csrf` | Origin hoặc token sai |
| 404 | `not_found` | Ticket không có, hoặc view thuộc CSDL đã mất |
| 409 | `revision_changed`, `not_allowed`, `disabled`, `stopped`, `stale`, `gate_closed` | Đối tượng đổi, lệnh không hợp trạng thái, GĐ3 tắt, đang dừng, heartbeat quá 180 giây, cổng phát hành đóng |
| 429 | `busy`, `locked` | Semaphore; khóa tạm |
| 503 | `unavailable`, `revoke_failed` | Không đọc, ghi được tệp; không xác nhận được việc thu hồi |

Lệnh và `payload` (không nhận khóa khác):

| `action` | `payload` | `revision` của |
|---|---|---|
| `set_policy` | `{key: enabled\|auto_merge\|auto_send\|ops_alert, value: bool}` | chính sách |
| `emergency_stop`, `resume` | `{}` | chính sách |
| `execute` | `{report_revision}`; giao diện không gọi trực tiếp, Admin ghi sau khi lưu quyết định duyệt đề xuất | ticket |
| `approve_patch` | `{report_revision, patch_sha, main}` | ticket |
| `rework` | `{report_revision}` | ticket |
| `reject_patch`, `recheck`, `stop_ticket`, `resume_ticket`, `verify_source` | `{}` | ticket |
| `create_pr` | `{patch_sha}` | ticket |
| `link_pr` | `{pr}` | ticket |
| `approve_head`, `merge` | `{pr, head_sha, base_sha, tickets: [{number, revision}]}` | từng ticket trong `tickets` |
| `reconcile` | `{op_key, observed: done\|not_seen, message_id?, note}` | ticket |
| `edit_draft` | `{draft_revision, text}` | ticket |
| `approve_send` | `{draft_revision, draft_sha, source_sha}` | ticket |
| `skip` | `{note}` | ticket |
| `self_replied` | `{message_id, note}` | ticket |

`reconcile` với `observed: done` cho PR hoặc merge chỉ được nhận khi worker đọc thấy kết quả trên GitHub. Với lần gửi, Owner nhập `message_id` làm biên nhận; biên nhận ghi nguồn là đối soát tay. `note` tối đa 500 ký tự.

`emergency_stop` được nhận cả khi view cũ hoặc worker chết. `emergency_stop`, `stop_ticket` và tắt công tắc không bị 409 chỉ vì `revision` lệch, vì chỉ thu hẹp quyền. Khi view cũ, giao diện theo Product chỉ còn mở dừng khẩn cấp. `disabled` không áp dụng cho `set_policy` và `emergency_stop`. Khi GĐ3 tắt hoặc dừng chỉ nhận `recheck`, `reconcile`, công tắc và tiếp tục. Mọi lệnh được ghi nhận có dòng audit ở worker, kể cả bị từ chối; lần sai mật khẩu theo cơ chế khóa tạm hiện có.

## 8. FE

### 8.1 Màn GĐ3

- `index.html`: trong `#agent-dashboard` thêm thanh 5 khu (`role="tablist"`), `<select id="delivery-area">` có `label` cho điện thoại, nhãn trạng thái GĐ3, nút Dừng khẩn cấp, dải thông báo, `<dialog id="delivery-confirm">`. Giữ nguyên ID và cấu trúc đang có.
- `app.js`: thêm khối hàm `delivery*` (tải, vẽ tổng quan, thẻ Việc tiếp theo, 5 bằng chứng, hộp xác nhận, công tắc). `renderReports` và `renderAgentReport` vẫn vẽ toàn bộ báo cáo ở khu **Xử lý ticket**; thẻ GĐ3 đặt cạnh, không thay nội dung cũ. Văn bản chỉ qua `textContent`.
- `request()` thêm `/api/delivery/` vào điều kiện `secretPost`.
- `revocation: "pending"`: nói rõ **chưa xác nhận thu hồi**. `inflight` khác rỗng hoặc đang `pending`: yêu cầu đã hoặc có thể đã rời máy phải đối soát. `503 revoke_failed`: không nói là đã dừng.
- Làm mới 15 giây cùng nhịp báo cáo; dừng khi rời màn; kết quả cũ không ghi đè (dùng bộ đếm phiên như hiện có). Vẽ lại không làm mất focus, lựa chọn đang gõ. Mỗi lượt đọc mang nhịp mới của worker nên khu GĐ3 được dựng lại; khi người dùng đang nhấn (chuột, chạm, phím Space) thì hoãn dựng tới khi thả, tối đa 10 giây, để cú bấm không bị mất.
- `configured:false` hoặc `enabled:false`: mở thẳng **Xử lý ticket** (Product 5.3).
- Hộp xác nhận: mở ở đầu, focus tiêu đề (`tabindex="-1"`), không `autofocus` ô nhập, vòng Tab trong hộp, Esc đóng trừ khi đang gửi, kéo ô đang dùng vào tầm nhìn **sau** khi nhận focus, không dùng `scroll-padding` (Product 7.1).
- `app.css`: dùng token sẵn có, mốc 1023px và 767px; Tổng quan hết chiều rộng với lề 16px (điện thoại 12px); không style inline.
- Ô nhập trong hộp xác nhận GĐ3 (`.delivery-confirm .field`) viền `--control-border` để đạt 3:1 (UI07); focus giữ vòng `--ring`, ô nhập ngoài hộp không đổi.

### 8.2 Ô chọn toàn Admin

Theo [Design System](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md) và hình mẫu đã duyệt `a312b584…`.

- `:root` thêm `--control-border` và khoảng đệm cuối; một bộ luật chung cho `select` và ô nhập combobox: bao `.control` với mũi tên CSS, viền `--link` khi trỏ, giữ viền lỗi khi `aria-invalid="true"` cả lúc trỏ và focus, `forced-colors` trả mũi tên gốc, dòng `.control-full` hiện đủ giá trị khi bị cắt.
- Bỏ các luật riêng đè lề và mũi tên: khối `.codex-model-block .field`, lưới 2:1 của cặp model và mức suy luận, `.mb-models select`, mũi tên `#batch-scope`, kiểu bộ lọc nhật ký. Cặp ô xếp một cột theo container query 32rem.
- `app.js`: hàm `wrapControl(select)` và `syncControl(select)` gọi sau mỗi lần thay `option` hoặc gán `value`.

| Nơi | Cách áp dụng | Phải giữ |
|---|---|---|
| `#batch-scope` | Bọc trong HTML | Lọc đúng batch |
| `#project-credential`, `#project-ops` | Thêm nhãn nhìn thấy cho ô Token; lỗi nhóm Ops mất đặt tại ô | Không lộ token; không trùng nhóm nguồn |
| `#mb-analysis`, `#mb-analysis-effort`, `#mb-execution`, `#mb-execution-effort` | Bọc; model "(không khả dụng)" đọc đủ | Kiểm và lưu như cũ |
| Code Repro: `createCodexModelPicker` (bản sao `#codex-model-template`) | Hai combobox và hai select | `role="combobox"`, `aria-activedescendant`, gõ tìm, IME |
| Assistant và workflow khác: `createWorkflowPicker` (`labelField`, `makeLimit`, `makeSlot`, cũng từ `#codex-model-template`) | `wrapControl` khi tạo | "Nhập model" vẫn là Select kèm ô ID riêng; trường ẩn hiện |
| Bộ lọc nhật ký (tạo theo thẻ lượt) | `wrapControl` khi tạo | Giá trị "Tất cả", focus khi làm mới |
| Khu vực GĐ3 trên điện thoại | Bọc | Đổi chỉ điều hướng |

Không đổi `id`, `name`, `value`, sự kiện, endpoint, quyền, thứ tự Tab hay CSP. Đổi lựa chọn không tự lưu. Năm lỗi rà soát phải hết: chữ model chạm mũi tên (320/390), mức suy luận bị cắt và lệch hàng, ô Token tràn ở 320, lỗi nhóm Ops nằm xa ô, tên model cũ dài bị cắt.

Câu trong [Engineering Key & cấu hình, Vòng K](secret-ui-noissue_engineering_261127_v1.0.0.md) ghi Code Repro "có bộ chọn native cho model và mức suy luận" đã được sửa: model là combobox.

## 9. Cấu hình, triển khai, phục hồi

### 9.1 Cờ và cổng phát hành

| Cổng | Nơi đặt | Mặc định | Chặn |
|---|---|---|---|
| `[delivery] enabled` | `listener.toml` | `false` | Toàn bộ GĐ3 ở Admin và Listener |
| `[delivery] telegram_send` | `listener.toml` | `false` | Mọi lần gửi, kể cả tay |
| `github_write` | `/etc/tg-delivery/gates.toml` | `false` | Blob, ref, PR |
| `github_merge` | như trên | `false` | Merge qua GĐ3 |
| Công tắc Owner | `policy/state.json` | tắt | Theo mục 6.1 |

Cổng phát hành do người vận hành đặt khi phát hành, không bật được từ Admin. Kiểm thử đặt `true` chỉ với bản giả. Đợt này **không** mở cổng thật. Worker và intake là unit riêng, **không** được `enable` khi cài. `check-config` in thêm hai khóa `[delivery]`.

### 9.2 Unit

| Unit | Điểm chính |
|---|---|
| `tg-triage-delivery-intake.service/.timer` | `PrivateNetwork=yes`; `BindReadOnlyPaths` như `microbig-review.service`; ghi chỉ `inbox/`; `TimeoutStartSec=60` |
| `tg-triage-delivery.service/.timer/.path` | `User=tgdelivery`; `LoadCredential=github-token`; `ProtectSystem=strict`; `ProtectHome=yes`; `CapabilityBoundingSet=`; `NoNewPrivileges=yes`; `InaccessiblePaths` cho `/var/lib/agentfleet`, `/etc/agentfleet`, `/etc/tg-triage`, `/var/lib/microbig-review`; `IPAddressDeny` các dải mạng riêng và link-local; `MemoryMax=200M`; `TasksMax=16`; `TimeoutStartSec=120` |
| `microbig-gd2.service`, `microbig-gd3.service` | Vòng Agent ở mục 6.10; `User=tglistener`; `ProtectSystem=strict`; không thấy `/var/lib/microbig-delivery`. `microbig-gd2` xung khắc với `tg-gd2-project@1498903305` |
| `microbig-review.service.d/native.conf` | Cho `review.py` đọc riêng thư mục ticket của Microbig |

Client GitHub chỉ cho phép host `api.github.com` với đường dẫn dưới `/repos/PersonalProjectJob/microbig` , URL phiên bản Pages và nhật ký job (GitHub trả liên kết ngắn hạn, chỉ nhận HTTPS tới `*.blob.core.windows.net` hoặc `*.githubusercontent.com`, không gửi token tới đó); tắt proxy môi trường và chuyển hướng; giới hạn kích thước như `review.get`. Mỗi lượt có ngân sách 90 giây; chỉ poll ticket đang chờ CI hoặc triển khai.

Danh tính `tgdelivery` và nhóm `mbdelivery` do người vận hành tạo; `delivery-preflight` chỉ kiểm và gợi ý lệnh (không sửa `deploy/agentfleet_deploy.py`, để đường phát hành đang chạy giữ nguyên). Lệnh này chỉ đọc: tài khoản, nhóm, thư mục, quyền, unit, drop-in, `GET` repo, workflow và branch protection. Preflight **không** chứng minh được quyền ghi.

### 9.3 Quyền GitHub tối thiểu

Fine-grained token riêng, chỉ repo `PersonalProjectJob/microbig`: Contents đọc/ghi, Pull requests đọc/ghi, Actions đọc, Issues đọc, Metadata đọc. Không cấp Workflows, Administration, Secrets. Token đọc của Agent hiện có không dùng cho ghi. Từ 24/12/2026, theo quyết định của Owner, máy chủ dùng chung token này cho GĐ1 và GĐ2 của Microbig, nên Issues cần thêm quyền ghi. Hệ quả: các dịch vụ đó cũng cầm token có quyền ghi mã và PR; hộp cát của Agent vẫn không thấy token. Đổi token thì phải cập nhật cả hai nơi: cấu hình dự án trong Admin và tệp token của GĐ3.

### 9.4 Business DOCS và kiểm chính sách

- Mỗi mốc đổi hành vi thì cập nhật Business DOCS và trace trong cùng mốc.
- Trước P4: thêm **TG-35** theo phương án ở mục 6.7 sau khi Owner duyệt; cập nhật TG-17 (mô tả GĐ3), đối chiếu TG-24, TG-26, TG-28, TG-31, TG-33. `rules/channels.md` **không** sửa: tệp này được nạp lúc chạy và có dấu băm trong gói trợ lý; ngoại lệ ghi tại TG-35.
- `check-telegram-triage-policy.py` hiện đòi đúng TG-01…TG-34: nâng `RULE_IDS`, thông báo lỗi và `test_telegram_triage_policy.py` lên TG-35.
- Tác vụ gửi từ chối chạy khi thiếu `templates/delivery/replies.md`.

### 9.5 Lùi và khôi phục

1. Dừng khẩn cấp, chờ đối soát hết `unknown`.
2. Đóng cổng phát hành, tắt **Bật GĐ3**, `disable --now` hai timer và path.
3. Đặt `enabled = false`, khởi động lại Admin và Listener theo kế hoạch được duyệt.
4. Cần lùi mã: cài lại wheel và `review.py` bản trước, bỏ drop-in, bỏ mục `[delivery]`.

Giữ CSDL, sổ thu hồi và thư mục để audit; không xóa. Không tự revert PR, không chạy lại D1. Sao lưu `delivery.sqlite3` bằng `VACUUM INTO` trước khi nâng cấp. Mất CSDL: GĐ3 khởi tạo ở trạng thái tắt, cảnh báo `store_lost`. Kiểm trên GitHub các PR còn mở rồi mới bật lại; ticket của CSDL cũ không được nhận lại, lệnh và yêu cầu làm lại cũ không chạy. Không cần xóa thư mục nào. Nhật ký gửi của Listener vẫn chặn gửi lại ticket đã gửi.

### 9.6 Cài vòng Agent của Microbig

`listener/gd2-native/install-microbig.sh`, chạy trên máy chủ sau khi Owner cho phép:

| Lệnh | Việc |
|---|---|
| `install` | Giữ một bản gói Listener và `review.py` đang chạy; chép mã vào thư mục riêng, Node 24 chính thức có kiểm mã băm, unit và tmpfiles; thử hộp cát và trình duyệt. **Không bật gì**. Chạy trước khi cài gói Listener mới |
| `enable` | Chạy sau khi cài gói mới, thiếu mã GĐ3 thì từ chối. Chờ lượt duyệt đang chạy xong, thay `review.py`, dừng GĐ2 cũ của Microbig, đánh dấu mọi ticket đang có là đã qua để vòng mới không làm lại và không ghi đè kết quả trên issue, tạo `jobs/`, bật hai dịch vụ. Tạo thư mục ticket của dự án nếu chưa có. Khởi động lỗi thì tự quay lại |
| `rollback` | Dừng hai dịch vụ, đổi tên `jobs/`, trả `review.py` cũ, bật lại GĐ2 cũ. Hai dịch vụ cũ chạy trên bản gói đã giữ, nên không cần lùi gói Listener của phần khác. Ticket đang ở `gd2-unclear` phải chờ bật lại. Thư mục ticket do `enable` tạo thì được cất sang tên khác. Ticket và báo cáo giữ nguyên |

Thư mục `/data/agentfleet/gd2/projects/1498903305` là công tắc của GĐ1 và GĐ2 cũ (`gd2_intake.project_folders`), nên `install` không được tạo nó.

Dịch vụ Admin trên máy chủ đang gắn đè bốn tệp giao diện. Khi cài gói mới phải bỏ phần gắn đè sau khi đã ghép nội dung của nó, nếu không Admin vẫn chạy bản cũ.

Gói đang chạy có tệp chép tay không khớp danh sách của gói, nên công cụ triển khai từ chối cài đè. Cách đã dùng: dựng môi trường mới bên cạnh, chạy đủ test trong đó, dừng dịch vụ, sao lưu CSDL rồi đổi tên hai thư mục môi trường. Lùi là đổi tên ngược lại. `deploy/build_wheel.py` đóng kèm unit và các tệp mà test đọc, để test chạy được từ gói.

GĐ2 của Nexora nằm ở thư mục khác và không bị script này đụng tới. Ngày 24/12/2026 lúc 12:35 đã cài gói và chạy `enable` thật trên máy chủ (QA mục 4.2). Ngay sau đó vòng GĐ2 mới làm lại ticket cũ, vì `enable` khi ấy chưa đánh dấu ticket đang có: kết quả trên #23 bị thay, #25 bị dừng trước khi ghi. Đã đánh dấu 20 ticket cũ trên máy chủ và sửa script. **Chưa chứng minh**: `enable` bản đã sửa và `rollback` trên máy chủ (rollback mới diễn tập với dịch vụ giả), PR, CI, triển khai và phản hồi thật.

## 10. Bảo đảm không hồi quy

| Phần | Bảo đảm | Cách kiểm |
|---|---|---|
| GĐ1, GĐ2, Nexora | Không sửa pipeline, worker, CSDL, mẫu; tác vụ gửi ngoài `tasks`, executor riêng | Bộ test hiện có; ca tiêm lỗi vào tác vụ gửi; so fingerprint kế hoạch ticket |
| Listener khi cờ tắt | Không import `delivery_send` | Test `run()` với client giả; không tạo tệp |
| Agent hiện có | Chỉ thêm đường `.rework.json` có kiểm quyền | `tests/test_agent_reports.py`, `tests/test_microbig_models.py`; báo cáo không đổi byte khi không có quyết định |
| Admin cũ | Chỉ đổi hình thức ô chọn | Ca Select trong QA, `tests/test_admin_static.py` |
| Cấu hình | Không có `[delivery]` thì như cũ | Test `load_config` |

Mốc đối chiếu trước thay đổi (coordinator đo tại mã nền, lưu ngoài Git): **191/191** ca của ba bộ chọn lọc (130 ca GĐ1, GĐ2, Agent; 44 ca phân tuyến, ảnh, Ops; 17 ca Admin trên trình duyệt). Đây **không** phải toàn bộ test suite. Test cũ giữ nguyên; P1.1 chạy toàn bộ suite trên cùng máy trước khi sửa mã.

## 11. Điều kiện trước khi bật thật

- [ ] Token và quyền mục 9.3; ghi thử trên repo thử được Owner cho phép
- [ ] Đọc lại workflow, tên bước, blob `prototype.yml`, branch protection tại đỉnh `main` lúc đó
- [ ] Drop-in Admin cho `decisions/` và các thư mục GĐ3 trên máy chủ
- [ ] Kiểm topic, phiên và hành vi gửi trên nhóm thử, rồi mới đặt `telegram_send = true`
- [ ] TG-35, khung câu, fingerprint được duyệt
- [ ] Preflight đọc đạt; kế hoạch khởi động và mở cổng được Owner duyệt

- [ ] `install-microbig.sh install` đạt phần thử hộp cát trên máy chủ; một ticket thử đi hết GĐ2 và GĐ3 trước khi mở cổng gửi

## 12. Rủi ro, giới hạn và quyết định cần Owner

| Rủi ro, giới hạn | Giảm thiểu |
|---|---|
| Yêu cầu đã claim không gọi về được | Cửa sổ ngắn (gọi trong 5 giây sau claim), Admin báo `inflight`, đối soát |
| `main` tiến giữa lần kiểm và `PUT` merge | Kiểm cha và tree sau merge; sai thì giữ |
| `main` không được bảo vệ, merge tay vượt mọi cổng | Phát hiện khi đọc PR, giữ phản hồi |
| Trang đổi giữa lần đọc cuối và lúc Telegram nhận tin | Đọc ngay trước claim, permit 60 giây, cảnh báo sau gửi |
| Ticket chờ duyệt phản hồi trong lúc bản khác được triển khai thì về "Chưa xác minh triển khai" và có thể ở đó lâu dài; chỉ đọc lại và ghi đối soát | Duyệt sớm hoặc tự gửi; xem quyết định 2 |
| Nhiều PR phải cập nhật nhánh và duyệt lại | Merge tuần tự; nêu rõ lý do chặn |
| Ticket khác sửa cùng tệp và merge sau cũng làm ticket trước bị giữ, vì không phân biệt được với revert | Giữ là an toàn; đọc lại và ghi đối soát |
| Listener, Admin cùng uid | Mount namespace; worker kiểm lại mọi cổng |
| Tin gốc bị xóa giữa lúc kiểm và gửi | Kiểm sau gửi, cảnh báo `reply_mismatch` |
| Đổi CSS dùng chung làm lệch màn cũ | Hình mẫu đã duyệt, ca đo từng trường ở 320–1920 |

Cần Owner quyết định, không chặn việc duyệt tài liệu:

1. **TG-35 và câu mẫu** (mục 6.7): đã duyệt.
2. **Trang đã lên bản mới hơn** trước khi gửi: mặc định giữ, không gửi. Phương án khác (chưa làm): cho gửi khi bản mới chứa `F`, tệp của ticket không đổi và bản mới đủ 5 bằng chứng.

## 13. Checklist triển khai

- [ ] Shared: hợp đồng tệp mục 4 có test schema, quyền, symlink, trùng
- [ ] Shared: cổng quyền có test xen kẽ thu hồi và claim cho cả merge, gửi, làm lại
- [ ] BE: CSDL, state machine, phục hồi, intake, GitHub giả lập, tác vụ gửi giả lập
- [ ] BE: Admin API, `rework_for`
- [ ] FE: 5 khu, hộp xác nhận, ô chọn chuẩn
- [ ] Triển khai: unit, preflight, cổng phát hành, tài liệu lùi
- [ ] Nghiệp vụ: Business DOCS, fingerprint

## 14. Ghi chú khi triển khai mã (v1.0.4)

Các điểm dưới đây làm rõ hoặc khác bản thiết kế đã duyệt. Coordinator kiểm ở P6.3.

| Mục | Mã hiện tại |
|---|---|
| 4.4, 4.6 | Ảnh sổ và vector của permit giữ bộ đếm theo từng ticket trong `tickets{}`, để một PR dùng chung thu hồi được theo mọi ticket |
| 5.3 | Lệnh quá 900 giây chưa được worker nhận thì bị từ chối `expired`, trừ lệnh thu hẹp quyền |
| 5.1 | `releases.ready_at` ghi lúc ticket đủ điều kiện, dùng để xét mô tả có trước tự gửi. Approval merge giữ `base_sha` là đầu `main` lúc kiểm |
| 6.5 | Sau mỗi lần merge, PR khác tạo trước đó bị coi là chưa theo main mới nhất. Owner cập nhật nhánh rồi duyệt lại head; tự merge không nối tiếp các PR đã tạo sẵn |
| 6.4 | Tệp `.rework.json` cùng tên được thay bằng bản mới nhất |
| 6.7 | Worker đọc lại issue khi xét phát hành; nội dung đổi thì giữ `content_changed` và tắt tự gửi |
| 6.8 | Không đổi `flood_sleep_threshold` của client dùng chung. Giới hạn tốc độ Telethon tự chờ quá thời hạn 20 giây thì ghi `unknown`, không gửi lại |
| 6.8 | Nhật ký gửi là `delivery-send.sqlite3` và route là `project-routes.json` trong thư mục dữ liệu của Listener |
| 7 | `pr[]` của ticket có thêm `url`, `checked` để giao diện không tự ghép địa chỉ, và `differs[]`: tệp của PR khác bản vá đã duyệt áp lên đỉnh `main`; hộp merge nêu rõ, không chặn merge |
| 6.5 | Ticket có nhiều PR: sau khi một PR merge, ticket quay về đọc các PR còn lại; approval của một PR còn lại đủ để giữ `merge_queued` |
| 6.6 | PR cuối đã xác minh mà PR trước chưa: ticket ở `content_wait` (`earlier_unverified`) và nêu PR còn thiếu |
| 6.6 | Ghi đối soát `deploy:{merge_sha}` có ở mọi ticket `deploy_unverified`, kể cả khi không còn giữ `deploy_slot` |
| 6.5 | Lượt `deploy_slot` còn giữ vì triển khai lỗi, hoặc chờ quá hạn cảnh báo (chưa thấy run sau 5 phút, run quá 35 phút): Ghi đối soát có ở mọi trạng thái của ticket, để một PR hỏng không khóa mọi merge. Đối soát chỉ giải phóng lượt, không đổi thành đã triển khai |
| 4.3 | Sổ thu hồi hỏng thì cả gửi và merge đều dừng. `state.json` mất hay hỏng thì GĐ3 tự tắt (mục 4.3), thay cho cách dựng lại của bản v1.0.3 |
| 6.4 | Run CI của PR phải đúng cả `workflow_id` và đường dẫn workflow |
| 8 | GitHub trả 401 hoặc 403: `capabilities.github_denied`, dải "Thiếu quyền GitHub", bỏ nút tạo PR và merge cho tới khi một lượt đọc thành công; không đổi `revision` |
| 8.1 | `configured:false` thì giao diện Báo cáo Agent như trước khi có GĐ3, không hiện thanh khu vực |
| 8.2 | Cặp model và mức suy luận xếp một cột khi hẹp dưới 32rem; test giao diện cũ về bố cục hai cột ở 390px được đổi theo bản đã duyệt |
| 9.1 | `gates.toml` có thêm `workflow_blob` (blob SHA của workflow đã kiểm); thiếu thì không coi là đã triển khai |
| 8 | Admin hiển thị kiểm tin gốc ba trạng thái: chờ, đạt (`code=ok` kèm hash hợp lệ), lỗi (nêu mã). Đóng hộp xác nhận trả focus về đúng điều khiển đã bấm, kể cả khi trình duyệt không tự focus nút |
| 9.3 | `delivery-preflight` đòi đúng chủ, nhóm, quyền của từng thư mục như tmpfiles, đúng ba đường ghi của drop-in Admin và chủ của `decisions/`. Preflight chỉ đọc, không sửa |
| 9.2 | Unit: `tg-triage-delivery-intake.{service,timer}`, `tg-triage-delivery.{service,timer,path}`, `tg-delivery-tmpfiles.conf` và drop-in `*.service.d/delivery.conf`. Cài nhóm trước drop-in; gỡ drop-in trước khi xóa nhóm |

## Related Documents

- [Master GĐ3 Microbig](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md)
- [Product GĐ3 Microbig](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md)
- [Design System Select và Combobox](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md)
- [QA GĐ3 Microbig](../03-qa/microbig-delivery-noissue_qa_261223_v1.0.0.md)
- [Tasks GĐ3 Microbig](../04-tasks/microbig-delivery-noissue_tasks_261223_v1.0.0.md)
- [Business DOCS Telegram triage](../01-product/telegram-triage-noissue_business_261015_v1.0.0.md)
- [Hướng dẫn agent tiếp nhận](../../listener/AGENTS.md)

## Changelog

| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---|---|---|---|---|---|---|
| v1.0.33 | 2026-12-26 | 18:54 | Codex / AlexChu | Ghi rõ cách lấy thao tác chung, xác nhận từng ticket trong nhóm và chèn nhiều thẻ vào hàng chờ bằng một lần lưu. | Chờ duyệt | Review |
| v1.0.32 | 2026-12-26 | 09:27 | Codex / AlexChu | Mục 6.10 và 7 bổ sung quyền dừng theo ticket, kiểm đúng issue trước khi đóng, ưu tiên hủy khi có tranh chấp và bảng sáu cột lọc theo dự án. | Chờ coordinator | Review |
| v1.0.31 | 2026-12-26 | 01:05 | Claude Code | Mục 6.10: chỉ chạy thử ô vừa đổi (`secretd._untried`, `in_use`, trường `only` của lần thử GĐ2, GĐ3). | @AlexChu (“lưu bên nào thì chỉ chạy test bên đó, không chạy cả 2”) | Review |
| v1.0.30 | 2026-12-26 | 00:45 | Claude Code | Mục 6.10 và 7: bộ model chung của GĐ2 và GĐ3 cho mọi dự án, model dự phòng, công tắc giai đoạn theo dự án (`stage-settings.mjs`, `stage-switches.json`, `/api/agent-reports/stages`). | @AlexChu (“gom 2 phần đó thành 1 không phân chia dự án. chỉ là cờ bật tắt apply theo giai đoạn của dự án trong menu DỰ ÁN”) | Review |
| v1.0.29 | 2026-12-25 | 23:20 | Claude Code | GĐ3 ghi token từng phiên vào `gd3-usage.jsonl`; Admin gộp batch, lượt và chi phí của mọi dự án. | @AlexChu (“Cần đồng bộ dữ liệu tính năng cho các dự án để tôi có thể overview”) | Review |
| v1.0.28 | 2026-12-25 | 22:30 | Claude Code | Mục 7: xác nhận dùng lại 30 phút cho các bước của ticket (`_Sessions.confirm`, `confirm_seconds`, `POST /api/agent-reports/confirm-end`, lỗi `reauth_required`). | @AlexChu (“cần phải có token time để quản lý phiên”) | Review |
| v1.0.27 | 2026-12-25 | 21:00 | Claude Code | Mục 6.10 và 7: Owner xếp thứ tự Agent nhận việc của Microbig (`queue-order.json`, `POST /api/agent-reports/order`). | @AlexChu (“triển khai kéo thả”) | Review |
| v1.0.26 | 2026-12-25 | 17:50 | Claude Code | Tài khoản Codex và các hãng khác nằm chung một danh sách ở trang AI & Provider; đổi tên trong mục Kết nối trên Admin. Mục 6.10: mức đã dùng của tài khoản Codex (`codex_quota.py`, `tg-codex-quota`) và của các hãng khác (`vendor_quota.py`, `tg-vendor-quota`). | @AlexChu (“gom phần tài khoản CODEX vào AI & Provider”, “tham khảo bố cục của Orca”, “bổ sung thêm phần theo dõi Quota”, “các provider khác cũng cập nhật quota”, “đã có nút cập nhật thủ công chưa?”) | Review |
| v1.0.25 | 2026-12-25 | 17:10 | Claude Code | Mục 6.10: kho model chung cho mọi ô, vendor làm model chính hoặc dự phòng cho GĐ1, GĐ2 Nexora và Code Repro; DeepSeek bằng khóa của bot (`bot`, `bot-key`, `microbig-bot-key.path`); tùy chọn `--pass`, `--see` của hộp cát; bước cài cho Nexora. | @AlexChu (“không setup đc vendor đã connect”, “cần thống nhất kho chung của AI & Provider”) | Review |
| v1.0.24 | 2026-12-25 | 15:00 | Claude Code | Mục 6.10: model của Microbig là một hàng trong bảng model chung của Admin; lưu xong tự gửi `check`. API `/api/agent-reports/models` không đổi. | @AlexChu (“hiện tại mỗi nơi có 1 setup riêng rất khó sử dụng”) | Review |
| v1.0.23 | 2026-12-25 | 10:25 | Claude Code | Mục 6.10: GĐ1 gọi vendor đã kết nối khi Codex hết hạn mức (`vendor_chat.py`, `vendor-chat.mjs`, `tg-vendor-chat.socket`), trường `chat` của mô tả vendor. | @AlexChu (“hiện tại phần dự phòng chỉ chọn được DEEPSEEK trong khi đó còn có các provider khác được connect như antigravity”, “giống như solution của ORCA”) | Review |
| v1.0.22 | 2026-12-25 | 00:30 | Claude Code | Mục 6.10: kết nối vendor trên Admin theo luồng của Orca (`vendor_connect.py`), thêm 280 nhà cung cấp qua OpenCode, bỏ lượt chạy thử khi kết nối; **Kiểm tra khả dụng** thử cả trình duyệt và nêu lý do hỏng. Mục 7: API kết nối. | @AlexChu (“thực hiện như Orca để đơn giản hóa”, “không giới hạn claude, codex, antigravity”) | Review |
| v1.0.21 | 2026-12-24 | 19:03 | Claude Code | Mục 6.10: nạp thêm vendor Agent (Claude, Antigravity, CLI bất kỳ) cho GĐ2 và GĐ3 của Microbig; hộp cát, giới hạn và chờ hạn mức áp dụng cho mọi vendor. | @AlexChu (“từ branch này tách nhánh để tôi có thể nạp thêm vendor ví dụ như Antigravity hoặc claude hoặc bất kỳ 1 vendo nào”) | Review |
| v1.0.20 | 2026-12-24 | 17:58 | Claude Code | Mục 6.10: GĐ2 tự chờ khi hết hạn mức Codex, không trừ lượt, chạy lại khi có hạn mức hoặc khi đổi tài khoản. | @AlexChu (“ok sửa để GĐ2 tự chờ khi hết hạn mức”) | Review |
| v1.0.19 | 2026-12-24 | 15:17 | Claude Code | Nhận cả hai kiểu merge của GitHub; đọc lại merge khi Owner bấm Kiểm tra lại. GĐ2 có kết quả “chưa cần sửa mã” và câu trả lời có sẵn; Admin nêu rõ việc tiếp theo. | @AlexChu (“ok cài, #48 và #47 thiếu hướng để admin theo tác tiếp theo”) | Review |
| v1.0.18 | 2026-12-24 | 14:21 | Claude Code | Mục 6.10: Owner trả lời GĐ2 ngay trên Admin. Đã cài trên gw-01 lúc 14:20. | @AlexChu (“cần thêm thông tin nhưng không có input để admin ra lệnh”) | Review |
| v1.0.17 | 2026-12-24 | 14:14 | Claude Code | Mục 6.10: chạy lại `test:unit` một lần. Các bản sửa v1.0.14 và v1.0.16 đã cài trên gw-01 lúc 14:11. | @AlexChu (“GĐ3 phát sinh lỗi”) | Review |
| v1.0.16 | 2026-12-24 | 14:06 | Claude Code | Mục 6.10: mở `scripts/`, `tests/` có giới hạn; dọn thư mục làm việc sau mỗi lượt GĐ3. | @AlexChu (“triển khai cài đặt bản vá như đề xuất”) | Review |
| v1.0.15 | 2026-12-24 | 13:59 | Claude Code | Mục 6.10: Admin hiển thị kết quả GĐ2 dễ đọc. | @AlexChu (“fix trước hiển thị này cho dễ hiểu và dễ đọc”) | Review |
| v1.0.14 | 2026-12-24 | 13:50 | Claude Code | Mục 6.10: sửa luật đường dẫn của `PLAN.json`, nêu lý do từ chối. Chưa cài trên gw-01. | Chờ @AlexChu | Review |
| v1.0.13 | 2026-12-24 | 13:32 | Claude Code | Mục 9.3: Owner cho GĐ1 dùng chung token GĐ3. | @AlexChu (“ok, sửa bản ghi và đổi token luôn đi”) | Review |
| v1.0.12 | 2026-12-24 | 13:15 | Claude Code | Mục 6.10: Agent nhận nguyên văn tin gốc và tin bổ sung. | @AlexChu (“ok sửa”) | Review |
| v1.0.11 | 2026-12-24 | 13:05 | Claude Code | Cổng ghi GitHub đã mở sau khi kiểm token đạt; cổng merge vẫn đóng. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.10 | 2026-12-24 | 12:55 | Claude Code | Mục 9.6: cách cài gói bằng môi trường mới rồi đổi chỗ, `enable` bỏ qua ticket cũ, kết quả cài thật trên máy chủ. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.9 | 2026-12-24 | 10:19 | Claude Code | Gỡ vòng cũ của `review.py` và worker GĐ2 theo dự án; công tắc, kiểm tra model, script giữ bản cũ để lùi; kết quả chạy thử trên máy chủ. | @AlexChu (gỡ vòng cũ) | Review |
| v1.0.8 | 2026-12-24 | 03:11 | Claude Code | Vòng Agent của GĐ2 và GĐ3 dùng lại runner GĐ2 đang chạy: mục 6.10, 7, 9.2, 9.6; kiểm website thật trước khi tự gửi. | @AlexChu (luồng) | Review |
| v1.0.7 | 2026-12-24 | 02:00 | Claude Code | Luồng một lần cho phép: mục 6.9 mới; cập nhật 3.2, 5.1, 5.2, 6.2, 6.7, 7, 9.2. CSDL chưa từng cài nên giữ `user_version=1`. | @AlexChu (luồng) | Review |
| v1.0.6 | 2026-12-24 | 01:04 | Claude Code | Viền ô nhập trong hộp xác nhận GĐ3 đạt 3:1 (UI07). | chờ coordinator (P6.3) | Review |
| v1.0.5 | 2026-12-24 | 00:42 | Claude Code | Mục khôi phục tạo PR (TC18, TC23, K5): PR đã biết vẫn tính là kết quả, không tự gắn khi đã thuộc ticket khác. | chờ coordinator (P6.3) | Review |
| v1.0.4 | 2026-12-23 | 23:30 | Claude Code | P6.5 theo kiểm độc lập: quyền quyết định tại lúc claim (route, intake, báo cáo, cổng, run); mất `state.json` hoặc CSDL thì tắt và vô hiệu lệnh, view, yêu cầu làm lại cũ; PR dùng chung giữ nghĩa vụ qua làm lại; khôi phục tạo PR đọc hết trang và xử lý nhiều kết quả; thời điểm tin gốc; quyền tệp, preflight và đường ghi của Admin. Mục 8.1: hoãn dựng lại giao diện khi đang nhấn. | chờ coordinator (P6.3) | Review |
| v1.0.3 | 2026-12-23 | 19:35 | Claude Code | Ghi nhận phê duyệt 18:11; TG-35 đã duyệt; thêm mục 14 và chỉnh các đoạn cho khớp mã (vector permit, nhóm, preflight, `channels.md`, ô chọn). | chờ coordinator (P6.3) | Review |
| v1.0.2 | 2026-12-23 | 18:07 | Claude Code | Hai điều chỉnh theo coordinator: không sửa sổ khi không có khóa, chặn bằng dấu chặn độc quyền và báo chưa xác nhận thu hồi; bám Product 5.4, 5.5 cho "Chưa xác minh triển khai", bỏ trạng thái giữ riêng và hai nút thêm. | chưa review lại | Draft |
| v1.0.1 | 2026-12-23 | 18:03 | Claude Code | Sửa theo review của coordinator: sổ thu hồi và cổng phát liên tiến trình; bằng chứng theo PR và bản cuối của ticket; PR dùng chung; sự kiện GitHub đã xác minh; kiểm cha và tree sau merge; làm lại có kiểm quyền; cổng gửi và merge thật; phương án TG-35; sửa mục 8.2. | Codex (yêu cầu 2 điều chỉnh) | Draft |
| v1.0.0 | 2026-12-23 | 17:43 | Claude Code | Bản đầu: kiến trúc, hợp đồng dữ liệu, CSDL, state machine, API, FE, ô chọn, triển khai và lùi. | Codex (có điểm cần sửa) | Draft |
