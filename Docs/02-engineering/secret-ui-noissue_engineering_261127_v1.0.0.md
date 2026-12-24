# Thay key Listener trên Admin UI — thiết kế GĐ2

**noissue · v1.0.5 · 27/11/2026 · Owner AlexChu · Trạng thái: DRAFT, chờ Owner duyệt**

Vòng A chỉ thiết kế. Giữ hành vi người dùng đã chốt trong Product Doc. Tài liệu này thay phần phác thảo kỹ thuật GĐ2 ở §4 của thiết kế GĐ1, không thay các quyết định Owner. Chỉ bắt đầu vòng B sau khi Owner duyệt.

### Tài liệu liên quan

- [Master Doc — Tổng quan Listener](../00-master/telegram-triage-noissue_overview_261027_v1.0.0.md).
- [Product Doc GĐ2 — Luồng, wireframe, 8 trạng thái §6.3 và quyết định §8](../01-product/secret-ui-noissue_product_261127_v1.0.0.md).
- [Engineering Doc GĐ1 — Lưu trữ, CLI, restart và quyết định §8](secret-setup-noissue_engineering_261126_v1.0.0.md).
- [Runbook deploy và rollback](../../deploy/README.md) · [Phiếu GO và điều kiện halt](../../listener/rules/preflight.md).

## 1. Hiện trạng và phạm vi

Đối chiếu mã tại `bafedbf`, release GĐ1 đang chạy theo thông tin Owner. Các kiểm tra hệ điều hành và cấu hình **thật** trên gw-01 là cổng của vòng B, chưa thực hiện ở vòng A.

| Hiện trạng | Hệ quả cho GĐ2 |
|---|---|
| `admin.py::_read_database` mở SQLite bằng `mode=ro` + `PRAGMA query_only=ON`. Admin có `User=tglistener` và `ReadOnlyPaths=/var/lib/agentfleet/tg`. Thư mục cha của DB là `0700 tglistener`. | Tách UID ngay sẽ mất quyền traverse và đọc DB/WAL/SHM. Không nới quyền cả thư mục state vì có cả phiên Telegram. |
| `secrets_store.py` đã có `SecretsStore.writer()`, `.lock`, `set/rollback/restore`, manifest của hai bản và audit root-only. `__main__.py` hiện điều phối verify, `_checked_config`, `_restart_rotation` và `_restart_secret_unit`. | Tách lớp điều phối dùng chung, giữ format key, quyền file, bản trước và khóa hiện có. Không gọi CLI bằng shell từ HTTP. |
| `_Handler.do_POST` mới nhận login/logout, Origin thiếu vẫn được chấp nhận ở hai route cũ. `/api/stream` theo dõi `classification_runs`, có tối đa bốn stream, không theo dõi việc đổi key. | Thêm POST có Origin bắt buộc và CSRF, tách job polling khỏi SSE và DB theo dõi. |
| Chỉ `tg_triage run` giữ `ProcessLock` rồi mở Telethon. `telegram_io.run` gắn sender cho worker, còn `Pipeline` đã có đường tin chữ vào `telegram.ops_chat_id`. | Bot đang chạy là nơi duy nhất giao notice. Helper không khởi tạo client, không mở DB/session bot và không khởi động bot chỉ để báo tin. |
| `deploy/agentfleet_deploy.py` stop/backup/install/start một unit đích, thay wheel trong venv mà Admin cũng dùng. Hiện chưa lấy khóa ghi secrets và không quản lý vòng đời Admin/helper. | Cần khóa chung với deploy và thứ tự stop/start riêng cho các process dùng venv này. Không đổi runbook của unit khác. |

Ai có phiên Admin hợp lệ và xác thực lại được thì được thay bảy key đã duyệt. `admin-password` và phiên Telegram chỉ đổi qua CLI. Không xem key, đổi config, đổi phiên, tạo token, thêm vai trò Web hay đổi mặc định chia sẻ GitHub token. Giữ trang đọc, banner hết hạn và lệnh CLI hiện có khi helper vắng mặt.

## 2. Kiến trúc và ranh giới quyền

```mermaid
flowchart LR
    U["Trình duyệt Admin<br/>phiên + mật khẩu lại + CSRF"] -->|"POST nhận job_id · GET tiến độ"| A["tg-triage-admin<br/>UID tglistener · GID admin-ipc"]
    A -->|"SQLite mode=ro"| D["DB theo dõi ở state 0700"]
    A -->|"AF_UNIX · peer UID/GID + pidfd/cgroup"| H["tg-triage-secretd<br/>root · subcommand secretd"]
    C["CLI sudo tg-triage secrets"] --> R["Bộ điều phối rotation dùng chung"]
    H --> R
    R -->|"flock .lock · ghi nguyên tử"| F["Secrets · manifest · .prev"]
    R -->|"unit cố định · stop/start/health"| S["systemd"]
    R -->|"audit đã chốt · metadata"| L["Audit root-only"]
    L -->|"chiếu theo event_id"| Q["Outbox bền vững · bot chỉ đọc"]
    Q -->|"pending → reserve trước khi gửi"| B["tg-triage run<br/>consumer + Telethon đang chạy"]
    B -->|"cùng sender group-only"| T["telegram.ops_chat_id"]
```

| Thành phần | Trách nhiệm |
|---|---|
| `tg-triage-secretd.service` → `tg_triage secretd` | Xác thực peer, trả trạng thái bot và lịch sử lọc, nhận tối đa một job ghi, điều phối verify/restart/audit. Không đọc phiên Telegram, không mở DB theo dõi. |
| Admin HTTP và `admin_static` | Giữ đọc DB và metadata GĐ1. Xác thực lại, CSRF, chuyển lệnh giới hạn tới helper. Form, tiến độ, kết quả và lịch sử chỉ theo hợp đồng đã lọc. |
| Rotation dùng chung với CLI | Dùng một `store.writer` cho ghi, snapshot, kiểm config, restart/health, phục hồi, audit. CLI chỉ thêm nhập cục bộ và trình bày kết quả. |
| Consumer trong bot | Đọc outbox root, giữ biên nhận bền vững của bot, gửi qua Telethon đã kết nối tới group ops. Không kết nối socket ghi. |

### 2.1 Giữ UID, tách GID chính và xác thực cgroup có pin PID

**Không dùng UID + PID số + cgroup làm hàng rào duy nhất.** Giữ `User=tglistener` để đọc DB. Tạo group hệ thống riêng `tg-triage-admin-ipc`, đặt **GID chính** Admin bằng `Group=tg-triage-admin-ipc`, thêm `SupplementaryGroups=tglistener` để giữ đọc hash/file GĐ1. Không thêm `tglistener` vào group IPC ở NSS. Bot vẫn GID chính `tglistener` và các group cũ. Cùng UID nên quyền owner của state dir không đổi. Không cần chmod/chgrp DB, WAL, SHM hay session. ACL đọc DB cho UID mới có thể là hướng tách mạnh hơn, nhưng phải xử lý cả sidecar tái tạo với `UMask=0077` và không được cấp đọc phiên Telegram. Không dùng hướng đó trong GĐ2.

Helper phải kiểm **trước khi đọc JSON**:

1. Socket stream trong thư mục root-owned (§7). `SO_PEERCRED` trên kết nối đã accept phải cho đúng UID `tglistener`, **effective GID** `tg-triage-admin-ipc` và PID dương. Admin cũng kiểm UID peer là root. Không lấy ID hay unit từ payload, command line hoặc tên process.
2. Lấy **pidfd của peer từ chính socket** bằng `SO_PEERPIDFD`. Đọc bounded `/proc/<pid>/cgroup` (cgroup v2), yêu cầu đường dẫn toàn phần đúng unit Admin của máy, mặc định `0::/system.slice/tg-triage-admin.service`. Không so suffix/tên chứa chuỗi. Hai unit không delegate cgroup cho user. Kiểm pidfd chưa báo exit trước/sau lần đọc, lặp xác thực trước admission sau khi đọc frame. Nếu PID cũ chết và số PID bị cấp lại, pidfd vẫn chỉ tiến trình cũ và yêu cầu bị từ chối. `pidfd_open(pid)` sau khi lấy số PID không tự chứng minh đó là peer ban đầu.
3. PID chết, proc bị giấu, membership sai, runtime/kernel không hỗ trợ lấy pidfd của socket hoặc không kiểm được thì **fail closed**. Không fallback dựa trên UID, PID số hay group đơn lẻ. Kiểm đúng socket, pidfd và cgroup thật ở preflight. Nếu gw-01 chưa đáp ứng thì giữ Admin đọc/CLI, mang phương án tương thích trở lại Owner trước khi bật ghi.

**Giới hạn của cùng UID.** Nếu chỉ đổi group phụ, bot cùng UID có thể có đường đọc/điều khiển tiến trình Admin qua kiểm tra ptrace/proc và mượn kết nối hợp lệ. GID chính riêng làm kiểm tra UID/GID của kernel với truy cập kiểu ptrace không khớp ngay từ lúc systemd chạy Admin, kể cả trước khi app khởi tạo. Đặt Admin non-dumpable sớm, không chia sẻ/chuyển FD, không cấp `CAP_SYS_PTRACE` hoặc `CAP_SETGID` cho bot/Admin và không có cách lấy group IPC từ tài khoản chung. Bot không tự gia nhập unit Admin do root quản lý. Vẫn có thể gửi signal cùng UID, làm hỏng dữ liệu bot sở hữu hoặc truy cập Admin như client HTTP bình thường. Đây là ranh giới **ghi secrets**, không phải cô lập hoàn toàn hai process. Không coi cgroup là bằng chứng người dùng Web đã re-auth nếu chính Admin bị chiếm. Quyền file GĐ1 cũng không phải cơ chế giấu key khỏi bot vốn cần đọc chúng.

## 3. Backend — hợp đồng IPC và vòng đời ghi

### 3.1 Framing và schema v1

`AF_UNIX/SOCK_STREAM`, một request và một response mỗi kết nối. Header 4 byte unsigned big-endian cho số byte JSON UTF-8, payload mỗi chiều từ 1 đến 16.384 byte, không tính header. Client gửi một frame rồi đóng chiều ghi. Từ chối EOF sớm, byte dư, UTF-8 sai, JSON không phải object, trường lạ/trùng, kiểu sai, version lạ hoặc opcode lạ. Không trả về request, lỗi parser hay exception message. Tối đa 8 kết nối xử lý đồng thời, không nhận thêm job ghi để xếp hàng key. Giới hạn theo deadline monotonic từ accept, không reset theo từng byte. Kết nối/đọc request ≤ 1 giây, đọc/trả metadata hoặc nhận job ≤ 2 giây tiếp theo. Admin có ngân sách IPC ≤ 3 giây, tách hẳn timeout job.

Request chung `{"v":1,"op":"<enum>","args":{...}}`. Response đúng một trong `{"v":1,"ok":true,"data":{...}}` hoặc `{"v":1,"ok":false,"error":{"code":"<enum>","retry_after":2}}`, `retry_after` chỉ có khi cần. `id` là UUIDv4 chuẩn hóa, cũng là `job_id`. `actor` do Admin gán, helper chỉ nhận mẫu `admin-ui.<12 hex>`. `value` chỉ xuất hiện trong request `set`, tối đa 4 KiB UTF-8, không tự trim. Ngày hết hạn là `null` hoặc ngày thật `YYYY-MM-DD`. Các cờ là boolean thực, không ép kiểu.

| Op | `args` bắt buộc | `data` trả về |
|---|---|---|
| `status` | `{}` | `{bot:{state,pid,instance}, model:{provider,base_url,ref}, previous:{<name>:{available,updated_at,ref}}, write_ready, active_job}`. `active_job` là job đang chạy đã lọc hoặc `null`. |
| `set` | `{id,name,actor,value,expires_at,verify,restart,bot_ref,model_ref}` | `{job}` ngay khi có biên nhận admission bền vững, hoặc job hiện có nếu trùng ID. |
| `rollback` | `{id,name,actor,restart,bot_ref,prev_ref}` | `{job}`. Chỉ dùng bản liền trước từ store, không nhận value, ngày mới hoặc đường dẫn. |
| `job_status` | `{id}` | `{job}`, hoặc `job_not_found`/`job_expired`. Không nhận cancel qua IPC. |
| `history` | `{}` | `{entries:[{ts,action,name,actor,source,result}]}`, mới nhất trước, tối đa 10. |

**Allowlist ghi cứng tại helper:** `gh-token`, `tg-api-id`, `tg-api-hash`, `tg-proxy-secret`, `model-key.json`, `router-key`, `assistant-github-token`. Không dùng toàn bộ `CATALOG` làm quyền ghi và không nhận `admin-password`, Telegram session, `migrate`, config path, scope, command, unit, URL, repo hay chat ID từ peer. CLI giữ hai đơn vị đích đã biết. Helper chỉ chạm `tg-triage.service`, không có đường restart `tg-triage-admin`. `model_ref` chỉ khác `null` khi thay key model, xác nhận provider/URL hiển thị vẫn khớp cấu hình tin cậy, không phải hash của key. `prev_ref` là mã phiên bản từ metadata/stat của bản trước, không tính từ bytes của key. Kiểm lại cả hai dưới khóa, không phục hồi nhầm bản chỉ vì panel đã mở lâu.

### 3.2 Nhận job, rate limit và idempotency

- Helper giữ một worker ghi. Thử `store.writer(blocking=False)`, tức `LOCK_EX | LOCK_NB` đúng inode `<secrets.dir>/.lock`, rồi kiểm lại ID, quota và guard trước khi nhận. Nếu CLI hoặc deploy giữ khóa, trả `busy` ngay, không chờ 180 giây và không lưu candidate. CLI giữ hành vi chờ khóa như GĐ1. Giữ khóa xuyên suốt verify → ghi → kiểm cấu hình → restart/phục hồi → audit. Không unlink/thay inode khóa. Read ops không lấy writer lock, trả snapshot metadata mới nhất hoặc trạng thái đang chuyển, không block theo job.
- Metadata job ở SQLite riêng `/var/lib/tg-triage-secretd/jobs.sqlite3` (dir `0700`, file/sidecar `0600`, root), không đụng schema SQLite Listener. Một transaction nhận job lưu `id` duy nhất, actor, thao tác, tên, cờ, ngày hết hạn, refs và thời gian, **không lưu value, password, hash hoặc body**. Chỉ ACK khi transaction bền. Worker tiếp tục ngay, không phụ thuộc socket/HTTP/phiên đăng nhập còn mở. Không có hàng đợi ứng viên trên đĩa.
- Giới hạn trượt **10 job ghi UI được nhận trong 60 phút** trên toàn instance, không theo IP/phiên vì cùng một mật khẩu. Lượt đã nhận nhưng verify/lưu lỗi vẫn tính. Request chưa nhận, đọc, replay cùng ID và CLI root không tính. Tra quota từ metadata durable dưới khóa để không reset khi Admin/helper restart. Trả `Retry-After` theo lượt cũ nhất còn trong cửa sổ, dùng UTC và không nới quota khi đồng hồ lùi bất thường.
- Browser tạo ID trước POST. Hết thời gian hoặc mất ACK thì GET đúng ID trước. Nếu cần gửi lại, re-auth và dùng **cùng** ID. ID cũ + intent metadata giống nhau (`action,name,restart,verify,expires_at,bot_ref,model_ref,prev_ref` theo op) chỉ xem job gốc với actor ban đầu, không verify/ghi/audit/notice thêm. Khác intent trả `idempotency_conflict`. Không so sánh hoặc lưu digest key/password, kể cả khi giá trị nhập lại khác thì ID đó vẫn đại diện job cũ. Sửa key để thử thao tác mới phải chủ động tạo ID mới sau khi đã biết kết quả cũ. Giữ kết quả chi tiết 7 ngày, giữ tombstone ID để job hết hạn không bao giờ bị thực thi lại. Tất cả GET chỉ cho Admin có phiên vì vai trò chung.

### 3.3 Một bộ điều phối cho CLI và helper

Tách đề xuất `secret_rotation.py` từ `_secrets_command`, `_checked_config`, `_restart_rotation`, `_restore_rotation`, `_restart_secret_unit` và bộ gọi lệnh health. CLI giữ tên cờ, nguồn `SUDO_USER`, câu hướng dẫn và exit `0/2/130`. Helper nhận cùng kết quả kiểu rõ ràng, phát phase cho job. Không có check-config/health riêng trong HTTP/helper, không import script `deploy/` từ wheel. Health deploy của hai service giữ phạm vi riêng.

1. Dùng `load_secrets_setup` đọc config không mở credentials, `format_value`/`parse_expiry` kiểm ứng viên. Với model tự tạo JSON `{"scope":"provider|base_url","key":"…"}` theo config, không nhận JSON của người dùng. Verify tùy chọn trước mọi ghi key (§3.5). Rollback dùng `store.rollback` và expiry của bản cũ, thêm `source="ui"` khi qua helper (hiện hardcode `cli`). Validate `prev_ref` dưới khóa, bản trước không hợp lệ/không còn thì không ghi.
2. Ghi bằng store hiện có, snapshot cả current + previous và metadata để bù đúng cả hai khi lỗi. Tạm file của **chính thao tác ghi nguyên tử** vẫn cần `0600` lúc tạo, trong thư mục root kiểm soát, fsync/rename và dọn khi lỗi. Không dùng file tạm trung chuyển qua Admin/helper hoặc verifier, không cất thêm bản ứng viên. Key đã lưu và đúng một `.prev` là ngoại lệ lưu trữ của GĐ1. Nếu không restart, tương thích CLI: không tự stop/start, trả `saved_next_start`, không tuyên bố process đang dùng key mới.
3. Nếu restart, chạy cùng `_checked_config` trên config và tài sản của bản đã cài, bằng môi trường chạy thật. Validate lỗi thì khôi phục snapshot và **không stop bot**. Sau đó chạy engine stop → start → health cho unit cố định. Giữ mức kiểm GĐ1: PID dương mới và ổn định, active, `NRestarts` không tăng trong cửa sổ 30 giây, không có dấu lỗi ` ERROR `/`Traceback`/`RulesHalt` trong journal theo unit + PID/lần khởi động mới từ mốc UTC **sau stop**. Không lấy log PID cũ hoặc chỉ lọc priority journald. Không đọc được journal/trạng thái thì không coi là khỏe.
4. Restart/health không đạt thì khôi phục cả hai bản và manifest trước. Nếu đã khôi phục, chạy lại **cùng engine** tối đa một lần khi quản lý unit cho phép. Nếu phục hồi file hỏng, không start với trạng thái không chắc. Nếu file cũ đã khôi phục nhưng lần chạy lại bị ngắt/không khỏe, trả trạng thái riêng, không nói đã rollback và chạy tốt. Phân biệt `RulesHalt`/lệnh halt của vận hành với lỗi key. Không tự bật lại khi biết đang bị halt.
5. An toàn khi dừng dài: giữ trần stop **180 giây** vì unit cho stop **150 giây**, không dùng `systemctl restart` chung với 60 giây. Theo dõi job của systemd bằng verb/unit cố định và đối chiếu state/job trước bước tiếp. Timeout client/subprocess **không hủy job trong systemd**. Không phát start mới khi stop/start cũ còn chạy hoặc manager chưa xác nhận trạng thái, không thay job của người vận hành. Dùng deadline monotonic từng stage: mục tiêu stop ≤180s, start thấy PID ≤10s với unit hiện có, health 30s, verify ≤10s, còn khoảng 10s cho admission/config/đọc lại/commit/poll. Đo lại start và I/O trong preflight, không rút stop hoặc health để ép SLA. Nếu cần lần restart phục hồi, có thể tới khoảng **8 phút**, tiếp tục hiện bước rollback và không có timeout 4 phút phía browser.
6. Một hàm chốt audit cho cả hai nguồn, một dòng cuối mỗi job đã nhận (kể cả verify lỗi, validation lỗi, rollback hoặc lỗi I/O), không thêm dòng cho từng lần restart. CLI cũng sinh một `event_id` cho mỗi lần xử lý thay key. Trả thành công chỉ sau khi audit append + fsync. Nếu append chắc chắn thất bại sau ghi, phục hồi như GĐ1 và thử ghi kết quả lỗi. Khi ghi dở/xác nhận fsync không rõ, kiểm `event_id` và newline dưới khóa trước khi bù. Chỉ sửa đuôi dòng chưa hoàn chỉnh, không sửa dòng audit đã commit, không append mù lần hai. Nếu không thể xác nhận/ghi audit thì không báo xanh, báo lỗi vận hành bằng mã cố định và giữ dấu để đối soát.
7. Persist mốc `may_have_changed` trước thao tác file, mốc đã khôi phục và kết quả không nhạy cảm của job. Khi helper restart, đối chiếu job dở với dòng audit theo `event_id` dưới writer lock. Đã audit thì dựng lại kết quả, chưa tới mốc ghi thì chốt `interrupted_no_change`. Nếu bị kill/mất điện giữa nhiều file và không có audit xác nhận, chốt `recovery_required`, **không replay POST, không tự swap .prev, không tự start**. Chặn ghi Web cho đến khi Owner đối chiếu file/config bằng CLI, khắc phục và xác nhận qua chế độ local root `tg-triage secretd --ack-recovery <id>` dưới cùng khóa. Lệnh này chỉ gỡ latch có ID khớp, không tự chỉnh key hoặc bật bot và không có opcode Web tương ứng. Không lưu plaintext thứ hai để cứu job sau kill. SIGTERM thông thường ngừng admission và để worker chốt an toàn trước khi unit dừng.

**Môi trường:** CLI vẫn dùng `service_environment(args.env_file, os.environ)` để bù biến bị sudo bỏ, với ưu tiên GĐ1. Helper đọc lại file root `/etc/agentfleet/tg-triage.env` bằng bộ đọc assignment GĐ1, chỉ lấy `GH_REPO` và `TG_TRIAGE_MODE`, không source shell, không dựa vào env của Admin, không đọc lại key legacy. Giữ `EnvironmentFile=` trên bot/Admin. Preflight kiểm cùng config, mode, repo và env file với unit thật, kể cả drop-in. Nếu có override làm hai bên khác nhau thì không bật ghi cho đến khi thống nhất nguồn. Nếu sai ở đây có thể verify nhầm repo hoặc rollback một key tốt vì `check-config` dùng mode sai.

### 3.4 Trạng thái bot và mặc định restart

`status` dùng phép đọc `systemctl show tg-triage.service` qua bộ health chung, gồm `ActiveState/SubState/MainPID/InvocationID`, có deadline ngắn. `running` khi active/running, PID dương và có định danh lần chạy. `stopped` khi inactive/failed, `transitioning` khi đang đổi trạng thái, `unknown` khi không xác nhận được. `instance` là mã đối chiếu lần chạy, không phải quyền truy cập. Admin không có quyền gọi systemd.

UI lấy snapshot mới khi mở panel. Tick sẵn **chỉ** khi `running`, còn lại bỏ tick và hiện cảnh báo phù hợp. `bot_ref` là mã snapshot nếu restart, `null` nếu lưu không restart. Helper kiểm lại dưới khóa và lại ngay trước ghi/stop nếu đã verify lâu. Lệnh dừng khẩn của vận hành có thể đến ngoài khóa: nếu phát hiện halt/job bên ngoài thì không override, không suy ra quyền start từ PID cũ. Nếu bot đã dừng, PID/lần chạy khác hoặc đọc status không chắc thì báo `bot_state_changed`, không âm thầm đổi thành lưu-only hay bật bot. Nếu state chỉ đổi sau khi đã ghi, khôi phục snapshot trước khi trả kết quả và không tự start. Đề xuất vòng đầu chỉ cho restart từ bot đang chạy. Trường hợp cố ý muốn bật bot đang dừng cần Owner chốt ở §9 do phiếu GO/halt hiện không phải cờ runtime.

### 3.5 Verify trước khi lưu

**Helper điều phối**, không chạy trong Admin. Admin hiện `IPAddressDeny=any`, ngoại lệ loopback/Tailscale. Không nới egress Admin chỉ để gọi GitHub/model. Tách `_verify_value`/`_github_verify` vào module dùng chung với CLI. Khi UI yêu cầu network probe, helper chạy nhánh probe nội bộ từ wheel đã tin cậy, tiến trình con hạ xuống UID/GID hệ thống riêng `tg-triage-probe`, không có group secrets hoặc state. Chỉ nhận value và cấu hình tối thiểu qua pipe một lần, không có credential trong argv/env, đóng FD kế thừa, stdout chỉ trả enum, không chuyển stderr/raw response. Dùng cwd và môi trường tối thiểu tin cậy. Giới hạn tổng 10 giây kể cả DNS, kill/reap child khi quá hạn. Không cấp thêm unit root chạy từ input Web. CLI vẫn opt-in, dùng cùng logic probe và giới hạn transport.

| Key | Probe và giới hạn |
|---|---|
| `gh-token`, `assistant-github-token` | HTTPS tới `api.github.com`, `GET /user` và kiểm đọc issue tại repo cấu hình như GĐ1. `gh-token` kiểm scope/quyền repo theo phép đọc hiện có. Fine-grained có thể không chứng minh được quyền ghi, trả `verify_failed` với lý do cố định `write_unconfirmed`, không tạo issue để thử. Cho phép hai token trùng nhau theo Owner. |
| `model-key.json` | Nếu model hosted và có consent, dùng endpoint đã kiểm trong `[model]`, payload cố định ngắn, không gửi nội dung chat. Transport ràng buộc HTTPS, kiểm địa chỉ public và pin DNS cho provider compatible như hiện có, không proxy từ môi trường hay redirect kèm Authorization. Model local/không consent chỉ kiểm định dạng, không làm probe cloud. |
| `router-key` | Chỉ gọi loopback theo `router_base_url` đã validate từ TOML, probe nhỏ với model đã cấu hình, không redirect sang máy khác. |
| `tg-api-id`, `tg-api-hash`, `tg-proxy-secret` | Chỉ kiểm định dạng GĐ1. Không mở Telethon/session, không login, không suy diễn “Telegram đã xác thực”. |

Checkbox mặc định tick theo Product Doc. UI phân biệt `verified` và `format_only`, `skipped` khi bỏ tick. Lỗi egress, quyền, timeout hoặc kết quả probe xấu trả mã cố định `verify_failed`, không lưu key và không restart. Giới hạn kích thước reply probe và không log body/headers. Không nhận đích mạng từ request. Chi tiết sandbox ở §7.

## 4. Admin HTTP và UI

### 4.1 Xác thực và dữ liệu

- Mọi route dưới đây yêu cầu cookie `la_sid` hợp lệ. Hai POST bắt buộc **đúng một Origin**: so khớp scheme/host/port với origin Admin được cấu hình và `Host` đã qua allowlist. Không chấp nhận thiếu, `null`, sai scheme, origin khác hoặc giá trị proxy tự khai. Giữ bind loopback/Tailscale và CSP hiện có, không mở CORS. Với bản phục vụ trực tiếp như hiện nay dùng origin HTTP tương ứng, không tự suy ra HTTPS từ `X-Forwarded-*`.
- `GET /api/secrets` cấp CSRF token ngẫu nhiên gắn với SID, thay khi đăng nhập mới, vô hiệu khi logout/hết phiên. POST gửi `X-CSRF-Token`, so constant-time. Giữ `HttpOnly; SameSite=Strict; Path=/` và `Cache-Control: no-store`. Không để token ở URL hay log. Chỉ cấu hình `Secure` cùng điểm kết TLS tin cậy nếu có, không đặt mù trên đường HTTP nội bộ.
- Mỗi POST, kể cả retry, xác thực lại `confirm_password` trước khi gọi helper. Tách verify từ `_Sessions.login` dùng **chung** `login_lock`, bộ đếm theo `client_address[0]` và cửa sổ lỗi tổng sẵn có. Giữ quy tắc 5 lần sai/nguồn, khóa 600 giây và tín hiệu giới hạn tổng 50 như login. Không tạo SID mới khi re-auth, không tin `X-Forwarded-For`. Kiểm SID lại trước khi cấp admission. Không truyền mật khẩu/băm sang helper. Khi Owner đổi `admin-password` qua CLI và restart Admin, login và re-auth cùng nạp hash mới, phiên cũ hết. Không có endpoint đổi mật khẩu.
- Admin hiện không có tài khoản riêng từng người. Dùng nhãn `admin-ui.<12 hex>` sinh ngẫu nhiên theo phiên, không phải SID hay IP. UI, audit và Telegram dùng cùng nhãn. CLI dùng tên sudo đã lọc như hiện có. Không nhận actor từ body và không mô tả nhãn Web là danh tính cá nhân đã xác minh.
- POST chỉ nhận JSON UTF-8 với một `Content-Length` hợp lệ ≤16 KiB, không chunked/nén, đọc body tối đa 5 giây và trả lỗi không echo. Giới hạn password ≤1 KiB UTF-8, value ≤4 KiB, giới hạn định dạng lại ở helper. Kiểm auth/Origin/CSRF trước khi đọc body. Scrypt dùng khóa login hiện có để tránh nhiều phép băm đồng thời vượt `MemoryMax=256M`. Hạn chế số handler POST đồng thời và đọc body chậm.
- Giá trị chỉ đi qua ô nhập → body cùng origin → Admin RAM → socket → helper RAM → probe tùy chọn và lưu GĐ1. Không analytics, URL, local/session storage, HTML, trace, exception, stdout, argv hoặc env chứa key/password. Không dùng `check-config` output làm response. Dọn tham chiếu sớm, không tuyên bố Python/JS xóa sạch bộ nhớ. Không core dump của process giữ bí mật, không log thô từ upstream. UI chỉ đếm độ dài **trước khi gửi**, không trả lại số này từ write API.

### 4.2 Endpoints

| HTTP | Request | Thành công hoặc tiến độ |
|---|---|---|
| `GET /api/secrets` | Không body | `200`, giữ `{secrets,telegram_session}` GĐ1 và thêm `{csrf_token,helper:{available,write_ready},bot,model,previous,active_job}` như §3.1. Nếu helper không có, trả metadata GĐ1 với `available:false,write_ready:false,bot:{state:"unknown",pid:null,instance:null}, model:null, previous:{}, active_job:null`, không giả định bot dừng. |
| `POST /api/secrets/<name>` | `Idempotency-Key: <UUIDv4>`, `X-CSRF-Token`, body `{value,confirm_password,expires_at,verify,restart,bot_ref,model_ref}` | `202 {job}` + `Location: /api/secrets/jobs/<id>` khi mới nhận hoặc job cũ còn chạy. `200 {job}` nếu replay job đã xong. |
| `POST /api/secrets/<name>/rollback` | Cùng header, body `{confirm_password,restart,bot_ref,prev_ref}` | Như set. Xác nhận ngày đổi của bản trước từ status, nếu metadata cũ không có ngày thì ghi “Không rõ ngày”. |
| `GET /api/secrets/jobs/<id>` | Không body, ID theo §3.1 | `200 {job}` kể cả kết quả nghiệp vụ thất bại. Không biến trạng thái rollback thành lỗi giao tiếp. |
| `GET /api/secrets/history` | Không body, không cho client chọn path/limit | `200 {entries:[{ts,action,name,actor,source,result}]}`. Không có nội dung key, không có length, hash, path hay raw log. |

`job` có `{id,name,action,actor,phase,stored,check,started_at,finished_at,result}`. `stored` là đã ghi revision cho thao tác này, bỏ tick nếu đã phục hồi. `check` là `pending|verified|format_only|skipped|failed|null`. `result` là `null` khi đang chạy hoặc `{code,unit_pid,effective}` khi chốt. `unit_pid` chỉ trả cho lần chạy đã qua health, `effective` là `now|next_start|null`. Phase là `queued → validating → verifying → saving → stopping → starting → health`, có thể đi qua `restoring → rollback_stopping → rollback_starting → rollback_health`, kết thúc `done`. Bỏ qua bước không yêu cầu. Mọi timestamp server UTC ISO-8601, trình duyệt định dạng giờ địa phương.

Lỗi HTTP đồng nhất `{"error":"<code>"}`, thêm `retry_after` và header khi cần. Admin chỉ dịch enum IPC đã biết. Mất kết nối trước khi biết helper nhận POST hay chưa là `submission_unknown`, không nói “chưa ghi”. Lỗi protocol, peer hoặc helper không hợp phiên bản trở thành lỗi helper, không trả chẩn đoán đặc quyền ra Web.

### 4.3 Ánh xạ đúng 8 trạng thái Product Doc §6.3

| Trạng thái UI | HTTP / mã job hoặc xử lý | Hành động, copy |
|---|---|---|
| **Đang xử lý** | `202` hoặc `200` với phase chưa `done`. Poll tạm đứt sau khi biết ID vẫn là đang xử lý, ghi “Đang nối lại”. | Khóa nút Lưu/Quay về và không đóng panel lúc thực hiện. Bước hiện tại và thời gian dừng có thể tới 3 phút. Không tự gửi lại. |
| **Thành công** | `200` job `ok_restarted` hoặc `saved_next_start` | PID mới chỉ khi `ok_restarted`. Lưu-only nói rõ hiệu lực ở lần khởi động tới. |
| **Đã rollback** | `200` job `restart_failed_rolled_back` | Snapshot cũ đã phục hồi **và** lần chạy lại qua health. Tương ứng lỗi 502 trong phác thảo cũ nhưng trả qua kết quả job. Kiểm key rồi đóng. |
| **Rollback hỏng** | `200` job `rollback_failed` hoặc `recovery_required` | Không xác nhận bản cũ hoàn chỉnh. Copy `sudo tg-triage secrets status`, Owner đối chiếu trước khi bật bot. Không cho UI ghi tiếp khi có latch phục hồi. |
| **Restart bị ngắt** | `200` job `restart_interrupted` hoặc `rollback_restart_failed` | Key cũ đã khôi phục, bot chưa chạy lại khỏe hoặc chưa xác nhận được. Kiểm status trước, chỉ dùng `sudo systemctl start tg-triage` nếu đang dừng và đã được GO. Không khuyên bật mù khi có halt. |
| **Lỗi nhập** | `400 bad_request/bad_format`, `408 request_timeout`, `413 payload_too_large`, `415 unsupported_media_type`, `405 bad_method`, `401 reauth_failed/unauthorized`, `403 csrf/forbidden`, `404 unknown_secret`, `409 no_previous/previous_changed/model_changed/idempotency_conflict`. Hoặc job `bad_format/verify_failed/config_invalid_rolled_back/write_failed_rolled_back`. | Mật khẩu sai báo dưới ô, không logout. `unauthorized` mới quay về login. CSRF/tình trạng bản cũ thay đổi yêu cầu tải lại metadata và nhập lại. Lỗi verify nêu loại lỗi cố định. Lỗi I/O/config có copy riêng nói đã giữ/khôi phục bản trước, không đổ lỗi giá trị. |
| **Bận hoặc giới hạn** | `409 busy/bot_state_changed` (hoặc job `bot_state_changed` nếu đổi giữa lúc verify), `429 rate_limited/locked` | Bận: thử lại khi khóa rảnh. Bot đổi trạng thái: cập nhật mặc định rồi xác nhận lại. Quota hoặc lockout: hiện giờ thử lại theo `Retry-After`, phân biệt quota ghi với lỗi xác thực. |
| **Helper không chạy** | `503 helper_unavailable/helper_incompatible/write_not_ready/history_unavailable/submission_unknown`, `200` status với `available:false` hoặc job `interrupted_no_change`. `404 job_not_found`/`410 job_expired` dùng cách phục hồi bên cạnh. | Giữ trang đọc và lệnh CLI. Helper hỏng thật: copy lệnh set/rollback **không tự thêm `--restart`**. Mất ACK: tra đúng ID trước khi copy/chạy lại. 404 sau khi helper sẵn sàng: cho gửi lại **cùng ID**, không kết luận rollback. 410: mở Lịch sử, không tự gửi lại. |

### 4.4 Giao diện và polling

Dùng `#secrets-dashboard`, card/badge/banner/nút copy sẵn có. Thêm indicator bot/PID, panel thay key với label/tiến độ/lỗi theo mã cố định, hộp xác nhận rollback và lịch sử. Dùng `type=password`, `autocomplete=off` cho ô key, không có nút hiện. Ô nhập lại cũng là password. Hai giá trị rời DOM ngay sau khi dựng body và trước khi chờ response, xóa cả khi lỗi/đóng/logout. Không render qua HTML string. Điều chỉnh `request()` để không đổi trang khi nhận `401 reauth_failed`, vì hiện hàm coi mọi 401 ngoài login là hết phiên.

Chọn **polling** riêng thay vì ghép vào SSE vốn tính cursor bằng DB lượt phân loại. GET 1 giây/lần lúc panel hiện, tối đa một request đang bay, backoff 2–5 giây khi mạng lỗi và dừng poll khi tab ẩn/rời trang. Khi quay lại kiểm ID đang theo dõi hoặc `active_job`, refresh trạng thái và Lịch sử khi `done`. Có thể giữ **chỉ ID** ở tab để reconnect, không giữ body, và không chặn chuyển trang thật. Kết quả không phụ thuộc tab, đăng xuất hay Admin restart. Không cho refresh banner/status `replaceChildren` làm mất panel đang nhập, tách render card/focus khỏi render tiến độ. Với job mất ACK dùng ID đã có ngay từ trước POST.

Giữ HTML/JS tĩnh tiếng Việt, không thêm framework/dependency. Panel mobile <768px toàn màn hình, ô tối thiểu 44px theo wireframe này, tablet 768–1024px panel dưới card và lịch sử danh sách, desktop >1024px nội dung tối đa 960px, lịch sử bảng. Dùng bốn token semantic `--surface-success`, `--surface-warning`, `--surface-danger`, `--fg-danger` cho trạng thái mới. Hành động có label, focus khi mở/đóng, `aria-live` chỉ báo bước đổi, không phụ thuộc màu để hiểu lỗi. Không gộp dọn tám màu cũ vào đường ghi key.

## 5. Audit và lịch sử

`/var/log/tg-triage/secrets-audit.log` giữ root `0600`, thư mục root `0700`, không đưa vào state chung hay quyền Admin. Mỗi dòng GĐ2 giữ `ts,action,name,actor,source,restart_result` tương thích, thêm `event_id` ổn định và `outcome` chuẩn hóa. Không cần ghi length mới để phục vụ Web. `length` từ manifest/audit cũ không đưa ra HTTP. Audit/job bỏ giá trị key, băm, dòng journal và lỗi upstream. Riêng audit `codex-model` được ghi ID model công khai trong trường `model` nếu ID hợp lệ.

`history` đọc ở helper bằng FD kiểm regular file/mode/owner, không follow symlink. Chụp EOF, đọc lùi phân đoạn tối đa 64 KiB, mỗi dòng tối đa 1 KiB, bỏ dòng cuối chưa đủ newline. Trả 10 dòng hợp lệ mới nhất theo thứ tự append. Nếu không đủ vì log hỏng/vượt giới hạn đọc thì báo không đọc đủ, không trả raw. Nếu sau này xoay log phải phối hợp cùng khóa và đọc thế hệ mới nhất trước, không xoay rồi xóa khi còn event chưa chiếu outbox. Map `restart_result` cũ (vd `not_requested`, `unhealthy_rolled_back`) vào enum hiển thị. Cho xem tên đã biết của các mục CLI/migrate cũ, kể cả tên `admin-password` vì là metadata; không có phép ghi hay đọc giá trị tên này. Audit/job nhận lỗi do xử lý key sau admission, không tạo notice cho CSRF/mật khẩu sai, không có khóa, vượt quota hoặc replay. Các lỗi trước admission không phải một lần đổi key.

## 6. Tin Telegram group ops

**Đường gửi thật hôm nay:** `telegram_io.run` tạo một client Telethon, sau `connect/get_me` truyền `make_group_notice_sender(client, pipeline.store)` vào `worker`. Worker gắn `make_notice_sender` để pipeline thread gọi lại event loop có timeout. Trong rules mode, `Pipeline.notice_sender` bọc guard H7 chỉ cho `config.telegram.ops_chat_id`. Callback `ops_notice` của `AssistantExtractor` gọi sender với `(ops_chat_id, None, text)`, tức tin standalone, ví dụ cảnh báo auth breaker. Sender chỉ cho group/supergroup, `parse_mode=None` và `link_preview=False`. `group_notices.send_reserved` của luồng ticket đã chọn reserve trước và không replay lần gửi mơ hồ. Không giả tạo message ID nguồn để dùng khóa ticket cho tin đổi key.

| Chặng | Thiết kế |
|---|---|
| Ghi bền | Khi có audit terminal, bộ chốt của UI/CLI chiếu đúng một file JSON theo `event_id` vào `/var/lib/tg-triage-secret-notices/`. Atomic temp → fsync → rename và fsync dir, file `0640 root:tglistener`, dir `0750 root:tglistener`. Payload có `{v,event_id,ts,name,actor,outcome}`. Riêng `codex-model` thêm `model` nếu có ID hợp lệ. Dòng GĐ1 không có ID không được gửi lại. Nếu projection lỗi sau commit thì không rollback key khỏe. Helper quét lại audit từ inode/offset đã chiếu, theo lô khi writer lock rảnh để không chiếu dòng đang append. Chỉ tiến cursor bền vững sau file đã bền. Có sẵn file cùng ID thì không tạo event mới. CLI GĐ2 vẫn ghi audit/spool khi daemon tắt, helper bù phần chưa chiếu lúc chạy lại. |
| Nơi nhận | Consumer trong `telegram_io.run` bắt đầu sau khi Telethon sẵn sàng, còn giữ `ProcessLock`. Chỉ đọc file thường root-owned, không follow symlink, tối đa 1 KiB, kiểm schema và `event_id` khớp tên trước khi reserve. Dùng **cùng async group sender** và guard đích ops của pipeline qua hàm dùng chung, không gọi wrapper blocking từ event loop. Gửi standalone, không chèn vào pipeline phân loại, không cần rules/assistant bật để chọn đích. Đích chỉ từ `config.telegram.ops_chat_id` hợp lệ và không phải group nguồn đã cấu hình. Thiếu đích/mất kết nối thì giữ pending, không fallback sang nguồn, DM hoặc kênh. Notice tự gửi không trở thành tin đầu vào vì `enqueue_event` bỏ `event.out`. |
| Chống trùng | Trước **một** lần gọi send, reserve bền bằng unique `event_id` trong `/var/lib/agentfleet/tg/secret-notice-receipts.sqlite3` (bot `0600`, riêng DB theo dõi). Chỉ tiến trình giữ lock mới consume, mỗi lần gửi có timeout 15s như hiện có. Đã gửi thì ghi `sent`, lưu message ID nội bộ nếu có. Failed/timeout/crash sau reserve là terminal `failed/ambiguous`, không tự resend, kể cả lần gửi trước có thể đã tới Telegram. Không đòi Telegram và SQLite commit cùng lúc. |
| Bot dừng/restart | Spool nằm ở `/var/lib` nên không mất khi unit/reboot, bot không reserve lúc chưa kết nối, lấy event còn pending lúc khởi động xong hoặc reconnect và quét mỗi 5 giây, gửi từng tin theo lô nhỏ. Dừng nhận trước disconnect, biên nhận vẫn còn nếu bị kill. Không khởi động bot chỉ để giao notice, giữ pending tối thiểu cửa sổ đề xuất 30 ngày. Root dọn event hết hạn bằng chính sách retention, không đọc DB/file ack do bot ghi với quyền root. Giữ biên nhận qua deploy/rollback để không gửi trùng. |
| Nội dung | Một câu cố định chỉ có tên key, actor đã lọc và kết quả từ enum, không URL, mention, độ dài, PID, ngày hết hạn, job ID, key cũ/mới hoặc nội dung lỗi. Scope đề xuất là mọi lần set/rollback đã nhận của Web và CLI GĐ2, kể cả CLI-only `admin-password`, và mục migrate thực sự ghi mới nếu có. Không báo về session OTP. |

**Cam kết giao:** đang pending và bot sẵn sàng thì thử gửi ở lần chạy/kết nối tiếp theo trong cửa sổ lưu. Ưu tiên không trùng hơn gửi lại khi mất xác nhận, phù hợp hành vi reserve hiện có. Best-effort không thể bảo đảm Product §4.2 “đúng một tin” khi Telegram hoặc process lỗi sau reserve. Audit vẫn là nguồn tra kết quả. Chỉ phát cảnh báo mã cố định khi spool/send lỗi, không để lỗi độc lập của notice làm health rollback một key tốt.

## 7. Systemd và cut-over gw-01

### 7.1 Unit, đường dẫn và hardening

| Nơi | Thay đổi dự kiến và failure mode cần kiểm |
|---|---|
| `tg-triage-secretd.service` mới | `ExecStart` dùng Python từ venv root-owned, `-I -m tg_triage secretd --config /etc/tg-triage/listener.toml`, `WorkingDirectory=/`. Dùng UID root mặc định của system service và bỏ chỉ thị `User=`. Giữ `Group=tg-triage-admin-ipc`, `UMask=0077`. Kiểm đường dẫn mã, venv, dependency, TOML và env thực, không writable bởi bot/Admin, không theo import từ cwd/PYTHONPATH. Chỉ exec verb/unit tĩnh qua binary hệ thống tin cậy, không shell, không passthrough args. |
| Socket và state helper | `RuntimeDirectory=tg-triage-secretd`, mode `0750 root:tg-triage-admin-ipc`, `/run/tg-triage-secretd/secretd.sock` mode `0660 root:tg-triage-admin-ipc`; chỉ root tạo/unlink socket hợp lệ. `StateDirectory=tg-triage-secretd`, mode `0700`, dùng cho job/cursor. Không dùng `/run/agentfleet` ghi chung với bot. RuntimeDirectory mất khi stop là đúng, job/audit/outbox không để ở đó. |
| Quyền và mount | `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `PrivateDevices=yes`, `NoNewPrivileges=yes`, `ProtectControlGroups=yes`, `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `Delegate=no`. Allow ghi đúng secrets dir, audit dir, outbox và Runtime/StateDirectory. Không map RW venv/config/DB, che state bot mặc định với `InaccessiblePaths=/var/lib/agentfleet/tg`. Root cần `CAP_CHOWN` để giữ modes/owner và `CAP_SETUID/CAP_SETGID` để hạ probe, không cấp `CAP_SYS_ADMIN`/`CAP_SYS_PTRACE`. Giữ host UID/proc đọc được cgroup và kết nối systemd qua AF_UNIX. Nếu paths override khác mặc định, preflight phải xác định mount/owner hẹp tương ứng, không nới cả `/etc` hay `/var/lib`. |
| Egress và tài nguyên | `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6` cho IPC/systemd và probe. Không copy `IPAddressDeny=any` của Admin sang helper khi chưa có đường DNS/HTTPS cho probe. Cgroup unit cho phép IP đối với cả helper, UID drop không phải hàng rào egress cho process root. Trong code root không gọi mạng IP trực tiếp, chỉ child dùng transport theo allowlist §3.5. Kiểm chính sách egress trên gw-01, không dùng allowlist IP tĩnh dễ hỏng theo DNS. `LimitCORE=0` và non-dumpable cho process xử lý key, kiểm chính sách coredump. Giới hạn handler/FD/task và đo memory trên Linux trước khi chốt cap, tránh tự OOM giữa ghi. |
| Startup/stop helper | `Type=notify`, báo ready sau bind/check path và dựng trạng thái an toàn, `NotifyAccess=main`, startup có trần 20s. `Restart=on-failure`, tránh loop lỗi cấu hình cố định. SIGTERM ngừng nhận job, drain job đã nhận, `KillMode=mixed` và `TimeoutStopSec=500s` để đủ một lần thử + một lần phục hồi. Không yêu cầu bot sống mới chạy helper. Nếu bị kill thật, dùng mốc recovery §3.3. Không chờ helper ready trong lúc deploy giữ khóa cần cho reconciliation. |
| `tg-triage-admin.service` | Giữ `User=tglistener`, đổi primary group và thêm group đọc như §2.1, `Delegate=no`. Thêm `Wants=tg-triage-secretd.service` và `After=…`, không `Requires`/`BindsTo`, không restart Admin khi helper restart. Giữ env file, `ReadOnlyPaths`, bind, IP filters, `AF_UNIX` sẵn có, RAM và capability rỗng. Không sudo/polkit/D-Bus đặc quyền. Nếu helper fail, Admin **vẫn** login, đọc DB và chỉ mất chức năng ghi/lịch sử mới. |
| `tg-triage.service` và tmpfiles | Giữ UID/GID bot, stop 150s, ProcessLock và env. Tường minh `Delegate=no`/`ProtectControlGroups=yes`, không cấp capability đổi GID/đọc process, outbox read-only. Chỉ bot ghi receipt trong state cũ. Tmpfiles thêm **chỉ dir outbox** root:tglistener `0750`, giữ các dòng secrets/.prev/audit hiện có. Không tạo socket bằng tmpfiles, không chmod state bot để mở cho Admin. Provision group IPC và user probe bằng bước cài đặt hệ thống được Owner duyệt, không cấp membership IPC toàn tài khoản. |

### 7.2 Deploy và rollback

1. **Preflight trước khi chạm live.** Vòng B có reviewer độc lập/GATE 0b và phiếu GO mới. Stage wheel từ reviewed commit theo `deploy/README.md`. Chạy test và `check-config --env-file` bằng bản stage với mode/repo đúng. Ghi nhận phiên bản môi trường Linux/systemd và chứng minh `SO_PEERPIDFD`, cgroup, GID, quyền đọc SQLite/WAL, journal, probe và group ops trong môi trường kiểm soát. Không coi `After=` là bằng chứng helper sẵn sàng. Giữ backup code/config/unit/drop-in và wheel `bafedbf`.
2. **Chặn ghi trước cut-over.** Listener deploy và manual rollback lấy đúng flock `<secrets.dir>/.lock` trước stop hoặc thay live unit/venv/config, giữ qua rollback tự động. Thấy busy thì chờ job kết thúc hoặc dời deploy, không kill. Với lần đầu/driver cũ dùng controller giữ khóa khi gọi script cũ, không lồng acquisition. Dừng Admin rồi helper nếu có sau khi đã lấy khóa, ngăn request vào process dùng wheel sắp thay. Provision group/user, cài tmpfiles và unit mới, daemon-reload. Không start `secretd` với wheel `bafedbf` vì chưa có subcommand. Không dùng deploy tự bật bot khi chưa GO hoặc cố ý đang halt. Nếu install/health lỗi và script phục hồi code cũ, controller trả cả unit/drop-in tương ứng trước khi cho Admin lên lại, không bật helper GĐ2 với venv GĐ1.
3. **Đưa helper lên trước Admin.** Deploy wheel và kiểm bot bằng flow deploy hiện có. Hoàn tất phần giữ lock, không phát admission Web lúc đang thay code, rồi start helper bằng code mới. Chờ `READY=1`, kiểm socket/mode và readback unit. Mới cài/kích hoạt Admin unit mới, xác nhận `status/history` từ thật Admin cgroup, test cùng UID khác unit bị từ chối. Kiểm Admin vẫn đọc batch/DB, CLI vẫn chung lock và notice có đúng một đường gửi. Không thực hiện rotate thật chỉ để kiểm trước khi Owner cho phép.
4. **Lùi về `bafedbf`.** Lấy khóa và drain trước, không hạ cấp nếu còn job chưa đối soát. Dừng Admin mới, dừng/disable helper, trả unit/drop-in Admin và bot GĐ1, daemon-reload. Sau đó dùng backup deploy để phục hồi mã/config được kiểm và bật lại theo trạng thái/GO của Owner, quay về Admin chỉ đọc. Không gọi helper mới từ wheel cũ. Bảo toàn secrets hiện hành, `.prev`, manifest, audit, job metadata, outbox, receipts và DB live. GĐ1 đọc được `source=ui`, không cần migrate hay đưa key legacy trở lại env. Không tự restore DB cũ hoặc hoán đổi key chỉ vì rollback code. `bafedbf` không consume outbox/không sinh event ID mới, backlog còn cho lần nâng cấp tiếp theo trong thời gian lưu, công cụ cũ vẫn đổi key qua CLI.

## 8. File dự kiến và kiểm thử vòng B

Không có thay đổi các file dưới đây trong vòng A.

| File | Loại | Việc và phụ thuộc |
|---|---|---|
| `listener/src/tg_triage/__main__.py` | Sửa | Thêm entry `secretd` và nhánh probe nội bộ. CLI gọi rotation/probe chung. `run/login` vẫn giữ ProcessLock. |
| `listener/src/tg_triage/secret_rotation.py`, `secret_verify.py` | Mới | Engine dùng chung, stage/health/reconcile và kết quả kiểu rõ ràng. Tách probe GĐ1 và giới hạn child/transport. |
| `listener/src/tg_triage/secrets_store.py`, `config.py` | Sửa | Nonblocking trên cùng inode, source UI khi rollback, audit ID/metadata/history. Một nguồn setup service và metadata model, giữ schema file và reader GĐ1. |
| `listener/src/tg_triage/secretd.py`, `secret_ipc.py` | Mới | Auth peer, bounded codec/client, job metadata/quota, progress và recovery. Dùng thư viện chuẩn, không Telegram. |
| `listener/src/tg_triage/admin.py` | Sửa | Route ghi và polling HTTP và CSRF, tái dùng counter login, proxy IPC và fallback bảo toàn trang chỉ đọc. Không mở audit/root job DB. |
| `listener/src/tg_triage/admin_static/index.html` | Sửa | Container trạng thái bot, form/rollback, tiến độ và history. |
| `listener/src/tg_triage/admin_static/app.js` | Sửa | Form, mapping lỗi, clear DOM, idempotency/poll, giữ focus khi refresh. |
| `listener/src/tg_triage/admin_static/app.css` | Sửa | Token semantic và layout ba breakpoint của Product Doc. |
| `listener/src/tg_triage/secret_notices.py` | Mới | Chiếu audit bền của root, consumer + receipt riêng của bot, hợp đồng metadata. |
| `listener/src/tg_triage/telegram_io.py`, `pipeline.py`, `group_notices.py` | Sửa | Tái dùng group sender, tách guard ops dùng chung, gắn consumer vào lifecycle/cancel và reserve-before-send. Không đổi đường ticket/notice cũ. |
| `systemd/tg-triage-secretd.service` | Mới | Identity, runtime/state, ready, hardening và drain. |
| `systemd/tg-triage-admin.service`, `tg-triage.service`, `agentfleet-tmpfiles.conf` | Sửa | Group/ordering, guard cgroup, outbox chỉ đọc cho bot và đúng mode. |
| `deploy/agentfleet_deploy.py`, `deploy/README.md`, `listener/README.md` | Sửa | Khóa cùng CLI, phối hợp các process dùng venv, runbook deploy/rollback/can thiệp khẩn. Không mở rộng sang NailHub. |
| `listener/tests/test_secretd_linux.py`, `deploy/test_listener_deploy_lock.py` | Mới | Readback Linux đối với cgroup/mode và kiểm lock xuyên suốt deploy/rollback Listener. |
| `listener/tests/test_secretd.py`, `test_secret_notices.py`, `test_secret_rotation.py` | Mới | IPC/auth/admission, spool/replay, health/rollback và recovery với fake clock, systemd và transport. |
| `listener/tests/test_secrets_cli.py`, `test_secrets_store.py`, `test_secrets_admin.py`, `test_admin_service.py`, `test_admin_static.py`, `test_telegram_io.py` | Sửa | Giữ regression GĐ1, contract HTTP/DOM, đăng nhập và lifecycle. Không lấy Windows mock làm bằng chứng quyền trên Linux. |

| # · Product §6.3 | Bài kiểm và bằng chứng cần có |
|---|---|
| S1 · Đang xử lý | Fake stop 150–179s, stage đúng trật tự, POST trả ngay. Giả mất ACK, đóng tab, reload/Admin restart và retry cùng ID. Một thao tác, một audit, job tra lại sau login. Bấm lần hai/mở tab khác không sinh job thứ hai. |
| S2 · Thành công | Chạy hai nhánh. Lưu-only lúc bot dừng không có lệnh systemd, hiện hiệu lực lần tới. Restart có PID mới và health 30s, không đọc log PID cũ. Manual rollback lấy đúng bản được xác nhận, expiry đúng. |
| S3 · Đã rollback | Fake journal có ERROR/Traceback PID mới hoặc `NRestarts` tăng. Current, previous và manifest trở về snapshot. Lần chạy phục hồi khỏe mới hiển thị vàng. |
| S4 · Rollback hỏng | Fault injection hỏng restore/partial write hoặc kill helper ở mốc mutating. Không tuyên bố phục hồi, không start theo suy đoán, có lệnh status và latch. Một dòng audit hoặc báo lỗi audit rõ khi đĩa hỏng. |
| S5 · Restart bị ngắt | Bản cũ đã bền, start cũ lỗi, health không đạt hoặc manager còn job timeout/halt. Không enqueue start chồng và không trả “bot đã chạy lại”. Regression CLI Ctrl-C 130. |
| S6 · Lỗi nhập | Sai password chéo login ↔ re-auth, trường thiếu/sai, malformed frame, hết hạn ngày sai, verify lỗi/timeout, fine-grained chưa chứng minh quyền. Sai password vẫn ở form. Validation config lỗi khôi phục **trước** stop. Không thấy key/confirm_password trong response, journal, log, job, DOM, spool hay lịch sử bằng sentinel giả. |
| S7 · Bận hoặc giới hạn | CLI set/migrate, helper và deploy tranh đúng inode. Trả 409 nhanh, không xen ghi. Lượt 11 trong 60 phút trả 429, replay không trừ quota, restart helper không reset quota. Đổi invocation giữa load/POST hoặc trong probe không boot bot bị dừng. |
| S8 · Helper không chạy | Helper absent, peer mismatch và version lệch đều không ghi. Trang đọc/banner có lệnh copy an toàn. Phục hồi helper có lại history, lỗi mạng POST không tạo thao tác mới. |
| X1 · Quyền và egress | Trên Linux test Admin thật qua socket, process cùng UID với GID bot bị DAC từ chối, peer test sai cgroup hoặc đã chết/reuse bị chặn trước parse. Kiểm cấu hình primary GID mỗi process, không nới state dir. Admin vẫn bị chặn egress ngoài allowlist cũ. Probe theo cấu hình và pipe, reject đích/args tùy ý. |
| X2 · Notice và lịch sử | Audit legacy + GĐ2, 10 dòng hợp lệ mới nhất, non-sensitive projection. Bot dừng/reboot rồi gửi pending vào đúng ops, không nguồn/DM/kênh. Mô phỏng chết trước/sau reserve và ack mơ hồ, không duplicate. Spool mất quyền/hỏng không rollback key. |
| X3 · Deploy/UI | Dress rehearsal nâng từ/lùi về `bafedbf` với bản sao DB, preserve env, modes, secrets, WAL và receipts. Test wireframe ba breakpoint, keyboard/focus/copy, 8 trạng thái và banner cũ. Healthy no-restart/restart trong ngân sách đã đo, rollback dài vẫn có tiến độ. |

Vòng B chạy lại toàn bộ suite Listener theo GĐ1 (`PYTHONPATH=src python -m unittest discover -s tests -t .` trong `listener/`), thêm integration Linux với unit thật và mạng fake. Owner/controller thực hiện kiểm tra cài đặt khi GO, không dùng Telegram/GitHub thật để thử test case lỗi. Vòng A chưa chạy test triển khai hay thao tác gw-01.

## 9. Rủi ro và câu hỏi cần Owner chốt

| Rủi ro | Mức | Quyết định giảm thiểu trong thiết kế |
|---|---|---|
| Same UID hoặc PID reuse bị nhầm là Admin | Cao | GID chính riêng từ lúc exec, peer GID/UID + pidfd/cgroup chính xác, test đọc SQLite và negative trên Linux, fail closed khi thiếu hỗ trợ. |
| Môi trường khác unit, start chậm hoặc systemd job còn chạy sau timeout làm rollback key tốt | Cao | Đọc đúng env/config, deadline tách cho stop/start/health, xác nhận job/instance, giữ journal PID mới. Kiểm đặc biệt stop gần 150s và drop-in ở preflight. |
| Restart nhầm bot đang halt, hoặc helper/deploy cắt ngang một lần ghi | Cao | Guard invocation, khóa chung deploy, graceful drain, không đoán phục hồi khi trạng thái không rõ. Chỉ Owner có thể xử lý halt ngoài khóa, việc dừng khẩn luôn thắng khi phát hiện. |
| Root helper xử lý input và egress probe | Cao | Protocol nhỏ, đóng allowlist, source root-owned, privilege drop child, deadline và egress theo config chứ không theo request. |
| Một notice có thể mất khi crash đúng giữa reserve và xác nhận gửi | Trung bình | Giữ pending trước reserve, chỉ thử một lần sau reserve, audit bền là nguồn đối soát. |
| Danh tính Web bị hiểu nhầm là tên người | Trung bình | Nhãn phiên không nhận từ client, không gán tên Owner khi mọi người dùng chung password. |

### Câu hỏi cần Owner chốt trước vòng B

1. **Bật bot đang dừng:** Điều §8.1 quyết định mặc định bỏ tick, nhưng luồng cho phép tick tay. Đề xuất ban đầu Web chỉ restart bot đang chạy, còn bật từ halt/NO_GO đi theo CLI sau GO. Nếu cần tick tay trên Web, Owner muốn tín hiệu GO do root cấp và cách ngắt khẩn nào để không bật nhầm?
2. **Actor dùng mật khẩu chung:** Chấp nhận `admin-ui.<nhãn phiên>` như người thực hiện được ghi nhận, hay cần danh tính từng người? Tên cá nhân cần thiết kế auth riêng, không thể suy ra từ login hiện có.
3. **Notice và audit:** Chốt best-effort không gửi lại ca mơ hồ, giữ backlog 30 ngày, audit/notice một lần cho mỗi job nhận xử lý kể cả verify lỗi, không tạo cho POST bị chặn trước admission. Scope CLI đề xuất có cả lần đổi `admin-password` và migrate mới, chỉ gửi tên/actor/kết quả. Product §4.2 “đúng một tin” cần diễn đạt theo cam kết có thể kiểm chứng này.
4. **Verify:** Chấp nhận “chỉ kiểm định dạng” cho Telegram/model local và cho phép bỏ tick khi GitHub fine-grained không chứng minh được quyền ghi qua API đọc? Không đề xuất probe ghi thử issue hay mở lại session.
5. **Mốc 4 phút và chữ trên UI:** Chốt 4 phút là mục tiêu cho một lần restart thành công. Khi phải rollback có thể gần 8 phút, hiển thị tiến độ xuyên suốt. Nếu file cũ đã khôi phục nhưng bot không khỏe/đang halt, copy hướng dẫn kiểm trạng thái trước khi start thay vì khẳng định bot đã dừng.

### Quyết định của Owner (27/11/2026)

| # | Câu hỏi | Quyết định |
|---|---|---|
| 1 | Bật bot đang dừng từ Web | **Không.** Web chỉ restart khi bot đang chạy. Bot đang dừng (halt/chưa GO) thì Web chỉ lưu key, không hiện ô restart; bật lại bot đi theo CLI sau GO. |
| 2 | Người thực hiện khi dùng chung mật khẩu | Ghi `admin-ui.<nhãn phiên>`, không gán tên người. Danh tính từng người là dự án riêng. |
| 3 | Tin báo và audit | Đồng ý best-effort như §6: không tự gửi lại ca mơ hồ, giữ backlog 30 ngày, audit là nguồn đối soát; báo cả Web lẫn CLI GĐ2 (kể cả `admin-password` và migrate ghi mới); không tạo tin cho POST bị chặn trước admission. |
| 4 | Verify | Chấp nhận "chỉ kiểm định dạng" cho Telegram/model local và "chưa xác nhận quyền ghi" cho token GitHub fine-grained; người dùng vẫn lưu được. Không probe ghi thử. |
| 5 | Mốc 4 phút | Không hỏi riêng; áp dụng đề xuất ở câu 5 phía trên: 4 phút là mục tiêu cho một lần restart thành công, ca rollback có thể gần 8 phút và UI hiện tiến độ suốt quá trình. |

## 10. Task và ước lượng

| Task vòng B | Công dev | Điều kiện / kết quả |
|---|---|---|
| T1 · Engine rotation, health và audit dùng chung | 1,5 ngày | Tách CLI, giữ behavior cũ, test snapshot và deadline |
| T2 · IPC, auth peer, job/quota và recovery | 1,5 ngày | Sau hợp đồng T1, negative test pidfd/cgroup/admission |
| T3 · Probe cách ly, status và lịch sử | 1 ngày | Kế thừa GĐ1, kiểm egress và readback không lộ metadata nhạy cảm |
| T4 · HTTP, CSRF và re-auth | 1 ngày | Auth/Origin/lockout và lỗi hợp đồng |
| T5 · Panel, polling, history và responsive | 1 ngày | Ba breakpoint, đủ 8 trạng thái |
| T6 · Outbox và bot consumer | 1 ngày | Gắn sender thật, kiểu dữ liệu và receipt bền |
| T7 · Unit, deploy lock và runbook rollback | 1 ngày | Pilot Linux, giữ tương thích `bafedbf` |
| T8 · Tích hợp, test lỗi và nghiệm thu stage | 1,5 ngày | Ma trận §8, reviewer không phải executor |
| **Tổng** | **9,5 ngày dev** | Chưa tính lịch review, ký GO và cut-over Owner. Dự phòng riêng nếu kernel/cgroup gw-01 không đạt. |

## Lệch so với thiết kế

- Python trên gw-01 không export `SO_PEERPIDFD`. Bản này dùng số UAPI Linux `77` trên các kiến trúc đã định danh dùng ABI asm-generic, thử socket thật lúc startup và từ chối nếu kernel không hỗ trợ. Không hạ về xác thực chỉ bằng UID/PID.
- CLI giữ bước probe và kiểm định dạng trước khi nhận thao tác ghi như GĐ1. `secrets set --verify` cho lưu khi GitHub fine-grained chỉ xác nhận được quyền đọc, theo quyết định §9. `secrets verify` độc lập vẫn trả lỗi xác nhận quyền ghi như GĐ1. Chỉ luồng Web qua helper dùng probe con hạ quyền với deadline tổng. Audit CLI giữ trường độ dài cũ, HTTP và notice không đưa trường đó ra.
- Khi deploy Listener đang dừng, driver cài và đối chiếu mã nhưng ghi `health_skipped`, không bật bot để có kết quả health. Admin/helper được controller bật theo runbook sau khi nhả khóa. Readback unit thật và egress trên gw-01 vẫn thuộc controller sau review.

### Vòng C — sau review

- ACK recovery dùng outcome `recovery_required` rõ ràng, chỉ ghi dòng audit còn thiếu và chỉ gỡ latch sau khi audit đã được fsync. Mã audit lạ bị từ chối bằng lỗi chuẩn hóa, không ghi lại mã lạ vào log.
- Health quét toàn bộ journal đã lọc theo PID/invocation, theo khối giới hạn bộ nhớ và không cắt theo số dòng. Cảnh báo stderr với exit 0 không làm rollback. Deadline lệnh `show` và `start` lúc rotation là 60 giây mỗi lệnh, `stop` giữ 180 giây. Đọc journal có trần 60 giây. Chỉ kiểm nhanh phục vụ IPC dùng 1,5 giây. Trần lỗi khi manager chậm có thể vượt mốc trải nghiệm bình thường ở §9.
- Thay trình tự bật lại ở ghi chú vòng B. Sau khi nhả khóa ghi, deploy và rollback phục hồi Admin/helper nào đã active trước đó, helper trước Admin. Bản `bafedbf` không có helper nên chỉ phục hồi Admin nếu trước đó active, không kéo helper qua `Wants`. Bot vẫn không tự bật nếu trước thao tác đã dừng.
- Kiểm tài khoản hệ thống trước khi thay code GĐ2. Lệnh tạo group/user do Owner chạy theo runbook, driver không tự tạo. Probe con vẫn chỉ nhận cấu hình đã chọn và key từ stdin của root parent, không mở `listener.toml` hay file key.
- Cursor outbox đọc lại từ offset 0 khi đổi device/inode hoặc bị truncate, không chiếu lại event đã có. `LimitNOFILE=256`, giữ các giới hạn kết nối hiện có. Bài Chromium không dùng `--single-process`. `admin-passwd --out` vẫn là lệnh legacy không có audit/notice.
- Chỉ test tĩnh đọc hai unit Admin/helper mới được skip khi manifest của wheel stage xác nhận hai fixture này không được đóng gói. Checkout đầy đủ phải có cả hai unit và kiểm directive. Kiểm kernel, peer GID, DAC và quyền file vẫn chạy theo điều kiện Linux/root như cũ.

### Vòng D — sau review lần hai

- ACK root dùng chung writer lock. Nếu không dò được vị trí audit cũ do thay inode, truncate, mất file, sai mode hoặc quá cửa sổ quét 64 KiB, ACK thêm dòng `recovery_required` vào log hiện hành. File audit thường do root sở hữu nhưng sai mode được giữ trong thư mục cách ly `0700` và log hiện hành được tạo lại `0600`. Không gỡ latch nếu không ghi audit an toàn. Đồng bộ file audit và thư mục cha xong mới gỡ latch. ACK lặp của ID đã xác nhận trả mã 0, không ghi thêm dòng.
- ACK có thể ghi lại `event_id` nếu không kiểm chứng được audit cũ. Khi gặp hai payload khác nhau cùng ID, outbox giữ payload đã ghi trước, log mã cố định `secret_notice_event_conflict`, bỏ qua dòng xung đột và tiếp tục các notice sau.
- `secretd --list-recovery` chỉ chạy bằng Linux root, đọc ledger và hiển thị ID, thời điểm UTC, tên key, outcome của job còn latch. Deploy từ chối kèm các ID đó. Lệnh list và ACK không cần helper hay socket đang chạy.
- Giữ fail-closed nếu đọc journal không thành công hoặc quá 60 giây. Rotation trả `restart_interrupted`, khôi phục key cũ trên đĩa và không tự restart lần nữa vì chưa xác nhận được health. Bot đang chạy có thể vẫn dùng key mới trong bộ nhớ. UI và CLI yêu cầu `sudo tg-triage secrets status` và kiểm tra bot thủ công trên server trước khi khởi động lại. Không đổi mã outcome HTTP/IPC.

### Vòng E — đổi đường dẫn audit (01/12/2026)

- Ubuntu cấp `/var/log` cho `root:syslog` mode `0775`. Không nới `_trusted_parents` hay `_trusted_directory`. Audit hoạt động chuyển sang `/var/lib/tg-triage-audit/secrets-audit.log` mode `0600 root:root` trong thư mục `0700`. `ReadWritePaths` chuyển theo. `/var/log/tg-triage` chỉ giữ lịch sử cũ.
- Writer nhập nguyên byte dưới `.lock`, hoặc Owner chủ động chạy `secrets migrate-audit`. Nguồn root-owned đọc qua descriptor không theo symlink. Đích chỉ được công bố từ file tạm đã fsync, không ghi đè. Dấu `.audit-var-lib` ngăn nhập lại. Lệnh nhập từ chối nếu đích đã có nhưng khác nội dung. Deploy/rollback không khôi phục đích audit khác sau cut-over.
- Helper và Admin history dùng cùng đích mới. Cursor thấy inode mới, đọc lại từ 0 và dựa vào `event_id` cùng outbox/receipt cũ để giữ notice chưa gửi mà không gửi trùng.

### Vòng F — chỉ nhập audit theo lệnh Owner

- Thay nhập tự động Vòng E bằng `secrets migrate-audit` dưới `.lock`. Chỉ cài mới không có nguồn mới cho `--no-legacy`. Marker lưu fingerprint legacy cùng digest để chứng minh prefix. Writer và maintenance chỉ stat leaf không theo symlink, không đọc nội dung. Hai lý do API cố định là `audit_migration_required` và `audit_legacy_changed`.
- Lần chuyển hoặc nâng lại từ bản cũ, driver giữ helper và Admin dừng sau deploy. Owner nhập audit trước rồi mới bật helper, sau đó cài/restart Admin. Rollback thủ công đổi đường dẫn cần `--allow-audit-path-change` có cảnh báo và kết quả lưu lại. Kiểm mount ghi của helper được bật lại. Sau rollback, Owner tự đối soát phần append và dùng `--confirm-reconciled` để xác nhận, không có auto-merge.

### Vòng G — retire legacy và rollback helper không tương thích

- Retire chạy dưới writer lock sau khi bản lưu root-owned khớp size và digest legacy đã xác nhận. Không gỡ file nếu có byte chưa xác nhận, không cho logrotate phủ thư mục cũ. Marker `retired` cho phép legacy vắng mặt. Legacy xuất hiện lại báo `audit_legacy_reappeared`. Lỗi quyền/namespace báo riêng `audit_legacy_unsafe`.
- Driver restore code nhưng giữ helper dừng nếu target không có helper, thiếu mount ghi hoặc audit ancestor không an toàn. Kết quả ghi `helper_restart_deferred`. Giữ một tên tmpfiles trên gw-01 là `/etc/tmpfiles.d/agentfleet.conf`.

### Vòng H — lịch sử legacy mới sau retire

- Khi legacy xuất hiện lại và không khớp prefix đã retire, `--confirm-reconciled` chỉ nhận nếu Owner đã nối toàn bộ file mới, đủ dòng, ở cuối audit đang dùng. Nếu prefix khớp thì vẫn chỉ xác nhận suffix. Archive retire không được có quyền group/other.

### Vòng I — `codex-auth`: tài khoản OAuth Codex của App Server (07/12/2026)

Key thứ chín trong `CATALOG`, tên `codex-auth`, mô tả "Tài khoản Codex (App Server)". Khác mọi key còn lại: **token không là file trong `/etc/tg-triage/secrets`**, store không giữ bản sao và không có manifest cho nó. `required` chỉ khi `code_repro.transport = "app_server"` (tham số `app_server` của `required_names`; `config.py::_required_secrets` phải truyền `app_server=(transport == "app_server")`). CLI `secrets set/rollback/verify codex-auth` từ chối tên ngay khi đọc tham số. Owner quản lý tài khoản qua Admin UI.

**Nơi giữ token.** Duy nhất `CODEX_HOME/auth.json` (`/var/lib/tg-triage-codex`, `0600 codexapp`). Bản trước: `CODEX_HOME/auth.json.prev`, là snapshot bản **đang chạy** lúc đổi (App Server tự làm mới token nên bản đang chạy khác bản đã dán). Metadata (email che, gói, thời điểm verify, `ref` của bản trước) do `secretd` giữ ở `/var/lib/tg-triage-secretd/codex-auth.json` (`0600`, root), không có token.

**Tiến trình con.** `secretd` chạy `python -I -B -m tg_triage.codex_auth` với môi trường tối thiểu (`LANG`), gửi `{"op","auth"}` qua stdin. Con hạ quyền **trước** khi đọc stdin hay đụng `CODEX_HOME`: `setgid(codexapp)` → `setgroups([])` → `setuid(codexapp)` → kiểm không lấy lại được root (`setuid(0)` phải lỗi) → `umask 077`. `secretd` không có `CAP_KILL` nên không kết thúc được con đã đổi uid: con đặt `alarm(85 s)` trước khi tra định danh hệ thống. Đầu ra là một dòng cố định (email che, gói, mã), không token, không output CLI, không đường dẫn.

**Kiểm định dạng** (`validate_auth_json`, sai ⇒ `bad_format`, không echo). JSON object ≤ 64 KiB, không trùng khóa, `auth_mode` vắng hoặc `chatgpt`, `tokens` là object có `id_token` (JWT 3 đoạn), `access_token`, `refresh_token` là chuỗi không rỗng, `account_id`/`last_refresh` vắng, null hoặc chuỗi. Nguồn: `AuthDotJson` (`codex-rs/login/src/auth/storage.rs`, dòng 53) và `TokenData` (`codex-rs/login/src/token_data.rs`, dòng 11) tại tag `rust-v0.169.1`.

**Verify và cài.**

| Bước | Hành động | Lỗi ⇒ mã cố định |
|---|---|---|
| 1 | Dọn `.verify-*`, `.prev-*` cũ. Tạo `CODEX_HOME/.verify-<id>` `0700`, ghi bản dán `auth.json` `0600` | `write_failed_rolled_back` |
| 2 | Chạy `/opt/codex-app/node_modules/.bin/codex app-server` (stdio, `CODEX_HOME`=thư mục tạm, cwd = thư mục tạm), `initialize` (+ `experimentalApi`), `initialized`, `account/read {"refreshToken": true}`, tổng 60 s | `verify_failed` + `check` |
| 3 | Đạt khi `account.type == "chatgpt"`; lấy `email` (che `a***@domain`) và `planType` (`[A-Za-z0-9_-]{1,32}`, khác ⇒ null) | `account` null/khác chatgpt ⇒ `auth`; lỗi JSON-RPC `-32600` ⇒ `auth`, `-32603` ⇒ `auth` cho lỗi 401, thiếu workspace hoặc thiếu account ID theo mã nguồn CLI ghim. Các lỗi `-32603` còn lại ⇒ `network`, mã khác ⇒ `unsupported`; hết 60 s ⇒ `timeout`; không chạy được CLI (không có file, exit 126/127) ⇒ `cli_missing`; CLI thoát/trả rác ⇒ `unsupported` |
| 4 | Đọc lại `auth.json` trong thư mục tạm (bản **sau verify**, có thể token đã xoay, CLI xoá file khi từ chối hẳn) và kiểm lại định dạng | file mất/sai ⇒ `auth` |
| 5 | `auth.json` đang chạy được chép sang `.prev-<id>` rồi đổi tên đè `auth.json.prev`; sau đó `.verify-<id>/auth.json` đổi tên đè `auth.json`; dọn thư mục tạm. Chỉ sao lưu bản đang chạy nếu hợp lệ. Giữ bản trước đã có nếu bản đang chạy vắng hoặc sai định dạng | `write_failed_rolled_back` trước lần đổi file đầu tiên, `recovery_required` nếu file có thể đã đổi |

Lỗi verify giữ nguyên tài khoản hiện tại. Tiến trình con dọn thư mục tạm khi thoát bình thường và dọn phần còn sót ở lần chạy kế tiếp. `account/read` ở 0.169.1 chỉ ghi log khi làm mới token thất bại rồi vẫn đọc tài khoản từ cache (`account_processor.rs`, `refresh_token_if_requested`; `workspace_routing.rs`, `get_account`). Bằng chứng "token còn sống" là việc dò workspace routing tới OpenAI trong cùng lời gọi (lỗi ⇒ `-32603`), không phải bản thân việc làm mới.

**Rollback.** Đọc `auth.json.prev`: không có ⇒ `no_previous`; sai định dạng hoặc verify lỗi (bất kể `check`) ⇒ `previous_invalid`, giữ bản hiện tại, `check` ghi lý do. Đạt ⇒ cài đúng như bước 4–5 với bản sau verify của bản trước; bản đang chạy thành `auth.json.prev` (hoán đổi).

**IPC.** `status` thêm `codex: {configured, account, plan, verified_at, previous_available}` (luôn có; `verified_at` dạng `YYYY-MM-DDTHH:MM:SSZ`) và `previous["codex-auth"] = {available, updated_at, ref}` (`ref` là mã ngẫu nhiên 64 hex đổi mỗi lần bản trước đổi, không liên quan token; `previous_available` luôn bằng `available`). `set`/`rollback` với `name = "codex-auth"`: `restart` phải `false` (`true` ⇒ `bad_request`), `expires_at` phải `null`, ô verify luôn bật. Thành công trả `saved_next_start` (đổi xong, áp dụng ở kết nối App Server kế tiếp), bot không restart. Mã khác: `bad_format`, `verify_failed` (+ `check` ∈ `auth|network|timeout|unsupported|cli_missing`), `write_failed_rolled_back`, `no_previous`, `previous_invalid`. Giới hạn riêng cho tên này: value 64 KiB (`value_limit`) và khung `6 × 64 KiB + 4 KiB` (`frame_limit`); các key khác giữ 4 KiB / 16 KiB (đoạn "payload mỗi chiều từ 1 đến 16.384 byte" ở §3.1 chỉ còn đúng cho chúng). Audit và notice ops dùng nguyên cơ chế cũ với `name = "codex-auth"`, không token, không email.

**systemd.** `tg-triage-secretd.service`: `TasksMax` 24 → 160, vì cây tiến trình `codex app-server` (Node + Rust tokio) cùng cgroup với `secretd`; `tg-triage-codex-app@.service` cho cây này 128. Không thêm capability.

Trên gw-01, khi khai báo `User=root` cùng `NoNewPrivileges=yes`, helper khởi động thiếu `CAP_SETUID` trong tập permitted và effective. Tiến trình verify `codex-auth` vì vậy không hạ được quyền xuống `codexapp`. Mất capability này cũng chặn `secret_verify.isolated_verify` chạy `secretd-probe` dưới UID/GID `tg-triage-probe` bằng `subprocess.run(user=…, group=…)`. Khi lệnh khởi chạy báo `OSError`, hàm trả lỗi `verify_failed` qua `ConfigError` trước bước ghi. Vì vậy, GitHub token, `model-key.json` và `router-key` được kiểm tra qua probe có thể đã báo `verify_failed` dù giá trị hợp lệ, mà job không bị khóa chờ đối soát. Owner nên xem lại các kết quả `verify_failed` trước đây trong audit log secrets. Unit dùng UID root mặc định và giữ `NoNewPrivileges=yes` cùng `CapabilityBoundingSet` hiện có.

**Đối soát.** Nếu mất xác nhận sau khi tiến trình con bắt đầu, lỗi sau lần đổi tên đầu tiên, hoặc không ghi được metadata/audit sau khi cài, job chốt `recovery_required` và khóa thao tác đổi key. Owner dùng `secretd --list-recovery` theo mục GĐ2 của [hướng dẫn deploy](../../deploy/README.md). Đối chiếu job với trạng thái file trên máy chủ và kiểm thử tài khoản qua App Server trong cửa sổ bảo trì, tránh xuất nội dung token. Chỉ ACK job sau khi xác định trạng thái thực. ACK gỡ khóa. Nếu lần cài đã thay tài khoản thành công, `auth.json.prev` giữ snapshot của tài khoản vừa chạy và Owner có thể verify lại bản đó qua UI sau khi ACK.

**Giới hạn đã biết.** Khi mất metadata, UI có thể báo chưa cấu hình dù `auth.json` còn. Đổi lại qua UI sẽ tái lập metadata. Trước lần đổi hoặc rollback, cho các ca Code Repro đang chạy kết thúc và tạm ngừng nhận ca mới để tránh App Server đang sống ghi token làm mới lên tài khoản vừa cài.

### Vòng J — `codex-model`: model Code Repro của App Server (07/12/2026)

**Lưu trữ.** File hiện tại mặc định là `/etc/tg-triage/secrets/codex-model` (`0640 root:tglistener`), bản trước là `/etc/tg-triage/secrets/.prev/codex-model` (`0600`, owner root). Mỗi file thường chứa đúng một ID ASCII khớp `MODEL_RE` (`[A-Za-z0-9._:-]{1,128}`) và một ký tự LF cuối. Reader kiểm mode và owner trên Unix, từ chối symlink. Trước khi mở kết nối mỗi ca, bot đọc lại hai mục `model` và `models` từ cùng file TOML lúc khởi động và dùng parser chung. Nếu tải lỗi, bot dùng hai giá trị lúc khởi động và ghi `code_repro_app_server_model_config_reload_failed` một lần khi chuyển vào trạng thái lỗi. Lựa chọn đã lưu bị thiếu, lỗi hoặc ngoài danh sách khiến ca dùng model mặc định vừa phân giải.

**IPC.** Admin nhận `POST /api/secrets/codex-model` với `value` là ID đã chọn, hoặc `POST /api/secrets/codex-model/rollback` với `prev_ref` từ `previous["codex-model"].ref`. Cả hai dùng CSRF, idempotency key, mật khẩu Admin nhập lại và polling job hiện có. Sau khi xử lý mật khẩu, Admin gọi `set` hoặc `rollback` với `name="codex-model"`, `restart=false`, `bot_ref=null`. Riêng `set` luôn có `verify=true`, `expires_at=null`, `model_ref=null`. Helper kiểm tra App Server đang được chọn trong cấu hình và ID còn trong danh sách. Rollback kiểm lại bản trước bằng `prev_ref` và danh sách hiện hành rồi ghi dưới cùng writer lock, bỏ qua bước chạy thử. Bản trước không còn hợp lệ trả `previous_invalid`. Thành công trả `saved_next_start`; bot dùng lựa chọn từ ca tiếp theo.

**Chạy thử model.** `secretd` khởi chạy `python -I -B -m tg_triage.codex_model_smoke`, đưa `{"model":"<id>"}` qua stdin. Tiến trình con hạ UID/GID xuống `codexapp`, bỏ nhóm bổ sung, rồi mở relay App Server bằng một `socketpair` riêng. Relay dùng cùng tài khoản OAuth và chỉ nhận ca giả, với công cụ và ảnh bị tắt. Tiến trình con kiểm hợp đồng kết luận Code Repro. Kết quả trên stdout chỉ gồm `{"ok":true}` hoặc `{"ok":false,"check":"<mã cố định>"}`. Nội dung model và lỗi upstream dừng ở tiến trình con. Tiến trình chạy thử và relay kế thừa sandbox của `tg-triage-secretd.service` với `LimitNOFILE=256` và `TasksMax=160`. Các giới hạn `MemoryMax`, `TasksMax=128` và `SystemCallFilter` của unit App Server không áp dụng.

Ngân sách probe là 60 giây. Tiến trình con tự ngắt sau khoảng 70 giây và tiến trình cha chờ tối đa 75 giây. Writer lock bao trùm khoảng chờ tối đa 75 giây, cộng thời gian tải lại cấu hình để kiểm danh sách trước khi ghi. Helper tính quota dùng chung 10 lượt ghi mỗi giờ ngay khi nhận job, kể cả chạy thử thất bại.

Trước khi mở writer và nhận job `codex-model set`, helper dùng lệnh cố định `systemctl list-units 'tg-triage-codex-app@*.service' --state=active,activating,deactivating,reloading --no-legend --plain --no-pager` với timeout 1,5 giây. Chỉ danh sách rỗng từ truy vấn thành công mới cho chạy thử. Có phiên hoạt động, timeout hoặc lỗi đọc trạng thái đều trả `code_repro_busy` qua HTTP 409. Admin hiện “Bot đang xử lý ca Code Repro — thử lại sau ít phút. Chưa đổi model.” Lần từ chối chưa tạo job nên không tiêu quota hay thêm dòng audit. Lưu lại mặc định dùng cùng đường `set`. Rollback bỏ qua truy vấn riêng này vì không chạy thử.

Truy vấn systemd chỉ là ảnh chụp trạng thái trước khi nhận job. Owner chấp nhận ca mới có thể mở App Server sau lần kiểm tra hoặc trong khoảng 70 giây chạy thử. Sao chép `auth.json` không cô lập refresh token. Nếu probe làm mới bằng bản sao, OpenAI vẫn xoay token phía máy chủ.

**Trạng thái.** IPC `status.codex_model` có thể là `null` hoặc chứa các trường sau.

| Trường | Nội dung |
|---|---|
| `transport` | `app_server` hoặc `router`. |
| `default`, `allowed` | ID mặc định trong cấu hình và danh sách đã duyệt, tối đa 8 ID. |
| `selected`, `selected_state` | ID đã lưu nếu đọc được và hợp lệ về định dạng, hoặc `null`. Trạng thái là `none`, `ok`, `not_allowed`, `bad_format` hoặc `unreadable`. |
| `effective` | ID hợp lệ dùng cho ca tiếp theo. Phải thuộc `allowed` hoặc bằng `default`. |
| `updated_at`, `previous` | Giờ cập nhật ở manifest và ID của bản trước. Từng trường có thể là `null`. |

Admin kiểm mọi ID bằng `MODEL_RE` trước khi chiếu dữ liệu. Với router chưa đặt model, Admin chiếu mặc định và model hiệu lực trống thành `null` và bỏ phần tử trống khỏi danh sách. Nếu block sai hợp đồng, trang nhận `codex_model: null`. Tham chiếu rollback nằm riêng ở `previous["codex-model"]`.

**Audit và đối soát.** Khi nhận `set` hoặc `rollback` cho `codex-model`, helper lưu ID công khai đã kiểm tra vào cột nullable `jobs.model` trong `jobs.sqlite3`. Helper tự thêm cột khi mở DB cũ. Các job cũ và các key khác có giá trị `NULL`. Nếu recovery hoặc ACK cần ghi dòng audit mới, ID đã lưu được chiếu vào trường `model` của audit và notice ops. Việc đọc trạng thái job trên Admin vẫn giữ hợp đồng cũ.

**UI.** Khối **Model Code Repro (App Server)** nằm trong thẻ tài khoản Codex. Chín trạng thái đã duyệt gồm tóm tắt hiện tại, chọn model và nhập lại mật khẩu, đang chạy thử, đã lưu, thất bại, xác nhận quay về, lựa chọn đã ra khỏi danh sách, chỉ có một model và router. Bộ chọn đánh dấu `(mặc định)`. Ở trạng thái `not_allowed`, người dùng có thể lưu chính model mặc định qua `set` kể cả khi chỉ còn một model. Cách này chạy thử và ghi audit cho đúng ID, độc lập với bản trước. ID đó trở thành lựa chọn của Admin và vẫn dùng được nếu Owner đổi mặc định nhưng giữ ID trong danh sách. Một model hợp lệ duy nhất chỉ hiển thị bộ chọn bị khóa. Với `bad_format` hoặc `unreadable`, khối báo “Lựa chọn model đã lưu bị lỗi — đang dùng mặc định <id>.” Router chỉ hiển thị tóm tắt. Sau khi lưu, khối thu gọn và báo hiệu lực từ ca kế tiếp.

| `check` khi `verify_failed` | Thông báo |
|---|---|
| `model_refused` | Tài khoản không dùng được model này. Đã giữ model cũ. |
| `auth` | OpenAI không xác thực được tài khoản. Đã giữ model cũ. |
| `network` | Không kết nối được với OpenAI. Đã giữ model cũ. |
| `timeout` | Chạy thử model quá thời gian. Đã giữ model cũ. |
| `rate_limited` | OpenAI đang giới hạn yêu cầu. Đã giữ model cũ. |
| `invalid_reply` | Kết quả chạy thử không hợp lệ. Đã giữ model cũ. |

### Vòng K — Chọn mức suy luận Code Repro (08/12/2026)

Vòng K mở rộng `codex-model` ở Vòng J thành một cặp. Tệp hiện tại và `.prev` dùng một dòng ASCII `<model>[ <effort>]` kết thúc bằng LF. Cặp không ghim mức suy luận dùng định dạng cũ `<model>` với LF. Parser `parse_choice` dùng chung cho file, Admin và IPC. File hiện tại là `0640 root:tglistener`, bản trước là `0600 root`. Reader kiểm owner, mode và loại tệp.

Bot tải lại `model`, `models`, `effort` và `efforts` mỗi ca. Cấu hình lỗi dùng bản lúc khởi động. Lựa chọn đã lưu vắng, sai định dạng hoặc ra khỏi danh sách sẽ dùng cả cặp mặc định. Chọn “Theo cấu hình” dùng `effort` trong TOML nếu có, hoặc bỏ trường `effort` khi gọi model. Relay chỉ chấp nhận `low`, `medium`, `high` trong `turn/start`. Stage triển khai đầu tiên dùng mức mặc định phía model.

Mỗi lần lưu chạy một smoke, kiểm tra mật khẩu và giữ một bản trước của cả cặp. Child nhận JSON `{"model": "...", "effort": null}` hoặc một mức đã cho phép, dùng relay giới hạn trong phiên thử bằng văn bản. Khi lựa chọn kế thừa mức từ TOML, smoke thử đúng mức hiệu lực lúc nhận job. Nếu mức mặc định thay đổi trước bước ghi, helper trả `model_changed`. Helper kiểm lại allowlist trước khi ghi và kiểm cặp bản trước trước khi rollback. Rollback dùng `prev_ref` và khôi phục cả cặp mà không chạy smoke.

`status.codex_model` bổ sung `default_effort`, `efforts`, `selected_effort`, `effective_effort`, `previous_effort` và trạng thái `effort_not_allowed`. Admin chỉ cho sửa khi helper gửi hợp đồng mới hợp lệ, transport là App Server và helper sẵn sàng ghi. Khu vực **Code Repro** nằm riêng trong **Key & cấu hình**, có combobox chọn model (tìm trong danh sách) và ô chọn mức suy luận, theo [Design System Select và Combobox](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md). Kết quả theo ID job, cặp lựa chọn và tham chiếu rollback. Mật khẩu chỉ dùng để xác nhận lần ghi.

DB thêm cột nullable `jobs.effort` và `model_usage.effort`. Lịch sử job cũ giữ giá trị NULL. Audit và notice của `codex-model` ghi ID model và mức đã chọn nếu có, kể cả kết quả đối soát sau gián đoạn. Tầng Code Repro ghi mức hiệu lực trong usage và `classification_runs.effort` cho lượt gọi App Server, gồm lần thử lại kết nối trong usage. Giá trị mặc định phía model và lượt router giữ NULL. Chi tiết trace có thể hiển thị enum, còn nội dung suy luận riêng của App Server không lưu.

## Changelog

| Phiên bản | Ngày giờ | Thay đổi |
|---|---|---|
| v1.0.0 | 27/11/2026 17:18 | Bản thảo vòng A. Chốt đề xuất ranh giới helper, job ghi không giữ key, giao notice qua bot, hợp đồng HTTP/IPC và đường deploy/rollback. |
| v1.0.0 | 27/11/2026 17:40 | Ghi 5 quyết định của Owner vào §9 (chưa phát hành bản nào trước đó nên giữ số phiên bản). |
| v1.0.0 | 27/11/2026 18:20 | Ghi chênh lệch triển khai vòng B và các điểm cần readback trên Linux. |
| v1.0.0 | 27/11/2026 19:19 | Ghi thay đổi vòng C sau review về ACK, health, deploy, cursor, provisioning và test. |
| v1.0.0 | 27/11/2026 20:12 | Ghi thay đổi vòng D về ACK khi không dò được audit, list recovery, xung đột notice và hướng dẫn khi mất xác nhận health. |
| v1.0.0 | 01/12/2026 10:00 | Vòng E chuyển audit sang `/var/lib`, nhập giữ `event_id` và chặn đổi log khi deploy/rollback. |
| v1.0.0 | 01/12/2026 11:03 | Vòng F chuyển sang nhập tường minh, chặn drift legacy và hỗ trợ rollback đổi audit được duyệt. |
| v1.0.0 | 01/12/2026 12:00 | Vòng G thêm retire có kiểm chứng, phân biệt legacy unsafe và giữ helper không tương thích dừng. |
| v1.0.0 | 01/12/2026 12:44 | Vòng H cho xác nhận lịch sử mới sau retire và siết mode archive. |
| v1.0.0 | 07/12/2026 | Vòng I thêm key `codex-auth`: tài khoản OAuth Codex của App Server, verify bằng `codex app-server`, IPC `status.codex`, `TasksMax` 160. |
| v1.0.0 | 07/12/2026 | Dùng UID root mặc định cho helper để `codex-auth` và `secretd-probe` hạ quyền khi verify với `NoNewPrivileges=yes`. |
| v1.0.1 | 07/12/2026 22:43 | Vòng J ghi định dạng file `codex-model`, IPC, tiến trình chạy thử, trạng thái Admin và thông báo lỗi. |
| v1.0.2 | 07/12/2026 23:08 | Ghi cách tải lại model theo ca, cột job phục vụ đối soát, lưu lại model mặc định, cảnh báo dữ liệu lỗi và giới hạn sandbox, khóa, quota. |
| v1.0.3 | 07/12/2026 23:50 | Thêm kiểm tra phiên App Server trước khi nhận job chạy thử, mã Admin, cách tính quota và giới hạn của truy vấn trạng thái. |
| v1.0.4 | 08/12/2026 | Vòng K thêm bộ chọn mức suy luận và mô tả định dạng cặp, tương thích phiên bản, chạy thử, quay về và đối soát. |
| v1.0.5 | 23/12/2026 19:35 | Sửa mô tả Code Repro: model là combobox, mức suy luận là ô chọn theo Design System Select và Combobox. Không đổi hợp đồng. |
