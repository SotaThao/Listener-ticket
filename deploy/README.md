# THINKPAD: isolated services, cutover and rollback

Owner/controller commands only. Nothing below has been executed on production by the
agent. Use a reviewed split commit and finish the independent production gate first.
Keep configs, credentials, sessions, browser profiles and backups outside Git.

Before inviting anyone to Listener Admin, follow the [personal accounts runbook](../Docs/02-engineering/admin-people-noissue_runbook_261227_v1.0.0.md).
Install the Admin `people.conf` drop-in and upgrade the Admin, secrets helper, delivery workers and Listener sender together.
The staged unit fixture does not install the drop-in.

For GĐ2 on `gw-01`, check the [capture records and release checklist](../Docs/04-tasks/code-repro-runtime-noissue_handoff_261216_v1.0.0.md) and the [worker deployment and rollback runbook](../Docs/02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md) for the reviewed commit. Verify free space and worker write access beside `[gd2].db_path`. Keep the two private journal files outside the image vault.

## Build stages from one commit

~~~sh
python deploy/build_wheel.py --service listener --commit <REVIEWED_COMMIT> --stage <LISTENER_STAGE>
python deploy/build_wheel.py --service nailhub --commit <REVIEWED_COMMIT> --stage <NAILHUB_STAGE>
~~~

Transfer the complete stage: wheel, build.json, source.tar and source/. The real staging
code includes repo-root config/systemd/.env.example fixtures used by the package tests,
from the same archive/commit as the package. Worktree edits are not production inputs.
Use the offline dependency wheel cache at /var/cache/agentfleet/wheels.

For Listener, the source archive includes the tracked Admin, secrets helper,
and code-sync systemd units and the published Evidence export script when
present in the selected commit. These fixtures support staged tests. Linux
kernel and DAC tests still require a suitable host.

The deploy driver reads code-sync and Codex App Server units from the reviewed
commit in the trusted Git checkout. Keep that commit available locally and
verify the installed units separately on gw-01. The bot's own drop-in for the App
Server (`systemd/tg-triage.service.d/codex-app.conf`) is never installed by a deploy:
only `codex-app enable` writes it, from the checkout the driver runs from. The stage does not carry the
App Server unit fixtures, so `listener/tests/test_codex_app_units.py` skips
their cases there and runs in the full checkout.

## Giá model và gói tháng

Áp dụng cho bản Listener có `tg_triage.model_prices`. Chỉ thực hiện sau khi Owner duyệt cửa sổ triển khai. Ghi lại release, trạng thái các unit và bản sao các file sắp thay. Để các job ghi cài đặt và Agent đang chạy kết thúc trước khi đổi bản.

1. Triển khai wheel Listener đã duyệt theo quy trình bên dưới. Dùng cùng bản cho bot, `tg-triage-secretd` và Admin. Cập nhật các bản mã đang dùng của `listener/gd2-native` theo runbook của từng worker, gồm `add-vendor.sh`, `vendor-agent.mjs`, `vendor-chat.mjs`, `gd2-runner.mjs`, `microbig-gd3.mjs`, `nexora-agent.mjs`, `stage-settings.mjs`, `price-check.mjs` và `PRICE-CHECK.md`. Khởi động lại các tiến trình giữ mã cũ theo trạng thái trước khi chuyển. Bot tự bổ sung cột `auth_kind` khi mở CSDL. Chỉ các lượt mới ghi thêm cách đăng nhập.
2. Từ gốc cây nguồn đã duyệt, chạy bằng Bash với quyền quản trị. Dùng lại thư mục runtime của quota. Không sửa `IPAddressDeny` của Admin, không truyền key hay file môi trường của bot cho dịch vụ mới. Tắt `tg-model-prices.timer` vì kiểm tra giá chỉ chạy bằng Agent khi Owner bấm **Kiểm tra giá ngay**.

~~~sh
install -d -m 0755 /etc/systemd/system/tg-triage-admin.service.d
install -m 0644 systemd/tg-triage-admin.service.d/quota.conf /etc/systemd/system/tg-triage-admin.service.d/
install -m 0644 systemd/tg-model-prices.{service,path} /etc/systemd/system/
systemd-analyze verify /etc/systemd/system/tg-model-prices.{service,path}
systemctl daemon-reload
systemctl disable --now tg-model-prices.timer 2>/dev/null || true
chown -R tglistener:tglistener /run/tg-model-prices 2>/dev/null || true
systemctl try-restart tg-triage-secretd.service
systemctl try-restart tg-triage-admin.service
systemctl enable --now tg-model-prices.path
~~~

3. Kiểm tra sau cài. Dịch vụ chỉ chạy theo yêu cầu qua `tg-model-prices.path` khi Chủ bấm **Kiểm tra giá ngay** (ghi yêu cầu JSON vào `/run/tg-triage-admin/prices-asked`). `tg-model-prices.service` chạy Node.js (`price-check.mjs`) dưới `tglistener` và gọi Agent đã chọn ở hàng **Kiểm tra giá model** trong `microbig-sandbox.sh`, không dùng Python và không thấy `secretd` hay phiên Telegram. Kết quả hợp lệ được ghi nguyên tử ra `/run/tg-model-prices/prices.json`: model chưa có giá được tự động cập nhật kèm nguồn và tính bù, còn model đã có giá nếu lệch sẽ hiện đề xuất chờ Chủ duyệt.

~~~sh
systemctl is-active tg-model-prices.timer tg-model-prices.path
systemctl list-timers tg-model-prices.timer
systemctl show tg-model-prices.service -p Result -p ExecMainStatus
/opt/agentfleet/listener/.venv/bin/python -I -B -c 'from tg_triage import model_prices as m
d=m.validate(m.FILE.read_bytes())
print(d["checked"], {k: len(v) if v else None for k,v in d["sources"].items()})'
~~~

Trong **AI & Provider → Giá model**, đối chiếu giờ kiểm tra, bấm kiểm tra và xem kết quả mới. Mở **Thêm model** rồi hủy để kiểm tra đường nhập tay. Kiểm tra **Chi phí** vẫn tính theo giá cũ trước khi Chủ chấp thuận thay đổi. Không lưu giá thử vào hệ thống thật. Nếu không thấy kết quả, kiểm tra `journalctl -u tg-model-prices.service`, quyền đọc file và sự hiện diện của drop-in. Một nguồn lỗi vẫn dùng được nguồn còn lại.

**Quay lui.** Để dừng riêng việc lấy giá, chạy `systemctl disable --now tg-model-prices.timer tg-model-prices.path` rồi `systemctl stop tg-model-prices.service`. Nhập tay, lịch sử và gói tháng vẫn hoạt động. Để gỡ hẳn, khôi phục ba unit từ bản sao hoặc chỉ gỡ ba file trên nếu cài lần đầu, chạy `systemctl daemon-reload` và trả trạng thái ban đầu. Giữ drop-in `quota.conf` nếu quota đang dùng. Nếu cần lùi mã, khôi phục đồng bộ wheel và bộ mã GĐ2, GĐ3, rồi khởi động lại các dịch vụ trước đó đã chạy. Giữ CSDL Listener và `/var/lib/tg-triage-secretd/jobs.sqlite3` cùng WAL. Bản cũ bỏ qua cột mới và bảng `price_audit`, chỉ hiện giá có sẵn. Khi trở lại bản mới, các quyết định đã lưu vẫn còn.

## Dự án chính trong Listener Admin

**Cài đặt.** Triển khai cùng một bản đã duyệt cho bot, Admin, secretd và GĐ2, kể cả tệp tĩnh của Admin. Cài unit `systemd/tg-triage.service` từ bản đó rồi `systemctl daemon-reload`. Giữ các drop-in đang dùng. Bot cần `RuntimeDirectory=tg-triage-main` với mode `0711`. systemd tạo thư mục khi bot chạy. Socket `/run/tg-triage-main/control.sock` chỉ nhận lệnh từ đúng UID, GID và cgroup của secretd. Hai phía kiểm tra tiến trình qua pidfd. Giữ `ProtectSystem=strict` và giới hạn của secretd với thư mục dữ liệu Telegram. Không cấp quyền ghi /etc cho bot. Không tạo tệp cấu hình rỗng.

**Kiểm tra trước và sau triển khai.**

1. Ghi lại trạng thái các unit, kiểm tra không có thao tác thay key hoặc thay dự án đang chạy. Sao lưu bằng quy trình triển khai bên dưới. Xác nhận cả bốn tiến trình dùng chung tệp cấu hình, thư mục secrets và giá trị nền `GH_REPO`. Chạy `sudo /opt/agentfleet/listener/.venv/bin/tg-triage check-config --env-file /etc/agentfleet/tg-triage.env` với mã đang kiểm tra. Dùng đúng đường dẫn của stage nếu kiểm tra trước cài đặt.
2. Sau khi cài mã và unit, khởi động lại `tg-triage-secretd.service`, `tg-triage.service`, `tg-triage-admin.service` và `tg-gd2-worker.service` nếu GĐ2 đang dùng. Kiểm tra PID, số lần tự khởi động, journal, socket của bot và **Dự án → Chi tiết**. Nếu chưa có lựa chọn lưu, nhóm vẫn theo TOML và phạm vi đã xác nhận trong sổ dự án, kho theo biến môi trường.
3. **Kiểm tra** chỉ gửi GET. Đối chiếu ID, tên và trạng thái riêng tư. Xác nhận lại quyền của token và các quyền độc lập theo tên kho của GĐ2 khi chuyển chủ. Không tạo issue thử. Sau một lần lưu được Chủ cho phép, kiểm tra Lịch sử và `sudo stat -c '%U:%G %a %n' /etc/tg-triage/secrets/main-project.json`. Kết quả phải là `root:tglistener 640`. Admin đọc lại mỗi yêu cầu và so phiên bản với bot. GĐ2 kiểm tra trước lượt quét và trước khi ghi, tạm dừng khi đang thử cấu hình hoặc kho công khai.

**Tệp và khôi phục.** Chỉ secretd ghi `/etc/tg-triage/secrets/main-project.json` (hoặc thư mục secrets đã cấu hình). Tệp lưu nhóm, tên nhóm, mốc thời gian nhận tin mới, quyền quyết định, tên và ID kho, tên ban đầu dùng để tra cứu ticket, phiên bản, người và giờ thay đổi cùng lựa chọn trước. Không có token hay nội dung tin. Bản sao riêng ở `.prev/main-project.json`. Nhật ký phục hồi ở `/var/lib/tg-triage-secretd/main-project-recovery.json`, đi kèm cơ sở dữ liệu công việc và audit hiện có. Không chép nội dung này vào Git. Khi mất điện, để secretd đối chiếu bản ghi audit với công việc dang dở trước khi cho phép lần ghi kế tiếp. Bản chưa ghi nhận được khôi phục. Bản đã ghi nhận được kích hoạt lại. Nếu không xác nhận được, kiểm tra `secretd --list-recovery` và journal trước khi xử lý thủ công.

**Quay lại.** Ưu tiên **Quay về lựa chọn trước** trong Admin. Nếu phải gỡ hẳn lựa chọn hoặc lùi về release chưa hỗ trợ nó, làm trong cửa sổ bảo trì sau khi đảm bảo không có việc dở dang. Dừng các unit đang dùng và ngăn thao tác Admin mới. Kiểm tra lại nhóm, Ops và quyền quyết định trong TOML, phạm vi wildcard đã chốt và ID GitHub thực của tên trong `GH_REPO`. Nếu tên cũ đổi chủ hoặc không còn đúng ID, giữ bot dừng. Không khởi động bản cũ với một tên kho chưa xác minh.

~~~sh
# Chạy với quyền root, sau khi đã kiểm tra các điều kiện trên.
backup=$(mktemp -d /root/tg-main-backup.XXXXXXXX)
mv /etc/tg-triage/secrets/main-project.json "$backup/main-project.json"
/opt/agentfleet/listener/.venv/bin/tg-triage check-config --env-file /etc/agentfleet/tg-triage.env
~~~

Gỡ tệp đang dùng khôi phục nguồn cấu hình ban đầu. Giữ nguyên TOML, env, cơ sở dữ liệu, audit và sổ dự án. Khi cần phục hồi, cài lại đúng bản đã kiểm tra bằng `install -o root -g tglistener -m 0640 "$backup/main-project.json" /etc/tg-triage/secrets/main-project.json` rồi kiểm tra cấu hình. Chỉ khởi động lại các unit vốn đang sử dụng khi cấu hình và quyền truy cập đã đúng. Kiểm tra lại danh sách nhóm và kho trong Admin.

## Listener key cut-over (giai đoạn 1)

Owner thực hiện trên gw-01 theo thứ tự này. Release mới không dùng lại giá trị
key từ env hay đường dẫn cũ trong TOML.

1. Cài release mới vào stage, chưa restart unit. Cài cấu hình tmpfiles mới để
   tạo thư mục secrets và audit với đúng quyền.
2. Dùng **code trong stage mới** chạy `sudo tg-triage secrets migrate`, kiểm kế hoạch,
   rồi chạy `sudo tg-triage secrets migrate --apply` với đúng config. Mặc định
   lệnh đọc `/etc/agentfleet/tg-triage.env`, có thể chỉ định `--env-file PATH`.
3. Chạy `check-config --env-file /etc/agentfleet/tg-triage.env` bằng code trong
   stage có quyền đọc file env. Lệnh lấy `GH_REPO` và `TG_TRIAGE_MODE` từ file
   khi thiếu trong môi trường shell. Không tiếp tục khi thiếu key bắt buộc
   hay kiểm tra lỗi. Cảnh báo về khai báo cũ là dự kiến khi giữ đường rollback.
4. Sau đó mới chạy `agentfleet_deploy.py` theo hướng dẫn triển khai. Giữ nguyên
   `EnvironmentFile=` để unit tiếp tục nhận hai biến cấu hình không bí mật.
5. Giữ lại dòng env và file key cũ để code cũ vẫn chạy nếu deploy rollback.
   Sau ít nhất 7 ngày release mới chạy ổn, Owner dọn theo danh sách `migrate`
   đã in. Mốc 7 ngày chỉ áp dụng cho nguồn key, không áp dụng cho audit cũ.
   Không xóa `GH_REPO`, `TG_TRIAGE_MODE` hoặc các file trong secrets dir mới.

## Listener key cut-over (giai đoạn 2)

Chỉ Owner/controller thực hiện trên gw-01 sau review độc lập và phiếu GO. Không mở
quyền ghi Web khi mới cài unit hoặc khi chưa xác nhận kết nối từ Admin thật.

1. Lưu bản `bafedbf` cùng unit/drop-in, config và env file đang dùng. Chuẩn bị
   stage GĐ2 từ reviewed commit. Chạy test offline và `check-config --env-file
   /etc/agentfleet/tg-triage.env` với interpreter của stage. Đối chiếu các override
   `GH_REPO`, `TG_TRIAGE_MODE`, config path, secrets dir và audit dir giữa unit
   Listener và helper. Không lấy cấu hình theo môi trường shell sudo. Cây venv,
   mã, TOML và env file phải do root quản lý, không cho UID Listener ghi.
2. Owner cấp danh tính hệ thống trên gw-01 trước lần cài GĐ2 đầu tiên. Driver
   dừng trước khi chạy test hoặc chạm unit nếu thiếu danh tính và không tự tạo
   tài khoản. Rollback thủ công đến backup có helper GĐ2 cũng kiểm tra danh
   tính trước khi dừng unit. Backup GĐ1 không yêu cầu các danh tính mới.

   ~~~sh
   getent group tg-triage-admin-ipc >/dev/null || sudo groupadd --system tg-triage-admin-ipc
   getent group tg-triage-probe >/dev/null || sudo groupadd --system tg-triage-probe
   id -u tg-triage-probe >/dev/null 2>&1 || sudo useradd --system --gid tg-triage-probe --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin tg-triage-probe
   ~~~

   Không thêm `tglistener` hay `tg-triage-probe` làm thành viên group IPC trong
   NSS. Probe con nhận đối số nghiệp vụ qua stdin từ helper root, chạy không
   group phụ, không tự đọc `listener.toml` hay file key. Giữ quyền TOML
   `0640 root:tglistener`, không mở quyền đọc cho probe.

   Trước khi cài unit hoặc drop-in, phối hợp cùng inode `<secrets.dir>/.lock`.
   Nếu bận, đợi rotation kết thúc. Kiểm tra không có job dở hoặc latch phục
   hồi, cài tmpfiles và unit bot/helper rồi daemon-reload. Chưa bật helper khi
   wheel còn là GĐ1. Giữ thư mục state SQLite/session ở `0700 tglistener`. Với
   đường dẫn tùy chỉnh, khai báo mount ghi hẹp tương ứng cho helper, không mở
   cả `/etc` hoặc `/var/lib`.
3. Chạy **driver deploy GĐ2** cho Listener theo lệnh dưới. Driver tự lấy lock
   không chặn, kiểm ledger, ghi nhận Admin/helper đang `active` rồi dừng chúng
   trước khi đổi venv. Khóa được giữ qua rollback tự động. Sau khi trả khóa,
   driver chỉ bật lại các Web unit đã active và tương thích với wheel hiện
   hành, theo thứ tự helper rồi Admin. Nếu chỉ bật Admin, driver không cho
   dependency `Wants` tự kéo helper lên. Riêng lần chuyển audit hoặc nâng lại
   từ wheel dùng audit cũ, driver giữ hai Web unit dừng theo mục cut-over audit
   bên dưới. Không dừng trước các Web unit cần
   driver khôi phục và không bọc driver trong một flock thứ hai. Với driver
   GĐ1 không có guard thì controller phải giữ lock suốt lệnh và không để
   Admin/helper hoạt động. Nếu Listener đang halt/inactive, driver GĐ2 cài
   và xác minh bytes nhưng **không start** bot và đánh dấu `health_skipped`.
   Không coi trường hợp đó là bot khỏe. Không ký GO dựa trên riêng kết quả cài.

   ~~~sh
   /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service listener --stage <LISTENER_STAGE>
   ~~~

4. Trong lần bật GĐ2 đầu tiên, Owner start helper sau khi driver xác nhận wheel
   GĐ2. Đợi unit `Type=notify` active và xác nhận socket
   `/run/tg-triage-secretd/secretd.sock` là `0660 root:tg-triage-admin-ipc`
   trong dir `0750`. State ledger nằm ở `/var/lib/tg-triage-secretd` mode
   `0700`. Cài unit Admin GĐ2, daemon-reload và chạy
   `systemctl restart tg-triage-admin.service` để áp dụng primary GID mới.
   Xác nhận từ phiên Admin thật rằng login, DB/WAL read-only,
   history, trạng thái PID và các đường fallback hoạt động. Từ Linux xác nhận
   primary GID của Admin và bot khác nhau, helper pin peer bằng
   `SO_PEERPIDFD`/cgroup v2, tiến trình cùng UID bên ngoài Admin không vào được.
   Kiểm egress hiện có của Admin, probe chỉ chạy dưới user probe và journal mới
   đọc được. Không dùng credential thật để cố ý làm lỗi test.
5. Xác nhận ops group đã cấu hình và không phải group nguồn. Outbox
   `/var/lib/tg-triage-secret-notices` chỉ đọc với bot. Không hạ quyền của audit
   hay xóa receipt DB. Theo dõi audit, bot và helper sau cut-over. Nếu
   `write_not_ready` do job chưa đối soát, driver báo các ID đang bị chặn.
   Owner có thể liệt kê ID kèm thời điểm UTC, tên key và kết quả, kể cả khi
   helper đang dừng. Sau khi kiểm trạng thái key và bot trên server, khắc
   phục xong mới chạy lệnh ACK tương ứng.

   ~~~sh
   sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secretd --list-recovery
   sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secrets status
   sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secretd --ack-recovery <job-id>
   ~~~

   ACK không thay key hay khởi động bot. ACK lặp với ID đã xác nhận trả về
   `already acknowledged`. Nếu không dò được vị trí audit cũ, ACK ghi một
   dòng `recovery_required` vào log hiện hành trước khi bỏ chặn. Với audit
   là file thường `root` sở hữu nhưng sai mode, ACK giữ bản cũ trong thư mục
   `.audit-recovery-*` mode `0700` cùng thư mục log và tạo log mới mode `0600`.
   Nếu không thể ghi audit an toàn, ACK vẫn giữ chặn. Không sửa ledger bằng
   SQLite để bỏ qua bước xác nhận.

**Lùi về `bafedbf`.** Sau khi đã chuyển audit, xem mục rollback có chủ đích bên
dưới nếu backup còn trỏ về log cũ. Đợi job chốt rồi dùng driver GĐ2 với
`--rollback <LISTENER_BACKUP>`, không dừng Admin/helper hoặc giữ lock thủ công
trước lệnh. Driver dừng cả hai dưới khóa. Với wheel GĐ1 đã phục hồi, driver
chỉ bật lại Admin đã active trước lệnh, ở chế độ chỉ đọc. Lệnh start Admin
không kéo helper qua `Wants`. Điều này cũng áp dụng khi deploy tự trả wheel cũ
do health thất bại. Phục hồi unit/drop-in GĐ1, disable helper và daemon-reload
trước lần khởi động kế tiếp. Giữ bot đang halt/inactive ở trạng thái dừng.
Không `migrate` lần nữa, không đưa key về env, không reset `.prev`, manifest, audit,
ledger, outbox, receipt hay DB live. Không dùng `--restore-db` cho rollback
code thông thường. Bot GĐ1 chưa consume outbox, bản GĐ2 sau đó có thể tiếp tục
giao tin còn hạn mà không lặp ca đã reserve.

### Chuyển audit Listener sang `/var/lib`

Helper không nới kiểm tra ancestor để chấp nhận `/var/log` mode `0775` của
Ubuntu. Default mới là `/var/lib/tg-triage-audit/secrets-audit.log`
(`0600 root:root`). Giữ `/var/log/tg-triage/secrets-audit.log` nguyên trạng
để root đối soát. Wheel mới không ghi vào log cũ và không tự nhập. Chỉ lệnh
Linux root `migrate-audit` được đọc nguồn qua descriptor đã ghim, không theo
symlink, kiểm file thường do root sở hữu. Writer và helper chỉ stat metadata
không theo symlink, kể cả trong maintenance. Không dùng symlink nối hai log.

1. Dừng các CLI ghi secrets bản cũ, kể cả lệnh còn chờ nhập key. Đặt
   `SRC=/srv/agentfleet-split` là checkout đã review và `LISTENER_STAGE` là
   stage tương ứng. Cài tmpfiles và unit bot/helper. Chưa start helper và
   chưa thay unit Admin.

   ~~~sh
   sudo install -m 0644 "$SRC/systemd/agentfleet-tmpfiles.conf" /etc/tmpfiles.d/agentfleet.conf
   sudo systemd-tmpfiles --create /etc/tmpfiles.d/agentfleet.conf
   sudo install -m 0644 "$SRC/systemd/tg-triage.service" /etc/systemd/system/tg-triage.service
   sudo install -m 0644 "$SRC/systemd/tg-triage-secretd.service" /etc/systemd/system/tg-triage-secretd.service
   sudo systemctl daemon-reload
   ~~~

2. Chạy driver. Preflight không cần file hay thư mục audit mới. Lần chuyển
   sang `/var/lib` và lần nâng lại từ wheel cũ, driver dừng Web rồi chỉ bật
   lại bot nếu trước đó bot chạy. Helper và Admin vẫn dừng. `deployment.json`
   ghi `web_start_deferred`. Bot không ghi audit.

   ~~~sh
   sudo /opt/agentfleet/listener/.venv/bin/python "$SRC/deploy/agentfleet_deploy.py" --service listener --stage "$LISTENER_STAGE"
   ~~~

3. Owner nhập audit từ wheel đã xác minh, khi không có writer cũ, Admin hay
   helper ghi. Trước khi nhập, xác nhận không có rule logrotate nào phủ
   `/var/log/tg-triage`, kể cả glob như `/var/log/*/*.log`. Nếu máy dùng
   `/etc/logrotate.conf`, kiểm cả các include bằng chế độ chỉ đọc này. Sửa rule
   xung đột trước khi tiếp tục. CLI cũng tự kiểm cấu hình này ở chế độ debug.

   ~~~sh
   sudo /usr/sbin/logrotate --debug --state /dev/null /etc/logrotate.conf
   ~~~

   Thiếu nguồn hoặc không đọc được là lỗi, không khởi tạo ngầm.
   Chỉ cài mới thực sự không có log cũ mới thêm `--no-legacy`. Cờ này từ chối
   nếu legacy tồn tại. Override đúng giá trị mặc định cũ trong TOML được hiểu
   là default mới, không cần sửa file này cho cut-over.

   ~~~sh
   sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secrets migrate-audit --config /etc/tg-triage/listener.toml
   ~~~

   Lệnh giữ `<secrets.dir>/.lock`, dọn file tạm `.audit-copy-*` cũ, giữ nguyên
   byte và `event_id`, fsync file tạm `O_EXCL` rồi công bố đích bằng link
   không ghi đè. Sau fsync thư mục, nó ghi fingerprint `[dev, ino, size,
   mtime_ns]` và SHA-256 của phần legacy đã nhập vào `.audit-var-lib` (root
   `0600`). Nếu chết sau link nhưng trước marker, chạy lại cùng lệnh. Nó giữ
   nguyên inode đích nếu byte trùng nguồn, dọn link tạm và mới ghi marker.
   Nếu đích lệch, hoặc đích không rỗng khi dùng `--no-legacy` trước cut-over,
   dừng và đối soát, không ghi đè. Marker rỗng từ Vòng E chưa xác nhận được
   lịch sử. Không xóa marker, đích, cursor, outbox hay receipt để ép nhập lại.

4. Khi command trả `secrets: audit ready` và đã có GO, bật helper trước. Kiểm
   tra unit active và audit không bị chặn trước khi cài unit Admin mới rồi
   restart Admin. Nếu bước nhập lỗi, giữ Web dừng cho tới khi xử lý xong.

   ~~~sh
   sudo systemctl start tg-triage-secretd.service
   sudo systemctl is-active tg-triage-secretd.service
   sudo install -m 0644 "$SRC/systemd/tg-triage-admin.service" /etc/systemd/system/tg-triage-admin.service
   sudo systemctl daemon-reload
   sudo systemctl restart tg-triage-admin.service
   ~~~

**Rollback đổi audit có chủ đích.** Bình thường driver từ chối đổi log đang
dùng. Owner có thể chỉ định backup đã xác minh cùng `--allow-audit-path-change`
cho rollback Listener thủ công, không dùng cờ với deploy hay auto-rollback.
Không dừng riêng Admin/helper trước rollback. Chạy driver để nó chốt writer
lock, dừng unit và restore backup. Driver in `WARNING` khi áp dụng cờ và ghi
`allow_audit_path_change` cùng `audit_path_changed` vào `rollback.json`. Nó
không chép, xóa hoặc trộn hai log hay sửa marker. Khi helper dự kiến bật lại,
driver kiểm `ReadWritePaths` thật từ systemd và quyền ancestor. Nếu bản đích
không có helper, mount không phủ audit dir hoặc audit path không an toàn,
driver restore code nhưng giữ helper dừng, ghi `helper_restart_deferred` và
không cho `Wants` của Admin kéo helper lên. Trên gw-01, helper `6fdca7e` không
chấp nhận ancestor `/var/log`, kể cả khi mount ghi đúng. Không bật helper thủ
công trong trường hợp này. `bafedbf` không có helper. Nếu backup chưa pin
đường dẫn mới thì CLI bản cũ ghi lại vào `/var/log/tg-triage/secrets-audit.log`.

~~~sh
sudo /opt/agentfleet/listener/.venv/bin/python "$SRC/deploy/agentfleet_deploy.py" \
  --service listener --stage "$LISTENER_STAGE" --rollback "$LISTENER_BACKUP" --allow-audit-path-change
sudo systemctl show tg-triage-secretd.service --property=ActiveState
sudo cat "$LISTENER_BACKUP/rollback.json"
~~~

**Khi báo `audit_legacy_unsafe`.** Đây là lỗi an toàn/quyền truy cập, không
phải có thêm dòng. Kiểm các component và metadata trước khi đối soát:

~~~sh
sudo namei -l /var/log/tg-triage/secrets-audit.log
sudo stat -c '%F %U:%G %a %n' /var/log /var/log/tg-triage /var/log/tg-triage/secrets-audit.log
~~~

Khôi phục đúng directory root-owned không cho group/other ghi và log thường
`0600 root:root`. Xử lý symlink hoặc lỗi truy cập ngoài dự kiến trước khi thử
lại. Không nới kiểm tra ancestor hoặc sửa quyền cả `/var/log` để lách lỗi.

**Đối soát sau rollback.** Sau khi driver cài lại wheel mới, chạy lại lệnh ở
bước 3. `audit_legacy_changed` chặn cả CLI, ACK và Web nếu metadata legacy đã
đổi. `audit_legacy_reappeared` chặn nếu file đã retire xuất hiện lại. Không có
auto-merge. Giữ Web và mọi writer dừng. Owner giữ khóa
`<secrets.dir>/.lock` khi đọc và khi chép, ghi bản sao riêng trước khi thao tác.
Đối chiếu `legacy_sha256` trong marker với SHA-256 của đúng `N` byte đầu log
cũ, với `N` là `legacy[2]` (0 nếu cài mới). Nếu prefix khớp, chỉ lấy phần sau
byte `N`. Nếu marker có `retired: true` và file xuất hiện lại ngắn hơn `N`
hoặc prefix không khớp, đặt `n=0` để đối soát **toàn bộ file mới**. Nếu chưa
retire mà prefix bị sửa hoặc bị cắt, dừng và đối soát riêng. Không chép dòng
chưa hoàn chỉnh trong cả hai trường hợp.

Trong shell root, dùng đúng đường dẫn của cài đặt. Ví dụ cho default:

~~~sh
umask 077
legacy=/var/log/tg-triage/secrets-audit.log
active=/var/lib/tg-triage-audit/secrets-audit.log
marker=/etc/tg-triage/secrets/.audit-var-lib
exec 9<>/etc/tg-triage/secrets/.lock
flock -n 9 || exit 1
n=$(/opt/agentfleet/listener/.venv/bin/python -c 'import json,sys; f=json.load(open(sys.argv[1]))["legacy"]; print(0 if f is None else f[2])' "$marker")
/opt/agentfleet/listener/.venv/bin/python -c 'import json,sys; m=json.load(open(sys.argv[1])); print("retired:", m.get("retired", False), "legacy_sha256:", m["legacy_sha256"])' "$marker"
wc -c < "$legacy"
head -c "$n" -- "$legacy" | sha256sum
~~~

Đối chiếu kích thước và digest trước khi chạy tiếp. Chỉ với lịch sử mới sau
retire như trên, chạy `n=0`. Vẫn trong cùng shell đang giữ khóa:

~~~sh
review=$(mktemp -d /var/backups/agentfleet/audit-review.XXXXXXXX)
cp -p -- "$active" "$review/active.before"
tail -c "+$((n + 1))" -- "$legacy" > "$review/legacy.suffix"
~~~

Xem file riêng tư và duyệt các dòng cần chép. Chỉ khi đã duyệt và toàn bộ
phần cần chép **chưa nằm ở cuối log đang dùng**, Owner mới chạy
`cat -- "$review/legacy.suffix" >> "$active"` trong shell đang giữ khóa.
Ghi lại đường dẫn `$review`, không thay bản `active.before` sau khi nối.
Nếu đã có đuôi giống hệt (ví dụ chết sau append), không append lại. Nhả khóa
`flock -u 9` và đóng fd `exec 9>&-`, vẫn không cho writer khác chạy. Sau đó:

~~~sh
sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secrets migrate-audit \
  --config /etc/tg-triage/listener.toml --confirm-reconciled
~~~

Cờ xác nhận kiểm đúng phần dữ liệu đã chép ở cuối log đang dùng, gồm cả ranh
giới dòng, và từ chối các dòng đã có trước đó. Với dòng có `event_id` hợp lệ,
so ID. Với dòng GĐ1 không có ID hợp lệ, so đúng từng byte của cả dòng.
Nó không thêm dòng vào audit. Với file xuất hiện lại, xác nhận
thành công bỏ trạng thái `retired` và lưu fingerprint, kích thước, SHA-256
của file hiện tại. Retire lại bằng bản lưu mới trước khi tiếp tục bước 4.
Giữ nguyên `event_id`, cursor, outbox và receipt để không gửi trùng.

**Khôi phục nếu nối trùng.** Lỗi `reviewed rows already present earlier in the active audit`
không đổi marker hay log. Giữ Web và mọi writer dừng. Chỉ cắt đuôi nếu có đúng
backup `active.before` từ **trước lần nối đầu tiên** và đã xác minh mọi byte
sau offset đó chỉ thuộc các lần nối cần hoàn tác. Nếu thiếu backup hoặc có thể
đã phát sinh dòng audit khác, dừng để đối soát riêng, không đoán offset.
Trong shell root, thay `DUNG_THU_MUC_DA_LUU` bằng thư mục review ban đầu:

~~~sh
active=/var/lib/tg-triage-audit/secrets-audit.log
review=/var/backups/agentfleet/DUNG_THU_MUC_DA_LUU
backup="$review/active.before"
lock=/etc/tg-triage/secrets/.lock
test -f "$lock" && test ! -L "$lock" || exit 1
exec 9<>"$lock" || exit 1
flock -n 9 || exit 1
test -f "$backup" && test ! -L "$backup" || exit 1
test -f "$active" && test ! -L "$active" || exit 1
before=$(stat -c %s -- "$backup") || exit 1
current=$(stat -c %s -- "$active") || exit 1
test "$current" -gt "$before" || exit 1
cmp -s -n "$before" -- "$backup" "$active" || exit 1
metadata=$(stat -c '%d:%i:%u:%g:%a' -- "$active") || exit 1
truncate -c -s "$before" -- "$active" || exit 1
test "$(stat -c '%d:%i:%u:%g:%a' -- "$active")" = "$metadata" || exit 1
test "$(stat -c %s -- "$active")" = "$before" || exit 1
flock -u 9
exec 9>&-
~~~

`truncate` giữ inode, owner và mode của log đang dùng. Giữ nguyên backup và
đối soát lại theo quy trình trên. Chỉ nối **một lần** đúng phần chưa có, rồi nhả
khóa trước khi chạy lại `--confirm-reconciled`. Nếu prefix legacy vẫn khớp
marker retired, phần cần nối chỉ là suffix, không phải toàn bộ file legacy.

**Giới hạn đã biết.**

- File legacy xuất hiện lại từ một backup cũ (chỉ có một phần lịch sử đã retire,
  rồi bản cũ ghi thêm). Nếu đã đặt `n=0`, nối **một lần** toàn bộ file, mà vẫn
  bị lỗi `reviewed rows already present earlier in the active audit`, thì các
  dòng đó trùng thật. Đừng cắt hay nối thêm theo đoán. Giữ nguyên log và marker,
  giữ Web cùng mọi writer dừng, rồi dừng để đối soát riêng, giống trường hợp
  prefix bị sửa ở trên.
- Lệnh xác nhận chỉ phát hiện nối trùng khi phần trùng là toàn bộ phần đã đối
  soát trước đó, hoặc khi các dòng đó có trong log trước khối vừa nối. Nếu dùng
  `n` cũ (lấy lại từ review dir cũ hoặc nhớ nhầm) thay vì đọc lại từ marker,
  một phần lịch sử đã đối soát có thể bị nối lại mà không bị bắt. Vì vậy **luôn
  tính `n` từ marker hiện tại** trong cùng shell đang giữ khóa, đúng như lệnh ở
  trên.

**Ngừng dùng log legacy (`--retire-legacy`).** Không tự xóa, di chuyển,
rotate hay truncate log cũ. Chỉ thay đổi đường dẫn cũ qua quy trình retire
này. Giữ các writer cũ dừng và kiểm lại logrotate ở bước 3. Chuẩn bị một bản
sao riêng `0600 root:root`, không symlink, trong thư mục bảo vệ như
`/var/backups/agentfleet`. Ví dụ nếu log cũ còn nguyên, Owner chọn đích mới
chưa tồn tại rồi tạo bản sao:

~~~sh
AUDIT_ARCHIVE="/var/backups/agentfleet/listener-legacy-audit-$(date -u +%Y%m%dT%H%M%SZ).log"
sudo test ! -e "$AUDIT_ARCHIVE" && sudo install -m 0600 -o root -g root \
  /var/log/tg-triage/secrets-audit.log "$AUDIT_ARCHIVE"
~~~

Nếu log cũ đã mất, đã bị chuyển hoặc bị truncate, dùng bản lưu đầy đủ từ
trước sự cố, không ghi đè bản lưu bằng file đang bị cắt. Nếu bản lưu thường
đã thuộc root nhưng còn quyền group/other, đặt `sudo chmod 600 -- "$AUDIT_ARCHIVE"`
trước khi dùng. Bản lưu phải chứa
đúng mọi byte đã xác nhận theo marker, kể cả suffix đã đối soát sau rollback.
Chạy:

~~~sh
sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secrets migrate-audit \
  --config /etc/tg-triage/listener.toml --retire-legacy --archive "$AUDIT_ARCHIVE"
~~~

Lệnh giữ writer lock, kiểm SHA-256 và kích thước chính xác rồi fsync bản lưu.
Nếu log cũ còn tồn tại, lệnh chỉ gỡ tên file khi chứng minh toàn bộ byte còn
lại đã có trong bản lưu. Lệnh không bỏ qua suffix chưa xác nhận và không sửa
log mới. Nếu chết sau khi gỡ tên cũ nhưng trước khi ghi marker, chạy lại với
cùng bản lưu. Sau retire, vắng log cũ là hợp lệ. Nếu log cũ xuất hiện lại,
`audit_legacy_reappeared` chặn ghi. Giữ nguyên file để xác minh. Nếu chỉ là
bản sao đã xác nhận, có thể retire lại với archive khớp. Nếu rollback đã tạo
lịch sử mới, làm đúng thứ tự sau:

1. Giữ Web và các writer dừng. Theo mục **Đối soát sau rollback**, giữ `.lock`
   và kiểm prefix. Chỉ nối suffix nếu prefix khớp. Nếu file là lịch sử mới
   không khớp prefix của marker retired, nối cả file từ byte 0. Duyệt các
   dòng hoàn chỉnh và không nối lặp nếu đã có đúng dữ liệu ở cuối log.
2. Nhả `.lock` và chạy `migrate-audit --confirm-reconciled` như trên. Nếu
   phần cần chép chưa khớp, marker và audit đang dùng không bị sửa.
3. Sau khi xác nhận thành công, tạo archive `0600 root:root` mới từ **toàn
   bộ file legacy hiện tại** theo lệnh `install` ở trên. Giữ bản lưu cũ. Chạy
   lại `migrate-audit --retire-legacy --archive "$AUDIT_ARCHIVE"` với bản lưu
   mới rồi mới mở lại ghi.

## 1. Pause legacy NailHub and record the browser version

The Owner sends /nailhub pause, then /nailhub status until paused=True and running=False.
Do not resume until the final listener deployment. Before moving any config, drop-in,
venv, profile or credentials, record the EXACT Playwright version from the legacy venv
and the matching cached Chromium executable/revision. This reads local metadata only:

~~~sh
PLAYWRIGHT_VERSION=$(/opt/agentfleet/listener/.venv/bin/python -c 'from importlib.metadata import version; print(version("playwright"))')
LEGACY_CHROMIUM=$(PLAYWRIGHT_BROWSERS_PATH=/var/lib/agentfleet/nailhub/browsers /opt/agentfleet/listener/.venv/bin/python - <<'PY'
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    print(p.chromium.executable_path)
PY
)
test -n "$PLAYWRIGHT_VERSION"
test -x "$LEGACY_CHROMIUM"
export PLAYWRIGHT_VERSION LEGACY_CHROMIUM
~~~

The executable must resolve under /var/lib/agentfleet/nailhub/browsers and its chromium
revision directory must already exist. Do not install a newer Playwright against an
older browser cache. Keep these recorded values with the private cutover backup.
Rollback step 1: no files moved yet; the Owner may resume the existing paused worker.

## 2. Remove the legacy NAILHUB_CONFIG drop-in, then restart triage

Do this BEFORE touching NailHub state ownership. The reviewed checkout below is at
/srv/agentfleet-split. Choose one private cutover directory:

~~~sh
umask 077
CUTOVER=/var/backups/agentfleet/cutover-<UTC_STAMP>
mkdir -m 0700 "$CUTOVER"
export CUTOVER
printf '%s\n' "$PLAYWRIGHT_VERSION" > "$CUTOVER/playwright-version.txt"
printf '%s\n' "$LEGACY_CHROMIUM" > "$CUTOVER/chromium-executable.txt"
python3 - <<'PY'
import json, os, shutil, subprocess
from pathlib import Path
backup=Path(os.environ['CUTOVER'])
paths=subprocess.check_output(['systemctl','show','tg-triage.service','-p','DropInPaths','--value'],text=True).split()
selected=[Path(p) for p in paths if 'NAILHUB_CONFIG' in Path(p).read_text()]
assert len(selected)==1, 'Locate the one dedicated NailHub drop-in before proceeding'
source=selected[0].resolve()
assert source.is_relative_to(Path('/etc/systemd/system/tg-triage.service.d')), 'Unexpected drop-in location'
info=source.stat()
(backup/'drop-in-origin.json').write_text(json.dumps({'path':str(source),'uid':info.st_uid,'gid':info.st_gid,'mode':info.st_mode & 0o777}))
shutil.move(source,backup/'nailhub-drop-in.conf')
PY
CUTOVER_SINCE=$(date -u '+%Y-%m-%d %H:%M:%S UTC')
systemctl daemon-reload
systemctl restart tg-triage.service
~~~

If the drop-in also contains unrelated settings, preserve those in a separate listener
configuration before removal and record the change. Do not remove arbitrary other drop-ins.
Rollback step 2: restore nailhub-drop-in.conf to the path/ownership/mode in
 drop-in-origin.json, daemon-reload and restart ONLY tg-triage. No NailHub ownership
has changed yet; the Owner verifies the paused legacy worker before deciding to resume.

## 3. Prove the legacy worker is absent and triage is alive

~~~sh
systemctl is-active tg-triage.service
systemctl show tg-triage.service -p MainPID -p NRestarts
python3 - <<'PY'
import subprocess
from pathlib import Path
pid=int(subprocess.check_output(['systemctl','show','tg-triage.service','-p','MainPID','--value'],text=True))
assert pid>0
entries=Path('/proc/'+str(pid)+'/environ').read_bytes().split(b'\0')
assert not any(e.startswith(b'NAILHUB_CONFIG=') for e in entries), 'Legacy config still inherited'
PY
TRIAGE_PID=$(systemctl show tg-triage.service -p MainPID --value)
test "$TRIAGE_PID" -gt 0
journalctl -u tg-triage.service --since "$CUTOVER_SINCE" "_PID=$TRIAGE_PID" --no-pager --output=cat > "$CUTOVER/listener-after-restart.log"
if grep -qi NailHub "$CUTOVER/listener-after-restart.log"; then echo 'STOP: legacy NailHub still present'; exit 1; fi
~~~

The _PID filter selects the new MainPID, excluding shutdown lines from the previous
process. If MainPID changes, repeat the environment and journal checks for that PID.
Wait for a normal listener heartbeat or a processed-message log from an established
controlled test flow AFTER this restart, then capture/check the journal again. Confirm
triage is processing and no NailHub lines occur. If this cannot be established, stop the
cutover here; do not chown/move NailHub files. Check for remaining NAILHUB_CONFIG in an
EnvironmentFile or another active override without printing secrets.
Rollback step 3: restore the saved drop-in and restart tg-triage as in step 2. The
state/config/browser paths still have their original ownership.

## 4. Only now install the independent service

There is no legacy NailHub process now. Back up its config, DB via SQLite backup API,
profile and optional credential file, including original uid/gid/mode, under CUTOVER.
Use PRAGMA integrity_check on the DB copy. Example backup uses the configured paths:

~~~sh
python3 - <<'PY'
import json, os, shutil, sqlite3, tarfile, tomllib
from contextlib import closing
from pathlib import Path
backup=Path(os.environ['CUTOVER']);config=Path('/etc/tg-triage/nailhub.toml')
worker=tomllib.loads(config.read_text())['worker']
items=[config,Path(worker['db_path']),Path(worker['profile_path'])]
if worker.get('credential_file'):items.append(Path(worker['credential_file']))
(backup/'nailhub-ownership.json').write_text(json.dumps({str(p):{'uid':p.stat().st_uid,'gid':p.stat().st_gid,'mode':p.stat().st_mode & 0o777} for p in items},indent=2))
shutil.copy2(config,backup/'nailhub.toml')
with closing(sqlite3.connect(Path(worker['db_path']).as_uri()+'?mode=ro',uri=True)) as source:
    with closing(sqlite3.connect(backup/'jobs.sqlite3')) as target:
        source.backup(target)
        assert target.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
with tarfile.open(backup/'profile.tar','w') as archive:archive.add(worker['profile_path'],arcname='profile')
if worker.get('credential_file'):shutil.copy2(worker['credential_file'],backup/'credentials.json')
PY
getent group agentfleet || groupadd --system agentfleet
id tgnailhub || useradd --system --gid agentfleet --home-dir /var/lib/agentfleet/nailhub --shell /usr/sbin/nologin tgnailhub
usermod -a -G agentfleet tglistener
install -d -m 0755 /opt/agentfleet/nailhub /etc/agentfleet
install -d -m 0700 -o tgnailhub -g agentfleet /etc/nailhub /var/lib/agentfleet/nailhub
mv /etc/tg-triage/nailhub.toml /etc/nailhub/nailhub.toml
chown -R tgnailhub:agentfleet /var/lib/agentfleet/nailhub
chown tgnailhub:agentfleet /etc/nailhub/nailhub.toml
chmod 0600 /etc/nailhub/nailhub.toml
install -m 0644 /srv/agentfleet-split/systemd/agentfleet-tmpfiles.conf /etc/tmpfiles.d/agentfleet.conf
systemd-tmpfiles --create /etc/tmpfiles.d/agentfleet.conf
install -m 0644 /srv/agentfleet-split/systemd/tg-nailhub.service /etc/systemd/system/tg-nailhub.service
install -m 0644 /srv/agentfleet-split/systemd/tg-triage.service /etc/systemd/system/tg-triage.service
systemctl daemon-reload
~~~

Keep DB/profile under /var/lib/agentfleet/nailhub. Move any legacy credential outside
NailHub-owned paths to /var/lib/agentfleet/nailhub/credentials.json (after its backup),
set worker.credential_file to that path and set mode0600/tgnailhub:agentfleet. Keep
contract evidence, selectors, Owner binding and paused DB. Add the separate session:

~~~toml
[telegram]
session = "/var/lib/agentfleet/nailhub/nailhub.session"
~~~

Validate canonical resolved paths BEFORE launching anything:

~~~sh
python3 - <<'PY'
import subprocess, tomllib
from pathlib import Path
worker=tomllib.loads(Path('/etc/nailhub/nailhub.toml').read_text())['worker']
root=Path('/var/lib/agentfleet/nailhub').resolve()
profile=Path(worker['profile_path']).resolve()
assert profile.is_relative_to(root)
for flag in ('-r','-w'):subprocess.run(['runuser','-u','tgnailhub','--','test',flag,str(profile)],check=True)
if worker.get('credential_file'):
    credential=Path(worker['credential_file']).resolve();assert credential.is_relative_to(root)
    for flag in ('-r','-w'):subprocess.run(['runuser','-u','tgnailhub','--','test',flag,str(credential)],check=True)
PY
(umask 022; python3 -m venv /opt/agentfleet/nailhub/.venv)
(umask 022; /opt/agentfleet/nailhub/.venv/bin/python -m pip install --no-index --find-links /var/cache/agentfleet/wheels 'telethon>=1.45,<2' "playwright==$PLAYWRIGHT_VERSION")
~~~

Verify the new adapter resolves to the SAME already cached Chromium revision:

~~~sh
PLAYWRIGHT_BROWSERS_PATH=/var/lib/agentfleet/nailhub/browsers /opt/agentfleet/nailhub/.venv/bin/python - <<'PY'
import os
from importlib.metadata import version
from pathlib import Path
from playwright.sync_api import sync_playwright
assert version('playwright')==os.environ['PLAYWRIGHT_VERSION']
with sync_playwright() as p:
    executable=Path(p.chromium.executable_path).resolve()
root=Path('/var/lib/agentfleet/nailhub/browsers').resolve()
relative=executable.relative_to(root)
assert (root/relative.parts[0]).is_dir() and executable.is_file()
assert executable==Path(os.environ['LEGACY_CHROMIUM']).resolve()
PY
~~~

No browser download is needed; existing browsers stay at the shared configured cache.
Verify the stage and tests, then install only its wheel with readable root-created files:

~~~sh
/opt/agentfleet/nailhub/.venv/bin/python -c 'import sys; sys.path.insert(0,"/srv/agentfleet-split"); from deploy.build_wheel import verify_stage; print(verify_stage("<NAILHUB_STAGE>","nailhub"))'
(cd <NAILHUB_STAGE>/source/nailhub && PYTHONPATH=src /opt/agentfleet/nailhub/.venv/bin/python -m unittest discover -s tests -t .)
(umask 022; /opt/agentfleet/nailhub/.venv/bin/python -m pip install --no-index --no-deps <NAILHUB_STAGE>/nailhub-1.0.0-py3-none-any.whl)
~~~

Create root-owned mode0600 /etc/agentfleet/tg-nailhub.env containing only the existing
TG_API_ID/TG_API_HASH, filled by the Owner (examples: <API_ID>, <API_HASH>). The Owner
enters phone code/2FA interactively; never store a code in a file/env. Probe before enable:

~~~sh
set -a
. /etc/agentfleet/tg-nailhub.env
set +a
runuser --preserve-environment -u tgnailhub -- /opt/agentfleet/nailhub/.venv/bin/python -m nailhub login-telegram
unset TG_API_ID TG_API_HASH
runuser -u tgnailhub -- env PLAYWRIGHT_BROWSERS_PATH=/var/lib/agentfleet/nailhub/browsers /opt/agentfleet/nailhub/.venv/bin/python -m nailhub probe
NAILHUB_SINCE=$(date -u '+%Y-%m-%d %H:%M:%S UTC')
systemctl enable --now tg-nailhub.service
sleep 30
systemctl is-active tg-nailhub.service
systemctl show tg-nailhub.service -p NRestarts
journalctl -u tg-nailhub.service --since "$NAILHUB_SINCE" --no-pager --output=cat
~~~

Require NailHub ready owner_verified=1 within 60s, NRestarts=0 after this manual start,
and no formatted ERROR/Traceback lines. Inspect manual notice INFO lines too. Keep paused
until listener cutover below. The independent process owns nailhub.lock BEFORE Telegram
connect/login; legacy tg-triage.lock is irrelevant after step 2 disabled its NailHub worker.
Rollback step 4: stop/disable ONLY tg-nailhub first. Preserve current data. To restore the
legacy worker, return config/credential references and original state/profile ownership
from the private backup, restore the saved drop-in, daemon-reload and restart tg-triage.
Only the Owner may explicitly choose to restore an older DB/profile, after stopping all
NailHub writers; never discard newer live data automatically. Verify paused before resume.

## 5. Deploy the listener later, with the new script

The guard refuses both unrecorded additions and recorded files the new wheel would remove
(including tg_triage/nailhub and model_gate.py). For this one migration, preserve the legacy
listener code/venv/config, stop only tg-triage, and replace its contaminated venv with a
clean listener venv. SQLite backup MUST follow the stop. NailHub stays running and paused.

~~~sh
LISTENER_LEGACY="$CUTOVER/listener-legacy"
mkdir -m 0700 "$LISTENER_LEGACY"
systemctl stop tg-triage.service
tar --acls --xattrs -cpf "$LISTENER_LEGACY/code.tar" -C /opt/agentfleet listener
cp -p /etc/tg-triage/listener.toml "$LISTENER_LEGACY/listener.toml"
export LISTENER_LEGACY
python3 - <<'PY'
import os,sqlite3
from contextlib import closing
from pathlib import Path
with closing(sqlite3.connect('file:/var/lib/agentfleet/tg/triage.sqlite3?mode=ro',uri=True)) as source:
    with closing(sqlite3.connect(Path(os.environ['LISTENER_LEGACY'])/'triage.sqlite3')) as target:
        source.backup(target);assert target.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
PY
mv /opt/agentfleet/listener/.venv "$LISTENER_LEGACY/venv"
(umask 022; python3 -m venv /opt/agentfleet/listener/.venv)
(umask 022; /opt/agentfleet/listener/.venv/bin/python -m pip install --no-index --find-links /var/cache/agentfleet/wheels 'telethon>=1.45,<2')
/opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service listener --stage <LISTENER_STAGE>
~~~

Before this deploy, set telegram.ignored_command_prefixes=["/nailhub"] in listener.toml.
No group command from that namespace enters triage. After listener health verification,
the Owner may send /nailhub resume privately. Other-unit restart changes are printed and
stored as warnings for inspection; they do not roll back a healthy target.
Rollback step 5: stop only tg-triage and restore saved legacy code/venv/config, keeping the
NAILHUB_CONFIG drop-in REMOVED so the restored listener cannot start another NailHub.
Keep the live listener DB if start was already issued. An explicit older DB restoration
requires Owner choice and no live writer. Independent tg-nailhub stays running. A return
to the combined architecture requires step 4 rollback first, then step 2 rollback.

## Owner setup for Listener code sync

Listener deploy installs or refreshes tg-triage-code-sync.service and
tg-triage-code-sync.timer, then runs systemctl daemon-reload. It does not
enable, start or restart either unit. If the timer or service is masked,
the driver refuses the unit installation before stopping Listener.
The worker has a shared 240-second budget. Systemd allows 255 seconds to
start and 15 seconds to stop the oneshot. The deploy driver waits up to 275
seconds for an active oneshot before a compatible venv swap. The next
scheduled run uses the new venv. Do not run a manual sync during the swap.

Rollback to a build without the timer-compatible modules stops and disables
the timer, then stops the service before replacing the venv. The unit files
can remain installed. Deploy records the previous timer enablement and
activity in deployment.json and backup.json. Automatic rollback restores
those settings only if the restored build supports the timer.

1. Create the operator-owned config directory with
   `sudo install -d -o root -g startechai -m 0750 /etc/tg-triage-code-sync`.
   Install `repos.toml` there as a regular, non-symlink file owned by
   `root:startechai` with mode `0640`. Match the canonical paths in the unit
   and the Listener's code-repro configuration.

   ~~~toml
   [repos."vlink-group/vlink-nexora"]
   path = "/data/repos/vlink-nexora"
   url = "https://github.com/vlink-group/vlink-nexora.git"
   refspecs = ["+refs/heads/master:refs/remotes/origin/master"]

   [repos."vlink-group/vlink-nexora-fe"]
   path = "/data/repos/vlink-nexora-fe"
   url = "https://github.com/vlink-group/vlink-nexora-fe.git"
   refspecs = [
     "+refs/heads/master:refs/remotes/origin/master",
     "+refs/heads/app-master:refs/remotes/origin/app-master",
   ]
   ~~~

2. Provision a separate fine-grained PAT from **SotaThao** with only
   **Contents: read** on those two repos. Use the operator's secret provisioning
   channel, not argv, shell history, Git, or Listener secret rotation.
   `/etc/tg-triage-code-sync/git-credentials` must be a regular, non-symlink
   file owned by `startechai:startechai` with mode `0600`. The fetch helper calls
   Git's `credential-store --file ... get` and ignores `store` and `erase`.
   Provision one HTTPS entry per repo (placeholders only).

   ~~~text
   https://SotaThao:<URL-encoded-PAT>@github.com/vlink-group/vlink-nexora.git
   https://SotaThao:<URL-encoded-PAT>@github.com/vlink-group/vlink-nexora-fe.git
   ~~~

   The supplementary `startechai` group lets the service read the allowlist.
   Its primary group is `tglistener` for new Git data and status. The read-only
   config mount and root-owned parent prevent Git from writing credentials back.
   The service rejects these local Git config keys, case-insensitively.

   - `include.*`, `includeif.*`, `url.*`, `http.*`, `protocol.*`, and `extensions.*`
   - `core.worktree`, `core.askpass`, `fetch.bundleuri`, and `fetch.bundlecreationtoken`
   - `credential.*` except the unscoped `credential.helper`, which the fetch command resets
   - `remote.*` whose subsection name contains a colon, or whose key is `proxy`,
     `proxyauthmethod`, `vcs`, `uploadpack`, `promisor`, `partialclonefilter`, or `serveroption`

   Use operator-owned, ordinary full clones with no alternate object stores,
   linked worktrees, shallow metadata, or symbolic refs at the fetch destinations.

3. **Before granting `tglistener` group access**, audit both clones' Git configs
   from a private terminal. The command can display secret values. Do not
   capture them in logs or paste the output into evidence. Require no URL
   userinfo or embedded token in any matching key name or value: URL, push URL,
   `url.<base>.insteadOf`/`pushInsteadOf` (the token can sit in the key name
   itself), `http.*` (including proxy and extra header), remote proxy, extra
   header or credential setting. Remove any secret first, then repeat both
   checks before chown or chmod. A Git exit code of 1 with no matches is normal.
   The second check prints only the line numbers and a verdict, never values.

   ~~~sh
   for clone in /data/repos/vlink-nexora /data/repos/vlink-nexora-fe; do
     sudo -u startechai /usr/bin/git config --file "$clone/.git/config" --get-regexp '^(url\..*|http\..*|remote\..*\.(url|pushurl|proxy)|.*extraheader|credential\..*)$'
     if sudo -u startechai grep -qiE '://[^/@[:space:]]+@|ghp_|gho_|ghu_|ghs_|ghr_|github_pat_' "$clone/.git/config"; then
       echo "$clone: SECRET-LIKE VALUE at lines: $(sudo -u startechai grep -niE '://[^/@[:space:]]+@|ghp_|gho_|ghu_|ghs_|ghr_|github_pat_' "$clone/.git/config" | cut -d: -f1 | tr '\n' ' ')"
     else
       echo "$clone: clean"
     fi
   done
   ~~~

4. Prepare both `.git` trees for N5 after the audit. The clone roots must be
   canonical, owned by `startechai` and not group/world writable, and
   `tglistener` needs traverse permission on their ancestors. Only the Git
   directories get the ownership and permission changes below.

   ~~~sh
   for clone in /data/repos/vlink-nexora /data/repos/vlink-nexora-fe; do
     sudo install -d -o startechai -g tglistener -m 2750 "$clone/.git/logs"
     sudo chown -Rh startechai:tglistener "$clone/.git"
     sudo -u startechai -g tglistener /usr/bin/git -C "$clone" config --local core.sharedRepository 0640
     sudo chmod -R g+rX,g-w,o-rwx "$clone/.git"
     sudo find "$clone/.git" -type d -exec chmod g+s {} +
   done
   ~~~

   The fetch worker retains each nonempty transfer as a pack, using
   `fetch.unpackLimit=1`, so small fetches use the existing objects/pack directory.
   `UMask=0027` and `core.sharedRepository=0640` keep new data group readable
   without granting group writes. The unit permits writes to `objects`, `refs`,
   `logs`, and an existing `packed-refs` only inside `.git`. Prepare `logs`
   before starting because the root of `.git` is read-only. No maintenance,
   shallow updates, config, HEAD, index or worktree writes are permitted.
   Do not run other Git writers on these clones during sync. A run removes
   only its user-owned, ordinary stale `*.lock` files directly under
   `refs/remotes/origin/` after 240 seconds and logs `stale_ref_lock_removed`.

5. Compare `id startechai` against the unit's privilege path blocklist
   before P3 and whenever memberships or host services change. In particular
   check Docker, containerd, LXD/Incus, libvirt, rootless container endpoints,
   CUPS (`lpadmin` grants printer administration over `/run/cups/cups.sock`)
   and log access. Update and review `InaccessiblePaths` before enabling
   when a new service exposes a socket, log or data path. The AF_UNIX family
   is retained because Git/libcurl's DNS lookup can use a local NSS resolver
   socket. The sync service does not listen on a socket. systemd's IP
   filters cannot express the dynamic `github.com` hostname. Git restricts
   fetch to the two HTTPS URLs with certificate verification and no redirects
   or proxy overrides.

6. P3 checklist for the Owner, with the timer still disabled.

   - Confirm the config audit for **both** clones happened before N5 permissions
     were granted. Record the verdict, not the values.
   - Confirm the account group/blocklist comparison and the read-only Git
     paths in the installed service. Start a manual oneshot with
     `sudo systemctl start tg-triage-code-sync.service`. A permanent config
     problem exits 2. Per-repo failures appear in the status after a run
     that exits 0.
   - Verify fresh refs and blobs under `tglistener` in the Listener sandbox.
     Verify local branches, HEAD, index and worktrees are unchanged. Confirm
     `tglistener` can read `/var/lib/tg-triage-code-sync/status.json`
     (`startechai:tglistener`, `0640`, parent `0750`) but not the PAT.
   - After P3 and Owner GO, enable **only the timer** with
     `sudo systemctl enable --now tg-triage-code-sync.timer` and inspect
     `sudo systemctl list-timers tg-triage-code-sync.timer`. The timer is
     persistent and schedules every 8 hours with up to 10 minutes of jitter.

The Linux local-fetch test denies owner writes to the test clone's `.git` root
and protects HEAD, index, config and hooks with file modes. Run it as a
non-root UID to exercise those permissions. It does not emulate systemd's
mount namespace or syscall filter. Verify that boundary on gw-01 at P3.

## CodeGraph observation after code-sync

The base index service takes a manual pin manifest at
`/etc/tg-triage-codegraph/pins.json`. It can be started independently for
staging. The deploy helper leaves the optional files in
[`deploy/codegraph-sync/`](codegraph-sync/) inactive. Enable the handoff only
after Linux staging and Owner rollout approval.

1. On staging, provision a dedicated system user and primary group
   `codegraphindex` with no login, home or supplementary service groups.
   Use named ACLs for this UID. Grant read to the existing Git objects and
   read/traverse to directories inside the two `.git/objects` trees. Grant
   traverse only on the host parents needed to reach them. Apply default ACLs
   inside object-store directories so new objects and packs remain readable.
   Verify ACL masks and test again after a normal sync creates a pack.
   The mount namespace exposes just the two read-only object stores below
   `/data/repos`. Follow [Install the verified Linux bundle](#install-the-verified-linux-bundle)
   before the first test start. Provision the projection directory
   `/var/lib/tg-triage-codegraph` as `codegraphindex:tglistener` mode `2710`.
   The setgid directory gives new projection files their group. The indexer
   writes mode `0640` with its own UID and inherits `tglistener` without
   joining that group.
2. Store operator-approved anchors at `/etc/tg-triage-codegraph/anchors.json`.
   The directory and file should be `root:codegraphindex` with modes `0750`
   and `0640`. The schema is
   `{"schema":1,"targets":{"be":[],"fe_webapp":[],"fe_app":[]}}`.
   Each list accepts up to 12 approved `{path, object, kind}` objects.
   The empty lists are a schema example. Select actual anchors before using
   the projection for analysis. Repo, ref, SHA and timestamps come from
   code-sync status.
3. Copy the index service's `90-codegraph.conf` from the opt-in directory
   into its matching `.service.d/` under `/etc/systemd/system/`, then
   reload systemd. Verify the effective unit with `systemd-analyze verify`
   and start the index service manually under the staging identity to test
   status mode first. The system manager copies only
   `/var/lib/tg-triage-code-sync/status.json` into the service's read-only
   credential directory. The index process's sandbox still masks the sync
   state and config directories. The Git credential is outside this
   handoff.
4. Test both successes and failures. With two OK repos and all three refs,
   verify the three published SHAs and expiry at sync `finished_at` plus 24h.
   A missing, invalid, stale or future snapshot, failed repo or unavailable
   object must preserve the previous file bytes. Check that `codegraphindex`
   can read its status copy but gets denied on direct reads of the sync
   state/config, Git credential, mirror HEAD/config/worktrees and unrelated
   repos, audit and operations metadata. Verify a mirror write is denied,
   `tglistener` can read the projection, and `codexapp` cannot. Record projection
   group/mode, socket and io_uring denial, and `systemd-analyze security`
   output. Verify CodeGraph 1.6.7 index and anchor queries with the
   `@system-service` allowlist, explicit syscall denies and `EPERM`.
   Use fixture failures in staging.
5. After the status-mode check passes, copy the sync service's opt-in
   `90-codegraph.conf` into its matching `.service.d/` under
   `/etc/systemd/system/` and reload systemd. Verify both effective units
   again. On the next successful service completion confirm the scheduled
   `OnSuccess` start in systemd. Code-sync exit 0 can report repo failures,
   so the indexer checks each repo before building.

### Prepare trusted helper copies

Run the approved commands below as root. Set `review_manifest` to the absolute
path of the GATE 0b JSON manifest delivered outside the source checkout. Set
`review_manifest_sha256` separately from the manifest SHA-256 recorded in the
review approval. Keep the manifest and its approved digest outside the checkout
being verified. Set `checkout` to the absolute path of the Linux checkout with
LF line endings. Each helper must match its file entry in the approved manifest.
The installer needs the system Python 3.11 or later.

~~~sh
(
set -eu
PATH=/usr/bin:/bin
export PATH
helpers=/usr/local/lib/tg-triage-codegraph-helpers
: "${checkout:?Set the absolute checkout path}"
: "${review_manifest:?Set the absolute path to the approved manifest}"
: "${review_manifest_sha256:?Set the manifest SHA-256 from the approval record}"

check_root_directory() {
    if [ ! -d "$1" ] || [ -L "$1" ] || [ "$(stat -c '%u:%g' -- "$1")" != 0:0 ]; then
        printf 'Expected a real root:root directory: %s\n' "$1" >&2
        exit 1
    fi
    mode=$(stat -c '%a' -- "$1")
    if [ "$((0$mode & 022))" -ne 0 ]; then
        printf 'Directory allows group or other writes: %s\n' "$1" >&2
        exit 1
    fi
}

[ "$(id -u)" = 0 ]
for path in / /usr /usr/bin /usr/local /usr/local/lib; do
    check_root_directory "$path"
done
if [ ! -e "$helpers" ] && [ ! -L "$helpers" ]; then
    install -d -o root -g root -m 0755 -- "$helpers"
fi
check_root_directory "$helpers"

/usr/bin/python3 -I -B - "$checkout" "$review_manifest" "$review_manifest_sha256" "$helpers" <<'PY'
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

if sys.version_info < (3, 11):
    raise SystemExit("Python 3.11 or later is required")

checkout_arg, manifest_arg, manifest_sha256, helpers_arg = sys.argv[1:]
checkout, manifest, helpers = map(Path, (checkout_arg, manifest_arg, helpers_arg))
if not checkout.is_absolute() or not manifest.is_absolute():
    raise SystemExit("Use absolute checkout and manifest paths")
if manifest.resolve().is_relative_to(checkout.resolve()):
    raise SystemExit("The approved manifest must be outside the source checkout")
manifest_bytes = manifest.read_bytes()
if hashlib.sha256(manifest_bytes).hexdigest() != manifest_sha256:
    raise SystemExit("The manifest SHA-256 does not match the review approval")

entries = json.loads(manifest_bytes)["files"]
paths = ("deploy/stage_codegraph.py", "deploy/codegraph-sync/check_projection.py")
with tempfile.TemporaryDirectory(dir=helpers) as directory:
    verified_copies = []
    for relative in paths:
        digests = [entry["sha256"] for entry in entries if entry["path"] == relative]
        source = checkout / relative
        content = source.read_bytes()
        if digests != [hashlib.sha256(content).hexdigest()]:
            raise SystemExit(f"Missing, duplicate or mismatched helper entry: {relative}")
        copy = Path(directory, source.name)
        copy.write_bytes(content)
        os.chown(copy, 0, 0)
        copy.chmod(0o644)
        verified_copies.append(copy)
    for copy in verified_copies:
        copy.replace(helpers / copy.name)
PY
)
~~~

### Install the verified Linux bundle

As root after approval, use the artifact and `SHA256SUMS` from the attested
release. Set `archive` and `sums` to their absolute paths in the same shell
before running the two blocks below. Prepare an empty stage directory under a
trusted root-owned disk path such as `/var/lib`. The parent chain must be
root-owned and closed to group and other writes. The helper captures and hashes
the same bounded bytes it extracts.

~~~sh
set -eu
: "${archive:?Set the release archive path}" "${sums:?Set the release SHA256SUMS path}"
stage=$(mktemp -d /var/lib/codegraph-stage.XXXXXXXX)
/usr/bin/python3 -I -B /usr/local/lib/tg-triage-codegraph-helpers/stage_codegraph.py \
    "$archive" "$sums" --stage-root "$stage"
~~~

Verify that `/opt` and `/opt/codegraph` are real root:root directories with no
group or other write access. Create `/opt/codegraph` with mode `0755` if absent.
After stage verification exits 0, copy the staged tree to a private temporary
directory on the destination filesystem. With the version path absent (including
symlinks), rename without clobbering any existing version. Check the installed
tree against the same archive for owner, group, mode, membership and bytes
before allowing the unit to run. Keep any existing version if the path is
occupied and verify it independently.

~~~sh
set -eu
: "${stage:?Run stage verification first}"
: "${archive:?Set the release archive path}" "${sums:?Set the release SHA256SUMS path}"
[ -f "$archive" ] && [ -f "$sums" ] || exit 1
version_dir=/opt/codegraph/1.6.7
if [ -e "$version_dir" ] || [ -L "$version_dir" ]; then
    echo "Version path already exists" >&2
    exit 1
fi
transfer=$(mktemp -d /opt/codegraph/.install.XXXXXXXX)
cp -a -- "$stage/opt/codegraph/1.6.7" "$transfer/1.6.7"
mv -T --no-clobber -- "$transfer/1.6.7" "$version_dir"
rmdir -- "$transfer"
/usr/bin/python3 -I -B /usr/local/lib/tg-triage-codegraph-helpers/stage_codegraph.py \
    "$archive" "$sums" --check-installed
~~~

### Measure staging resource limits

The lock lives in the private runtime directory at mode `0700`. Snapshots,
SQLite and subprocess output live on disk in
`/var/cache/tg-triage-codegraph-work` at mode `0700`. Verify this is a disk-backed
mount with sufficient free space. A run builds one target at a time, with a
192 MiB snapshot cap and a 1 GiB per-file limit. Record aggregate disk peak
separately. The indexer removes its own per-run scratch on exit and checks at
most 32 entries in each service-owned directory for abandoned files on the
next start under the lock. Investigate `cleanup_limit` or unsafe-owner/mode
failures before retrying.

Start on staging with `MemoryHigh=3G`, `MemoryMax=4G`, `MemorySwapMax=512M`,
`Nice=10`, `CPUWeight=25`, and `IOWeight=25`. The earlier run used 2 GiB RAM and
827.1 MiB swap under a 2 GiB memory cap. This profile moves scratch to disk,
gives the working set more RAM and caps swap more tightly. On the 15 GiB host,
measure wall clock, cgroup memory and swap peaks, CPU, disk use and Listener
impact with approved anchors. Treat these numbers as staging limits until the
Owner confirms a production budget. Install the trigger only after that check.

### Detect a coalesced trigger and roll back

The oneshot and lock serialize writers. systemd captures one status copy per
invocation, and the indexer revalidates that copy and anchors before publication.
Readers still supply all current host pins. A sync completion during an active
index job can be coalesced. After the index service is idle and while the
index status-mode drop-in is installed, run the read-only check as an operator
identity that can read both files, for example the authorized root operator.
Use the verified copy from [Prepare trusted helper copies](#prepare-trusted-helper-copies).

~~~sh
/opt/agentfleet/listener/.venv/bin/python -I -B \
    /usr/local/lib/tg-triage-codegraph-helpers/check_projection.py
~~~

It compares all three pins and sync `finished_at` against projection
`issued_at`, including when commits stay the same. Exit 0 means current.
On exit 1, check the last index result and journal. If the last run finished
successfully against an older snapshot or its start was coalesced, start
`tg-triage-codegraph-index.service` once after idle, wait for it to finish,
and recheck. Exit 2 means sync input is unsuitable. Diagnose it before any
retry. Do not loop or retry a failed build automatically.
Use `systemctl show -p ActiveState -p SubState -p Job -p Result tg-triage-codegraph-index.service`
and confirm there is no active or queued index job before the one retry.

To disable or roll back, remove only the sync service's opt-in
`90-codegraph.conf`, then run `systemctl daemon-reload`. Wait until the index
unit is idle with no pending job, or stop it and confirm the cgroup drained.
Remove the index service's opt-in `90-codegraph.conf` and reload again.
This restores manual pins. Complete both steps before rolling Listener back
to a wheel without the indexer module. Leave the last projection available
until expiry or a host pin mismatch.

## Owner setup for Codex App Server (Code Repro)

Owner/operator chạy trên gw-01. Chưa có bước nào dưới đây được chạy thật trên máy này.
Code Repro có hai transport: `router` (mặc định, như hiện nay) và `app_server`. Bot kết
nối tới Codex App Server qua socket `/run/tg-triage-codex-app/app.sock`. Mỗi kết nối là một
tiến trình `tg-triage-codex-app@.service` chạy bằng user riêng `codexapp`: stdin/stdout là
chính kết nối, và tiến trình đó là **relay** `tg_triage.codex_app_relay` (chạy từ venv
Listener) chứ không phải App Server. Relay mới tự khởi động `codex app-server` làm tiến trình
con qua pipe, và **chính relay quyết định** cấu hình thread/turn: chỉ cho bốn method
(`initialize`, `account/read`, `thread/start`, `turn/start`), ép `sandbox: read-only`,
`approvalPolicy: never`, `cwd` là workspace rỗng và tắt mọi tool có sẵn. Client nào vào
được socket cũng không bật lại được shell hay đọc `auth.json`.

Quyền vào socket đi qua group riêng `tgcodex`. Group này **không có thành viên** trong
`/etc/group`; chỉ `tg-triage.service` nhận nó, qua drop-in `codex-app.conf` (xem dưới). Admin web và
code-sync (cùng user/group `tglistener`) không có group này nên không kết nối được. Thư mục
socket thuộc root (`0750 root:tgcodex`) để không ai ngoài root thay được socket; client kiểm
thư mục này và kiểm peer (uid `0` do systemd listen, hoặc `codexapp`) trước khi tin socket.

Driver deploy Listener chỉ **cài file** `tg-triage-codex-app.socket` và
`tg-triage-codex-app@.service` (đọc từ reviewed commit) rồi `daemon-reload`, khi wheel
mới có `tg_triage/repro_app_server.py`. Driver không enable, không start, không cài CLI
và không tạo user hay group. User `codexapp` và group `tgcodex` chỉ là điều kiện **khi máy
dùng App Server**: socket unit đang enable/chạy, hoặc config bản cài có
`code_repro.transport = "app_server"` (config không đọc được thì coi là có). Khi đó driver dừng
nếu user `codexapp` chưa có hoặc cấu hình không an toàn (UID/GID riêng, shell `nologin`,
`tglistener` không thuộc group `codexapp`), hoặc nếu group `tgcodex` thiếu, có thành viên trong
`/etc/group` hay là primary group của một tài khoản. Deploy với `transport = "router"` và socket
tắt không bị các kiểm tra này chặn; unit vẫn được cài ở trạng thái không bật.
Socket bị mask thì driver từ chối cài trước khi dừng bot. Trạng thái socket trước deploy
được ghi vào `deployment.json` và `backup.json` (`codex_app_socket_before`).

> **Unit bot không nhắc tới `tgcodex`.** `systemd/tg-triage.service` giữ nguyên như bản trước
> (`SupplementaryGroups=agentfleet`, `ReadWritePaths=/var/lib/agentfleet/tg /run/agentfleet`), nên máy
> chưa có group `tgcodex`, hoặc chưa dùng App Server, cài và khởi động bot như cũ. Nếu unit nhắc tới
> một group không tồn tại thì systemd không khởi động được bot (lỗi `216/GROUP`), vì vậy group và
> thư mục socket đi qua một **drop-in** riêng, `systemd/tg-triage.service.d/codex-app.conf`, đúng hai
> dòng trong `[Service]`:
>
> ~~~ini
> SupplementaryGroups=tgcodex
> ReadWritePaths=-/run/tg-triage-codex-app
> ~~~
>
> Drop-in **cộng thêm** vào danh sách của unit chính, không thay thế: bot nhận `agentfleet` và
> `tgcodex`, và `ReadWritePaths` có cả ba đường dẫn (systemd.unit(5) mục drop-in: file `.conf` được
> gộp và parse sau unit chính; systemd.exec(5): `SupplementaryGroups=` và `ReadWritePaths=` có thể
> đặt nhiều lần, chỉ một giá trị rỗng mới xoá danh sách trước). Dòng `ReadWritePaths` chỉ là
> phòng hờ (kết nối tới socket Unix không cần quyền ghi); dấu `-` để bot vẫn khởi động khi thư mục
> chưa có.
>
> - `codex-app enable` cài drop-in vào `/etc/systemd/system/tg-triage.service.d/codex-app.conf`
>   **sau khi** `check` đã qua (kể cả group `tgcodex` tồn tại, không thành viên), rồi `daemon-reload`,
>   rồi bật socket. `codex-app disable` tắt socket, gỡ drop-in, `daemon-reload`.
> - Cả hai **không restart bot**, giống mọi lệnh `codex-app` khác: một tiến trình đang chạy giữ nguyên
>   group lúc nó khởi động, nên bot chỉ nhận (hoặc mất) `tgcodex` ở lần restart kế tiếp. Restart đó là
>   bước 9, một việc Owner làm có chủ ý.
> - Driver deploy thường và `--rollback` không cài, không gỡ drop-in. Nếu drop-in đang có mà group
>   `tgcodex` không còn, chúng **dừng trước khi dừng bot** (tránh `216/GROUP`): tạo lại group
>   (`sudo groupadd --system tgcodex`) hoặc chạy `codex-app disable` rồi deploy lại.

| Tài nguyên | Giá trị |
|---|---|
| Socket | `/run/tg-triage-codex-app/app.sock`, `codexapp:tgcodex`, `0660`; thư mục `0750 root:tgcodex` |
| Group client | `tgcodex`, không thành viên; chỉ `tg-triage.service` nhận, qua drop-in `tg-triage.service.d/codex-app.conf` |
| Relay | `/opt/agentfleet/listener/.venv/bin/python -I -B -m tg_triage.codex_app_relay`, chạy dưới `codexapp`; `codexapp` phải đọc được venv Listener |
| `CODEX_HOME` | `/var/lib/tg-triage-codex`, `0700 codexapp:codexapp`, nơi duy nhất App Server được ghi |
| Workspace | `/var/lib/tg-triage-codex-workspace`, `0555 root:root`, luôn rỗng |
| CLI (ghim) | `@openai/codex` **0.169.1** tại `/opt/codex-app/node_modules/.bin/codex`, root sở hữu |

1. Tạo user và hai group riêng. Không thêm ai vào `codexapp` hay `tgcodex` (không `usermod -aG`,
   không dùng làm primary group của tài khoản nào): thành viên của `tgcodex` nói chuyện được với
   App Server.

   ~~~sh
   getent group codexapp >/dev/null || sudo groupadd --system codexapp
   getent group tgcodex >/dev/null || sudo groupadd --system tgcodex
   id -u codexapp >/dev/null 2>&1 || sudo useradd --system --gid codexapp --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin codexapp
   getent group tgcodex    # dòng cuối (danh sách thành viên) phải rỗng
   ~~~

2. Cài CLI đã ghim dưới quyền root, vào thư mục root sở hữu để chính App Server không sửa
   được file chạy của nó. Cần Node có sẵn cho hệ thống (ví dụ `/usr/bin/node`), không dùng
   Node nằm trong `/home` vì unit có `ProtectHome=yes`. Không dùng phiên bản khác: unit,
   driver và test đều dựng theo đúng bản này.

   ~~~sh
   sudo install -d -o root -g root -m 0755 /opt/codex-app
   sudo npm install --prefix /opt/codex-app --save-exact --no-audit --no-fund --ignore-scripts @openai/codex@0.169.1
   sudo chown -R root:root /opt/codex-app && sudo chmod -R go-w /opt/codex-app
   node -p "require('/opt/codex-app/node_modules/@openai/codex/package.json').version"   # phải in 0.169.1
   sudo -u codexapp /opt/codex-app/node_modules/.bin/codex --version
   ~~~

3. Cài tmpfiles (sau khi user và group đã có, nếu không các dòng `codexapp`/`tgcodex` bị bỏ qua)
   và kiểm quyền.

   ~~~sh
   sudo install -m 0644 "$SRC/systemd/agentfleet-tmpfiles.conf" /etc/tmpfiles.d/agentfleet.conf
   sudo systemd-tmpfiles --create /etc/tmpfiles.d/agentfleet.conf
   stat -c '%a %U:%G %n' /run/tg-triage-codex-app /var/lib/tg-triage-codex /var/lib/tg-triage-codex-workspace
   ls -A /var/lib/tg-triage-codex-workspace    # không in gì
   ~~~

   Mong đợi `750 root:tgcodex`, `700 codexapp:codexapp`, `555 root:root`.
   `/run/tg-triage-codex-app` nằm trên tmpfs: tmpfiles tạo lại mỗi lần boot và unit socket
   chạy sau `systemd-tmpfiles-setup.service`. Thư mục này nằm ngoài `/run/agentfleet` (thư mục
   nhóm-ghi được `2775 root:agentfleet`) có chủ đích: ở đó một thành viên nhóm thay được socket.

4. Kiểm unit helper `tg-triage-secretd.service` trong release trước khi cài ở bước 7.
   Unit có `-/var/lib/tg-triage-codex` trong `ReadWritePaths` (dấu `-` để helper vẫn
   khởi động trên máy chưa tạo `codexapp`).
   Helper chạy bằng UID root mặc định của systemd với `Group=tg-triage-admin-ipc`.
   Bỏ chỉ thị `User=` khỏi unit và các drop-in của helper. Trên gw-01, khi khai báo
   `User=root` cùng `NoNewPrivileges=yes`, helper mất `CAP_SETUID` và tiến trình
   verify `codex-auth` không hạ được quyền xuống `codexapp`. Lệnh
   `subprocess.run(user=…, group=…)` của `secret_verify.isolated_verify` cũng cần
   capability này để khởi chạy `secretd-probe` dưới tài khoản `tg-triage-probe`.
   Lỗi `OSError` khi khởi chạy thành `verify_failed` trước bước ghi, nên các lần
   lưu GitHub token, `model-key.json` và `router-key` có dùng probe có thể báo
   `verify_failed` dù giá trị hợp lệ, mà job không bị khóa chờ đối soát.
   Owner nên xem lại các kết quả `verify_failed` trước đây trong audit log secrets
   (mặc định `/var/lib/tg-triage-audit/secrets-audit.log`).

5. Khi cài App Server lần đầu, chạy driver deploy Listener để cài unit App Server.
   Kết quả có `codex_app_units_installed`. Nếu máy đã chạy App Server và chỉ cần
   sửa unit helper, sang bước 7 để đối soát trước khi quyết định có chạy driver.

6. Kiểm điều kiện rồi bật socket. Lệnh `enable` luôn chạy lại `check` trước.
   `check` đọc phiên bản CLI từ `package.json` (không chạy CLI bằng root), kiểm user và group
   `tgcodex` (không thành viên), quyền ba thư mục (socket: `root:tgcodex 0750`), workspace rỗng,
   và **venv Listener đọc được bởi `codexapp`** (mọi thư mục từ `/opt` xuống `.venv/bin` có quyền
   search cho "other", interpreter đọc+chạy được; cả đường import thật của relay — `.venv`, `lib`,
   `pythonX.Y`, `site-packages`, `tg_triage` — có quyền search cho "other" và
   `tg_triage/codex_app_relay.py` đọc được; nếu `/opt/agentfleet` đang `0750` thì sửa quyền trước,
   không thêm `codexapp` vào group nào), **và toàn vẹn**: những thứ `codexapp` (giữ token OpenAI)
   nạp để chạy relay phải thuộc root (uid 0) và không group/other ghi được: file relay cùng mọi thư
   mục từ nó lên tới `.venv`, `.venv/bin/python` (và file đích nếu là symlink), `.venv/bin`,
   `tg_triage/__init__.py`, mọi `*.pth` trong `site-packages` (chúng chạy mã lúc khởi động), và thư
   mục chứa `.venv` (`/opt/agentfleet/listener`). `__init__.py` và `*.pth` còn phải đọc được. Sai
   phiên bản, thiếu user/group hay venv không đọc được thì dừng, **không tự cài, không tự sửa quyền**.
   Sau khi `check` qua, `enable` mới cài drop-in của bot (nội dung đọc từ
   `systemd/tg-triage.service.d/codex-app.conf` trong checkout chứa driver, và chỉ chấp nhận đúng hai
   dòng cài đặt ở trên), `daemon-reload`, rồi `enable --now` socket. Nó không restart bot.

   ~~~sh
   sudo /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py codex-app check
   sudo /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py codex-app enable
   ls -l /run/tg-triage-codex-app/app.sock    # srw-rw---- codexapp tgcodex
   ~~~

7. Cập nhật helper và nạp tài khoản OAuth Codex theo thứ tự sau.

   1. Chạy `secretd --list-recovery`. Trên gw-01, xác nhận job `codex-auth` là
      job duy nhất còn chờ đối soát và không có job ghi đang chạy. Owner chỉ ACK
      job đó sau khi đối soát xác nhận `/var/lib/tg-triage-codex` không có
      `auth.json` mới. Khi cài lần đầu, nếu danh sách trống thì bỏ qua ACK.
      Driver dùng `check_secret_recovery` (`deploy/agentfleet_deploy.py:227–253`)
      để từ chối deploy khi còn job bị khóa chờ đối soát.

      ~~~sh
      sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secretd --list-recovery
      sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage secretd --ack-recovery <job-id>
      ~~~

      **Từ lúc ACK đến khi helper restart xong, không ai được gửi yêu cầu `codex-auth`.**

   2. Có thể bỏ qua driver deploy vì bản sửa unit này không đổi Python runtime.

   3. Cài unit từ release đã bỏ chỉ thị `User=`, nạp lại cấu hình systemd và restart helper.

      ~~~sh
      sudo install -m 0644 "$SRC/systemd/tg-triage-secretd.service" /etc/systemd/system/tg-triage-secretd.service
      sudo systemctl daemon-reload
      sudo systemctl restart tg-triage-secretd.service
      ~~~

      Nếu helper dừng với mã thoát 2, cài lại unit từ release trước,
      chạy `sudo systemctl daemon-reload` rồi restart helper.

   4. Xác nhận helper `active` và `TasksMax=160`, rồi kiểm UID, capability và thư mục runtime.

      ~~~sh
      systemctl is-active tg-triage-secretd.service
      systemctl show tg-triage-secretd.service -p TasksMax
      systemctl show -p User --value tg-triage-secretd
      systemctl cat tg-triage-secretd
      grep -E 'Cap(Prm|Eff)' /proc/$(systemctl show -p MainPID --value tg-triage-secretd)/status
      stat -c '%a %U:%G' /run/tg-triage-secretd
      ~~~

      - `systemctl show -p User --value` in một dòng trống.
      - `systemctl cat` không có drop-in đặt `User=`. Nếu thấy chỉ thị này,
        lấy đường dẫn drop-in từ dòng chú thích ngay trên nội dung file,
        rồi bỏ chỉ thị `User=` khỏi file đó. Nếu file chỉ đặt `User=`, gỡ cả
        file. Chạy lại `daemon-reload`, restart và lặp lại các kiểm tra ở bước này.
      - `grep` in `CapPrm: 00000000000000c1` và `CapEff: 00000000000000c1`.
      - `stat` in `750 root:tg-triage-admin-ipc`.

   5. Nếu còn dùng giao diện nhập tệp cũ, thử một `auth.json` đúng định dạng với token giả. Kết quả
      phải là `verify_failed`. Chạy lại `secretd --list-recovery` và xác nhận không
      có job chờ đối soát mới. Dừng nếu kết quả khác.

   6. Owner vào **Key & cấu hình → Tài khoản Codex**, thêm tài khoản riêng của bot bằng
      mã thiết bị và chọn **Chuyển sang**. Kiểm tra tên đang dùng bằng `sudo tg-triage codex status`.

   Chạy smoke và đổi transport sau khi UI báo đã cấu hình.
   Nếu App Server đã chạy, tạm ngừng nhận ca Code Repro và đợi mọi instance App Server
   kết thúc trước khi đổi hay quay về tài khoản. Một instance đang chạy vẫn có thể ghi
   token làm mới của tài khoản cũ vào cùng file.

8. Smoke, sau bước 7. Một ca giả cố định, không tool, không GitHub, không đọc DB. In
   `outcome`, `conclusion`, thời gian, không in nội dung model. Thoát khác 0 khi lỗi. Script
   cần bản `codex_app_server.py` có chữ ký mới (stream S2). Chạy dưới `tglistener` kèm group
   `tgcodex` để thử đúng quyền group; việc này chưa chứng minh sandbox của unit bot tới được
   socket, phần đó chứng minh ở dry-run 5.0.

   ~~~sh
   sudo -u tglistener -g tgcodex /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/scripts/app-server-smoke.py --model <MODEL> [--image <PNG>]
   ~~~

   Cần `-g tgcodex` vì chính `tglistener` không có group này, và phải như vậy: admin web và
   code-sync cũng chạy dưới `tglistener`.

   **Kiểm bắt buộc trước 5a: đếm ca `unsupported`.** Relay tắt hết tool có sẵn của App Server
   (shell, `view_image`, goals, multi-agent, web search, apps/connectors, `request_user_input`)
   trên cấu hình thread, nhưng việc đó mới được chứng minh trên server giả (provider giả, không
   tài khoản). Với **tài khoản và model thật**, chạy smoke (có ảnh) và dry-run 5.0 vài lần rồi
   đếm lượt kết thúc `unsupported` — nó nghĩa là model đã đòi một tool/item mà adapter từ chối,
   tức tool có sẵn nào đó vẫn còn:

   ~~~sh
   sudo -u tglistener /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/scripts/repro-report.py --db /var/lib/agentfleet/tg/triage.sqlite3 --days 1
   sudo journalctl -u tg-triage --since "-1h" | grep -c 'app server item type unsupported'
   ~~~

   Số `unsupported` trong khối `model_usage provider=app_server` và số dòng log phải bằng **0**.
   Khác 0 thì dừng, ghi loại item (log chỉ có tên loại, không có nội dung) và báo Owner; không
   sang 5a. Kết quả đếm đưa vào phiếu preflight.

   Nếu instance chết ngay (xem `journalctl -u 'tg-triage-codex-app@*'`, ví dụ SIGSYS hay lỗi
   sandbox) thì báo lại; không nới `SystemCallFilter`/`RestrictNamespaces` tay trên máy thật
   khi chưa được duyệt.

9. Chuyển transport, chỉ theo phiếu preflight 5.0/5a đã có GO. Sửa `/etc/tg-triage/listener.toml`
   rồi kiểm cấu hình và restart bot.

   > **Cảnh báo thứ tự.** Chỉ đổi `code_repro.transport = "app_server"` **sau khi** socket đã
   > bật (bước 6, `ls -l /run/tg-triage-codex-app/app.sock` thấy file socket) và smoke bước 8
   > đã qua. Làm ngược, bot khởi động với transport mà socket chưa có thì mọi ca Code Repro hỏng
   > với `router_failure`. `check-config` chặn đúng trường hợp này: khi `code_repro.enabled = true`
   > mà `transport = "app_server"` và socket không tồn tại (hoặc máy không có `AF_UNIX`), nó vẫn in
   > cấu hình đã che nhưng **thoát mã 2** kèm dòng `ConfigError` trên stderr. Mã 2 nghĩa là chưa
   > được restart bot; bật socket trước, chạy lại `check-config` tới khi thoát mã 0 rồi mới
   > `systemctl restart tg-triage`.

   ~~~toml
   [code_repro]
   transport = "app_server"

   [code_repro.app_server]
   socket = "/run/tg-triage-codex-app/app.sock"
   workspace = "/var/lib/tg-triage-codex-workspace"
   model = "<model id của App Server>"
   ~~~

   ~~~sh
   sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage check-config --config /etc/tg-triage/listener.toml --env-file /etc/agentfleet/tg-triage.env
   sudo systemctl restart tg-triage
   ~~~

   Unit bot **không đổi**: group `tgcodex` (cần để mở được socket) và `-/run/tg-triage-codex-app` (chỉ
   là phòng hờ: kết nối tới socket Unix không cần quyền ghi, nên dòng này không phải điều kiện để
   kết nối dưới `ProtectSystem=strict`) đã vào qua drop-in ở bước 6, và `systemctl restart tg-triage` ở trên là lần
   restart bot nhận chúng. Kiểm sau restart:
   `systemctl show tg-triage -p SupplementaryGroups -p ReadWritePaths` phải có `tgcodex` và đường dẫn
   socket. `tg-triage-admin.service` và `tg-triage-code-sync.service` **không** đổi và không được nhận
   group `tgcodex`.

10. Rollback, từ nhanh tới sâu:

    - Về router: đặt `transport = "router"` (hoặc `code_repro.enabled = false`) rồi
      `sudo systemctl restart tg-triage`. Không cần gỡ unit hay đụng App Server.
    - Đóng socket, kết thúc kết nối đang mở và gỡ drop-in của bot (không cần CLI hay user hợp lệ).
      Bot đang chạy vẫn giữ group `tgcodex` tới lần restart sau, không gây hại. Lệnh chạy đủ bốn
      bước (tắt socket, dừng instance, gỡ drop-in, `daemon-reload`) kể cả khi một bước lỗi, ví dụ
      unit socket không còn; nếu có bước lỗi nó in tên bước đó ra stderr và thoát mã 1, chạy lại sau
      khi sửa nguyên nhân:

      ~~~sh
      sudo /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py codex-app disable
      ~~~

    - Rollback wheel bằng `--rollback <LISTENER_BACKUP>`: nếu build khôi phục không có
      `tg_triage/repro_app_server.py`, driver stop và disable socket trước khi đổi venv, giống
      timer code-sync. File unit vẫn nằm trong `/etc/systemd/system`. Deploy tự rollback khi
      health lỗi cũng đi đường này. Driver không bật lại socket sau rollback.
    - Giữ nguyên `/var/lib/tg-triage-codex`: đó là token đã được App Server làm mới. Quay về
      tài khoản trước là việc của UI admin (S4), không xoá thư mục để "reset".

11. Theo dõi hằng ngày khi chạy dài hạn (5b). Báo cáo chỉ đếm, không in chat, code hay
    Evidence; mở DB `mode=ro`, không tạo `Store`. Ô nào thiếu bảng hoặc cột in `n/a`.

    ~~~sh
    sudo -u tglistener /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/scripts/repro-report.py --db /var/lib/agentfleet/tg/triage.sqlite3 --days 1
    ~~~

    Dừng (rollback nhanh ở bước 10, báo Owner) khi có `auth` liên tiếp, `rate_limited` kéo dài
    làm ca tồn đọng, hoặc các điều kiện dừng khác của plan 5b. Nếu script không mở được DB
    đang ở chế độ WAL, tạo bản sao bằng `sqlite3 <DB> ".backup <COPY>"` rồi trỏ `--db` vào bản sao.

### Chọn model và mức suy luận Code Repro trong Admin

1. Trong bảng `[code_repro.app_server]` của `/etc/tg-triage/listener.toml`, giữ `model` là ID mặc định và thêm `models` với 1–8 ID khác nhau đã được duyệt, có cả ID mặc định. Ví dụ khi Owner duyệt hai ID dưới đây và `gpt-6.2-sol` là mặc định:

   ~~~toml
   [code_repro.app_server]
   model = "gpt-6.2-sol"
   models = ["gpt-6.2-sol", "gpt-6.2-astra"]
   ~~~

   Triển khai lần đầu với Admin và `secretd` cùng bản phát hành và giữ `effort`, `efforts` trống trong cấu hình. Khi Owner mở bộ chọn mức suy luận, thêm `efforts = ["low", "medium", "high"]` hoặc một tập con đã duyệt. Giữ `effort` chưa đặt để dùng mặc định của model cho lựa chọn **Theo cấu hình**.

2. Chạy kiểm tra sau khi chỉnh danh sách. Bot đọc lại `model`, `models`, `effort` và `efforts` ở đầu mỗi ca. Nếu tải lỗi, bot dùng các giá trị lúc khởi động và ghi `code_repro_app_server_model_config_reload_failed`.

   ~~~sh
   sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage check-config --config /etc/tg-triage/listener.toml --env-file /etc/agentfleet/tg-triage.env
   ~~~

   Đọc `code_repro.app_server.effective_model`, `model_source` (`config` hoặc `admin`), `effective_effort`, `effort_source` (`admin`, `config` hoặc `model_default`) và `model_override_state`. Khi bỏ model hoặc mức suy luận đã lưu khỏi danh sách, trạng thái tương ứng là `not_allowed` hoặc `effort_not_allowed` và ca kế tiếp dùng cả cặp mặc định. Lưu lại cặp mặc định trong Admin để xử lý cảnh báo này, `bad_format` hoặc `unreadable`.

3. Trong **Key & cấu hình** → **Code Repro (App Server)**, chọn model và mức suy luận, nhập lại mật khẩu và bấm **Chạy thử và lưu**. Ca giả dùng quota ChatGPT của tài khoản Codex. Mức `high` có thể dùng thêm quota và tăng độ trễ. Ngân sách chạy thử là 60 giây và helper giữ khóa ghi qua lúc kiểm cấu hình và hoàn tất job. Thao tác ghi khác có thể nhận `busy`. Mỗi job chạy thử đã nhận tính vào quota chung 10 lượt ghi mỗi giờ, kể cả khi chạy thử thất bại. Probe chạy trong sandbox của `tg-triage-secretd.service` với `LimitNOFILE=256`. Cặp đã lưu áp dụng từ ca kế tiếp. Để khôi phục cả cặp trước còn hợp lệ, nhập lại mật khẩu, bấm **Quay về lựa chọn trước** và xác nhận. Quay về bỏ qua bước chạy thử.

   Nếu có phiên Code Repro App Server hoạt động hoặc helper không đọc được trạng thái systemd, Admin trả `code_repro_busy` trước khi tạo job. Lưu lại cặp mặc định cũng chạy thử. Owner chấp nhận ca mới có thể bắt đầu sau lần kiểm tra, kể cả khi lần chạy thử đang chờ App Server kết thúc. Một bản sao `auth.json` vẫn dùng cùng refresh token. Nếu probe làm mới bằng bản sao, token phía OpenAI vẫn xoay.

4. **Rollback wheel.** Trước khi trở về bản chưa hỗ trợ model tùy chỉnh, chọn một model có trong danh sách của bản đích và lưu bằng mục có sẵn trong bộ chọn. Thao tác này bỏ dấu model tùy chỉnh, kể cả khi ID không đổi. Nếu ID chỉ có ở mục nhập tùy chỉnh, bản cũ sẽ dùng cặp mặc định cấu hình. Xác nhận cặp dự kiến trước khi rollback, sau đó chạy `check-config` và đối chiếu model/mức suy luận hiệu lực trong Admin.

   Với bản cũ hơn chưa hỗ trợ chọn mức suy luận, wheel cũ đọc tệp chỉ có ID model, định dạng vẫn được dùng khi chọn **Theo cấu hình**. Nếu tệp hiện tại có cả model và effort, wheel cũ coi đó là sai định dạng và dùng model mặc định. Nếu còn dùng được Admin mới, chạy thử và lưu model với **Theo cấu hình** trước khi rollback để giữ ID đã chọn. Kiểm tra `check-config` sau khi rollback.

   Tạm dừng thay đổi lựa chọn trên Admin và để bot hiện tại gửi xong các thông báo có mức suy luận trước khi rollback về wheel cũ. Đối chiếu thông báo trong nhóm ops hoặc receipt `sent` của từng `event_id` có liên quan. Outbox giữ tệp theo thời hạn lưu nên kiểm receipt thay vì đợi thư mục trống. Wheel cũ bỏ qua sự kiện có trường `effort`. Nếu cần rollback ngay, ghi lại các ID còn chờ để Owner đối soát khi quay lại bản hỗ trợ. Giữ nguyên outbox và receipt để tránh gửi trùng.

5. **Khẩn cấp.** Trên máy dùng đường dẫn secrets mặc định, đợi mọi job ghi kết thúc và tạm dừng thao tác ghi từ Admin. Owner lưu bản sao bảo mật rồi có thể chạy `sudo rm /etc/tg-triage/secrets/codex-model`. Ca kế tiếp dùng các mặc định trong TOML. Xóa trực tiếp bỏ qua audit và thông báo ops của helper. Chạy lại `check-config` để xác nhận `model_source=config`, `model_override_state=none` và `effort_source` theo cấu hình dự kiến.

### Quản lý nhiều tài khoản Codex

Owner có thể quản lý tối đa 12 tài khoản trên Admin hoặc bằng [CLI của Listener](../listener/README.md).
Tên dài 1–32 ký tự, bắt đầu bằng chữ thường, có thể dùng chữ thường, số, `_` và `-`.
Hai tên `default` và `previous` dành cho tài khoản hiện tại và bản trước của cách cài đặt cũ.
Chạy `sudo tg-triage codex list` để xem danh sách và `sudo tg-triage codex check default`
để kiểm tra tài khoản cũ. Việc xem và kiểm tra vẫn giữ cách nhập tệp và quay về trước đây.
Khi bắt đầu quản lý danh sách, dùng `codex use <tên>` để quay lại bất kỳ tài khoản còn hợp lệ nào.

- `sudo tg-triage codex add work` và `sudo tg-triage codex login work` yêu cầu mở
  `https://auth.openai.com/codex/device` và nhập mã ngắn hạn. Chỉ phiên bắt đầu thao tác thấy mã.
  Hủy bằng Ctrl+C hoặc **Hủy**. Đóng tab không hủy yêu cầu. Thời gian chờ cấp quyền tối đa 15 phút.
- Trong lúc chờ, bot vẫn chạy. Helper giữ khóa ghi secrets cho đến khi job kết thúc.
  Các job đã nhận dùng chung giới hạn 10 lượt mỗi giờ. Nếu gặp `code_repro_busy`, đợi phiên hiện tại
  kết thúc rồi thử lại. `sudo tg-triage codex use work` kiểm tra lại trước khi chọn cho mọi kết nối mới.
- Chỉ tiến trình `codexapp` đọc token. Tệp `listener-accounts.json` trong `/var/lib/tg-triage-codex`
  chứa chỉ mục và lựa chọn. Mỗi thư mục `account-<id>` có quyền 0700, `auth.json` có quyền 0600.
  Khóa phiên luôn ở thư mục gốc. Tránh chạy Codex trực tiếp trong các thư mục này.
- Nếu gặp `recovery_required`, dừng thao tác ghi và đối chiếu `sudo tg-triage codex list`, nhật ký
  cùng `sudo tg-triage secretd --list-recovery` trước khi Owner xác nhận phục hồi. Không in nội dung tệp
  đăng nhập. Trước khi hạ phiên bản, kiểm tra `default` và chuyển về tài khoản đó. Nếu đã gỡ `default`,
  cần lập kế hoạch đăng nhập lại cho bản cũ vì relay cũ chỉ đọc `auth.json` ở thư mục gốc.

### Cổng phiên App Server

Codex CLI tự làm mới token ChatGPT. Hai tiến trình CLI trên cùng `CODEX_HOME` mà cùng đọc lại `auth.json` trước khi tiến trình nào ghi xong sẽ dùng chung một refresh token; bên thua nhận `refresh_token_reused` và OpenAI có thể thu hồi cả họ token. Vì vậy relay (`tg_triage.codex_app_relay`) lấy `flock` trên `CODEX_HOME/listener-session.lock` trước khi mở App Server (không dùng `auth.lock` của CLI, vì giữ file đó sẽ làm CLI tự kẹt khi ghi).

- Phiên bình thường giữ khoá **chia sẻ**; nhiều phiên chạy song song. Khi CLI sắp làm mới (token hết hạn trong vòng `SESSION_MAX_S + 300 s + 240 s` = 1500 s, hoặc `last_refresh` quá cũ khi không đọc được `exp`) phiên lấy khoá **độc quyền**, nên các phiên khác xếp hàng cho đến khi một phiên đã làm mới xong. Với token sống 240 giờ (đo trên gw-01 ngày 08/12), cửa sổ này dài ít nhất khoảng 20 phút, khoảng 10 ngày một lần.
- Relay chờ khoá tối đa 8 giây. Hết hạn, relay không mở App Server, trả lỗi JSON-RPC `-32050` ("Session gate busy") cho yêu cầu đầu và thoát mã 0 (không làm đầy `systemctl --failed`). Adapter đọc đó là `transient` có cờ `gate_busy`. Code Repro thử lại tối đa 2 lần, cách nhau 20 giây; kết nối thử model báo `network`.
- Khi file khoá không mở được hoặc không đạt điều kiện về loại file, chủ sở hữu hay quyền truy cập, relay trả `-32051` và thoát mã 1. Với ca Code Repro, xem journal của unit App Server để đọc `relay closed reason=gate_error code=<lock_invalid|lock_unavailable|unsupported_platform>`. Adapter trả `transient` và Code Repro kết thúc lần kết nối đó. Relay của lần chạy thử model trên Admin chạy riêng và bỏ stderr, nên Admin chỉ báo `network`.
  Kiểm tra `/var/lib/tg-triage-codex/listener-session.lock`. File đúng là file thường do `codexapp:codexapp` sở hữu với mode `0600`. Nếu cần thay file, thực hiện trong cửa sổ bảo trì. Chặn kết nối mới qua socket và tạm dừng các thao tác Codex trên Admin. Chờ tất cả phiên App Server và tác vụ helper liên quan kết thúc, kể cả chạy thử model, đổi và quay về tài khoản. Các tiến trình do Admin khởi chạy riêng không xuất hiện trong danh sách unit App Server. Chỉ thay file khi mọi bên đã nhả khóa. Phiên sau sẽ tạo lại file khóa.
- Đổi tài khoản Codex (`set`/`rollback` của `codex-auth`) lấy khoá độc quyền trong helper, giữ suốt lúc kiểm tra và cài. Nếu có phiên App Server đang chạy, Admin báo “Bot đang có phiên Codex App Server chạy — thử lại sau ít phút. Chưa thay đổi gì.” (`code_repro_busy`) và không đổi gì.
- `SESSION_MAX_S = 960` phải bằng `RuntimeMaxSec` của `tg-triage-codex-app@.service`.
- `tg-triage-codex-app.socket` đặt `MaxConnections=4` và `MaxConnectionsPerSource=4` vì Code Repro và phân loại tin dùng chung tài khoản; chỉ nâng giới hạn này cùng với cổng phiên.
- Nhật ký chỉ có mã cố định: `codex gate mode=<shared|exclusive> reason=<expiry|scheduled|none|unknown>`, `codex gate busy mode=…`, `relay ready_ms=<số nguyên>`. Không có nội dung `auth.json`.
- Rủi ro còn lại: một phản hồi 401 từ API buộc CLI làm mới bất kỳ lúc nào, cổng không chặn được trường hợp này.
- Nghiệm thu sau deploy: nhật ký có `codex gate mode=shared` cho ca thường; p95 của `relay ready_ms` dưới 15 000; `listener-session.lock` có trong `CODEX_HOME`, chủ `codexapp`, mode `0600`.

### Chuyển phân loại tin (Assistant) sang App Server

Owner/operator chạy trên gw-01. Khâu phân loại (`assistant_*`) dùng App Server, với DeepSeek dự phòng cho tin chữ có `model.cloud_consent`. Các biến thể propose, shadow và topic_ref dùng App Server khi đã đặt model. Đường quay lại của Code Repro là `transport = "router"`. Để quay lại luồng phân loại cũ, khôi phục release trước theo bước 7.

**Điều kiện trước.** Làm xong mục "Owner setup for Codex App Server" tới bước 8 (socket bật, tài khoản OAuth đã nạp qua Admin, `codex-app check` qua). Dữ liệu chat, kết quả tool và ảnh (khi có `cloud_image_consent`) đi tới OpenAI dưới tài khoản OAuth của bot, đã che thông tin như hiện nay (TG-30). Việc này cần Owner đồng ý rõ.

1. **Chuẩn bị theo lần chuyển: lưu cấu hình cũ, soạn cấu hình mới.** Mỗi lần chuyển có một mã riêng `<ROLLOUT_ID>`, ví dụ `assistant-app-server-20261209T031500Z` (lấy bằng `date -u +assistant-app-server-%Y%m%dT%H%M%SZ`). Mọi thư mục dưới đây mang mã đó, nên bản của lần trước không bị ghi đè hay lẫn vào. Trước khi đổi bất kỳ thứ gì, lưu `/etc/tg-triage/listener.toml` hiện hành vào thư mục riêng của root (mode `0700`), **ngoài** `/var/backups/agentfleet` (driver quản lý thư mục đó) và ngoài wheel. `cp -p` giữ nguyên chủ sở hữu và mode, nên khôi phục không đổi ai đọc được file. Hai mã SHA-256 phải trùng nhau và hai dòng `stat` phải giống nhau; ghi lại mã SHA-256.

   ~~~sh
   sudo install -d -m 0700 -o root -g root /var/backups/agentfleet-config /var/backups/agentfleet-config/<ROLLOUT_ID>
   sudo cp -p /etc/tg-triage/listener.toml /var/backups/agentfleet-config/<ROLLOUT_ID>/listener.toml.before
   sudo sha256sum /etc/tg-triage/listener.toml /var/backups/agentfleet-config/<ROLLOUT_ID>/listener.toml.before
   sudo stat -c '%U:%G %a %n' /etc/tg-triage/listener.toml /var/backups/agentfleet-config/<ROLLOUT_ID>/listener.toml.before
   ~~~

   Bản cấu hình soạn thảo `<STAGED_CONFIG>` = `/var/tmp/agentfleet-config/<ROLLOUT_ID>/listener.toml.new`. Quyền tối thiểu cho đúng tài khoản: thư mục `0750 root:tglistener` (chỉ root và `tglistener` đi qua được; thư mục `0700` của root sẽ chặn `tglistener` dù file giữ nguyên mode), còn file mang chủ sở hữu và mode của file đang chạy (`cp -p`), nên chỉ tài khoản đang đọc được cấu hình thật mới đọc được bản này. Cấu hình không chứa secret (secret nằm ở thư mục secrets). Bản này chỉ sửa ở đây; `/etc/tg-triage/listener.toml` giữ nguyên tới bước 5.

   ~~~sh
   sudo install -d -m 0750 -o root -g tglistener /var/tmp/agentfleet-config /var/tmp/agentfleet-config/<ROLLOUT_ID>
   sudo cp -p /etc/tg-triage/listener.toml /var/tmp/agentfleet-config/<ROLLOUT_ID>/listener.toml.new
   sudo -u tglistener test -r /var/tmp/agentfleet-config/<ROLLOUT_ID>/listener.toml.new && echo READABLE
   ~~~

   Thêm bảng sau vào `<STAGED_CONFIG>`. `model` bắt buộc khi `authority = "decide"`. Socket và workspace lấy từ `[code_repro.app_server]`. Đặt ID model phân loại đã được Owner duyệt.

   ~~~toml
   [assistant.app_server]
   model = "<model id đã duyệt>"
   link_timeout_s = 120   # trên 25 (ngân sách bắt tay), tối đa 180 (turn_deadline_s)
   max_images = 4         # 0..4; ca có ảnh không vừa hết thì không gửi, và không cắt bớt ảnh
   daily_cap = 0          # 0 = tắt; đếm số lượt gọi của riêng App Server mỗi ngày giờ địa phương
   ~~~

   Cần `model.cloud_consent = true` cho tin chữ; tin có ảnh cần thêm `model.cloud_image_consent = true`. DeepSeek dự phòng cần `provider = "deepseek"` cùng consent như trước. Khi `code_repro.transport = "app_server"`, các khoá `router_base_url` và `models` của `[assistant]` chỉ còn tác dụng với Code Repro router nên loader in cảnh báo deprecated cố định; `router-key` chỉ bắt buộc khi Assistant live và Code Repro bật với transport `router`. Kiểm cấu hình bằng mã ứng viên ở bước 3. Nhóm hiện có: `decide_chat_ids` rỗng nghĩa là mọi nhóm đang nghe dùng decide; ghi lại danh sách chat đang bật trước khi chuyển để hậu kiểm đối chiếu đúng nhóm đó. Không đổi `authority`, `pack_mode` hay `decide_chat_ids` trong cùng lần chuyển.

2. **Kiểm socket hiện tại.** Xác nhận socket đang hoạt động để chạy smoke. Bản mới đặt `MaxConnections=4` và `MaxConnectionsPerSource=4` cùng cổng phiên A2. Áp dụng hai giá trị này ở bước 5 sau khi driver đã cài unit mới và chạy `daemon-reload`.

   ~~~sh
   systemctl is-active tg-triage-codex-app.socket
   ls -l /run/tg-triage-codex-app/app.sock
   ~~~

3. **Stage release, runtime thử, smoke tổng hợp.** Dựng stage bằng `deploy/build_wheel.py` (`build_stage`) như mục "Subsequent deployment". `<LISTENER_STAGE>` gồm `source/` (cây ứng viên: `source/listener`, `source/scripts`, ...), wheel `tg_triage-*.whl`, `source.tar` và `build.json`; **không có `.venv`** và script nằm ở `<LISTENER_STAGE>/source/scripts`, không phải `<LISTENER_STAGE>/scripts`. Không tạo venv riêng và không cài wheel ứng viên ở bước này (driver cài nó ở bước 5b). Runtime thử là chính interpreter production, với phụ thuộc đã khóa trong venv đó, chạy mã ứng viên qua `PYTHONPATH`, đúng cách driver chạy test staged (`test_package`); `PYTHONDONTWRITEBYTECODE=1` để không ghi vào stage. `tglistener` cũng phải đi qua và đọc được `<LISTENER_STAGE>/source` (kiểm bằng `test -r` ở trên; không đọc được thì cấp quyền đọc cho nhóm `tglistener` trên cây stage).

   ~~~sh
   /opt/agentfleet/listener/.venv/bin/python -c 'import sys; sys.path.insert(0,"/srv/agentfleet-split"); from deploy.build_wheel import verify_stage; print(verify_stage("<LISTENER_STAGE>","listener"))'
   (cd <LISTENER_STAGE>/source/listener && PYTHONDONTWRITEBYTECODE=1 AGENTFLEET_LOCK_DIR=$(mktemp -d) PYTHONPATH=src /opt/agentfleet/listener/.venv/bin/python -m unittest discover -s tests -t .)
   sudo env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<LISTENER_STAGE>/source/listener/src /opt/agentfleet/listener/.venv/bin/python -m tg_triage check-config --config <STAGED_CONFIG> --env-file /etc/agentfleet/tg-triage.env
   sudo -u tglistener test -r <LISTENER_STAGE>/source/scripts/app-server-smoke.py && echo READABLE
   ~~~

   Dừng nếu xác minh stage, test hoặc cấu hình báo lỗi. Lưu SHA-256 của `build.json`, `source.tar`, wheel và `<STAGED_CONFIG>` cùng commit của stage dưới quyền controller. Dùng builder từ cùng bản đã review. Chạy lại bộ test stage bằng Linux root và ghi các kiểm tra UID/mode, A2, sandbox và socket trước khi duyệt chuyển. Cấu hình smoke/acceptance lấy model từ `[assistant.app_server]`, socket/workspace từ `[code_repro.app_server]` và pack từ `[assistant].pack_mode`.

   **3a. Cửa sổ riêng cho mọi lệnh gọi App Server ngoài bot.** Q2/cooldown chỉ dùng chung trong cùng tiến trình. Cho cả smoke, cổng 15 ca và bất kỳ lần replay live được duyệt ở đợt khác, dùng một cửa sổ bảo trì độc quyền với tài khoản OAuth. Giữ khóa vận hành suốt cửa sổ, phối hợp dừng mọi client dùng cùng tài khoản (kể cả host khác) và hoãn thao tác Admin/OAuth, CLI và auto-restart. Xác nhận không có đợt cooldown đang hoạt động. Dừng nếu không chứng minh được cô lập. Không chấp nhận người chạy khác trong cửa sổ chỉ vì họ không giữ khóa.

   Trong cùng một shell Bash bảo trì chạy dưới quyền root đã được Owner duyệt, lấy khóa qua FD 9 rồi lưu trạng thái trước cửa sổ vào thư mục riêng ở bước 1 với noclobber. Giữ shell và FD mở qua cả 3b và 4 đến khi xác minh khôi phục. Nếu lệnh lỗi, dừng luồng kiểm tại chỗ và thực hiện bước khép cửa sổ bên dưới. Cửa sổ này kết thúc trước bước 5 nên biên nhận riêng với `units.before` của cutover. Dừng tiến trình bot (intake và Code Repro), Admin và helper. Giữ socket cũ đã active, chỉ dùng socket/workspace đã kiểm từ ứng viên. Chạy lại khối kiểm dưới đây ngay trước mỗi smoke, gate hoặc live replay. Lỗi hoặc session còn sống phải dừng mọi probe.

   ~~~sh
   set -uC
   umask 077
   exec 9>>/run/lock/tg-triage-appserver-maintenance.lock
   flock -n 9 && (
     set -eu
     cd /var/backups/agentfleet-config/<ROLLOUT_ID>
     for unit in tg-triage.service tg-triage-admin.service tg-triage-secretd.service tg-triage-codex-app.socket; do
       state=$(systemctl show "$unit" -p ActiveState --value)
       case "$state" in active|inactive) ;; *) exit 1 ;; esac
       printf "%s %s\n" "$unit" "$state"
     done > acceptance-units.before
     grep -Fx 'tg-triage-codex-app.socket active' acceptance-units.before
     systemctl stop tg-triage.service tg-triage-admin.service
     systemctl stop tg-triage-secretd.service
   )
   ~~~

   ~~~sh
   (
     set -eu
     for unit in tg-triage.service tg-triage-admin.service tg-triage-secretd.service; do
       test "$(systemctl show "$unit" -p ActiveState --value)" = inactive
     done
     test "$(systemctl show tg-triage-codex-app.socket -p ActiveState --value)" = active
     sessions=$(systemctl list-units --no-legend --plain 'tg-triage-codex-app@*')
     test -z "$sessions"
     test -S <SOCKET_TỪ_STAGED_CONFIG>
   )
   ~~~

   **3b. Smoke transport.** Trong cửa sổ 3a và sau khi Owner duyệt cuộc gọi synthetic, chạy một probe phân loại riêng. Probe chỉ gửi một tin giả. Mã thoát 0 đòi parser và guard production chấp nhận chính xác một group CHAT/R7. Đây là kiểm kết nối, độc lập với chứng nhận 15 ca ở bước 4 và canary/drill sau chuyển ở bước 6–7.

   ~~~sh
   sudo -u tglistener -g tgcodex env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<LISTENER_STAGE>/source/listener/src /opt/agentfleet/listener/.venv/bin/python <LISTENER_STAGE>/source/scripts/app-server-smoke.py --decide --config <STAGED_CONFIG> --timeout 120
   ~~~

4. **Cổng thay thế riêng cho lần chuyển PR-2 này.** Bản audit lịch sử không giữ đủ đầu vào, history và kết quả tool để chứng minh cùng bằng chứng. `--cohort-only` có thể báo thống kê tổng hợp từ bản sao đã được Owner duyệt, không đọc secret, ghi output file hay gọi provider. Cổng lịch sử hiện luôn báo thiếu mẫu trước khi gửi. Không replay dữ liệu khách hàng cho đợt chuyển này. Chế độ reconstructed chỉ chẩn đoán và không đủ điều kiện làm cổng. Thu thập bằng chứng replay tương lai là thay đổi riêng.

   Controller chạy `pr2-assistant-acceptance.py` với App Server thật, synthetic đã duyệt và cùng cửa sổ cô lập ở 3a. Dùng commit/manifest/archive/wheel và SHA-256 TOML đã duyệt trước. `<ACCOUNT_SHA>` là SHA-256 của UTF-8 JSON compact `[email.strip().casefold(), workspaceName]` với `ensure_ascii=False` và separators `(",", ":")`, dùng null nếu workspace không có tên. Tính từ danh tính ChatGPT đã duyệt ở nơi riêng của controller. Không in email, workspaceName, token hay nội dung trả lời trong bằng chứng. Script kiểm fingerprint qua account/read không refresh trước mỗi bind; danh tính hoặc stage khác sẽ fail. Không thay lựa chọn OAuth/model/effort trong cửa sổ.

   ~~~sh
   sudo -u tglistener -g tgcodex env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<LISTENER_STAGE>/source/listener/src /opt/agentfleet/listener/.venv/bin/python <LISTENER_STAGE>/source/scripts/pr2-assistant-acceptance.py --stage <LISTENER_STAGE> --builder <REVIEWED_DEPLOY_REPO>/deploy/build_wheel.py --config <STAGED_CONFIG> --commit <APPROVED_COMMIT> --manifest-sha256 <MANIFEST_SHA> --wheel-sha256 <WHEEL_SHA> --source-sha256 <SOURCE_SHA> --config-sha256 <CONFIG_SHA> --account-sha256 <ACCOUNT_SHA> --confirm-synthetic-remote
   ~~~

   Fixture ghim sẵn ba ca độc lập mỗi loại. Chữ rõ → READY/R9 với mẫu bug. Thiếu thông tin → NEED_INFO/R12. Trùng → APPEND/R6 với đúng đích reply synthetic. Cần bằng chứng ticket mở từ guard cho đúng tin reply. Trường issue đã qua guard có thể bổ sung nội dung comment. Nhánh APPEND không gửi câu hỏi. Ảnh → READY/R9 với mã chỉ hiện trong từng PNG và trích nguồn ảnh. Chỉ link → CHAT/F3 qua bộ lọc local của intake, với 0 lượt gọi model. Hai ca âm dùng đúng đường admission và bắt lỗi nếu chạm transport khi thiếu consent chữ hoặc ảnh. Bài kiểm dùng DB tạm, dữ liệu và repo giả, không thực thi write, không đọc DB live, không gọi Telegram, GitHub hay DeepSeek. Dùng lại parser, guard, pack, model và transport production. Stage và cấu hình bị lệch, timeout, sai quyết định, sai target, guard, thiếu capture hoặc thiếu ca đều làm cổng thất bại. Báo số theo loại, tổng hợp và mã lý do cố định kèm số thứ tự ca thất bại. Không ghi tin, nội dung model trả về hoặc đích ticket. Mỗi ca được chạy một lần trong tối đa 20 phút cho cả bộ. Kết quả 15/15, đủ hai ca âm và exit 0 là điều kiện bắt buộc. Nếu fail, lưu kết quả và dừng. Không lựa ca dễ, đổi kỳ vọng, chạy lại ca lẻ, hoặc dùng bộ test giả thay bằng chứng thật. Muốn chạy lại cả corpus cần Owner duyệt cửa sổ mới sau khi chẩn đoán.

   **Khép cửa sổ trên mọi kết quả.** Chờ relay acceptance đóng hoàn toàn, xác nhận không còn phiên và TOML đang chạy vẫn khớp bản trước chuyển. Khôi phục đúng các service đã ghi `active` trong `acceptance-units.before`, giữ socket và mọi unit từng dừng như trước. Kiểm sức khoẻ bot nếu khởi động lại. Nếu từng chạy cả hai, start helper trước Admin. Nếu chỉ Admin từng chạy, dùng `systemctl start --job-mode=ignore-dependencies tg-triage-admin.service`. Xác minh trạng thái đã phục hồi rồi mới đóng FD bằng `exec 9>&-`. Nếu không xác minh được hoặc có dấu hiệu quota, giữ cửa sổ dưới quyền Owner và báo lại trước mọi probe hoặc bước chuyển.

   **Điều kiện chuyển.** Kiểm stage Linux root, smoke 3b, cổng 4, tiền kiểm P1–P13 và kế hoạch rollback đều phải có bằng chứng riêng trước GO. Xác minh release rollback và TOML trước chuyển vẫn dùng được, gồm `9router` / `router-key` và quota nếu release cũ còn cần chúng. Không chuyển khi thiếu đường rollback. Cổng synthetic chỉ chứng minh chức năng trên corpus này trong cấu hình đã duyệt. Nghiệm thu ở bước 6, drill socket và rollback là một cửa sổ có kiểm soát khác sau chuyển, giữ quyền Owner phê duyệt và dừng. Không dùng cổng này để thay nghiệm thu sản xuất hoặc chấp thuận replay dữ liệu thật.

5. **Cutover sau khi các bước 1–4 đạt và Owner duyệt GO.** Driver lưu cấu hình đang áp lúc backup. Nó tự bật lại Admin/helper nếu chúng còn chạy lúc gọi, khi wheel mới có thể chưa đọc được TOML cũ. Dừng bot, Admin, helper và socket trước lệnh deploy. Giữ cả bốn dừng cho tới khi đã áp và kiểm cấu hình mới. Bot chứa cả nhận tin và Code Repro.

   a. Ghi trạng thái **trước khi dừng** vào thư mục backup riêng từ bước 1. Kiểm nội dung biên nhận có đúng bốn unit và các trạng thái đã ổn định. Giữ lại byte của socket unit và template nếu có tại nơi driver ghi. Dừng nếu backup TOML khác cấu hình đang áp, hoặc có phiên App Server chưa thoát.

      ~~~sh
      set -eu
      BACKUP_DIR=/var/backups/agentfleet-config/<ROLLOUT_ID>
      sudo cmp /etc/tg-triage/listener.toml "$BACKUP_DIR/listener.toml.before"
      sudo sh -eu -c '
        cd "$1"
        umask 077
        set -C
        for unit in tg-triage.service tg-triage-admin.service tg-triage-secretd.service tg-triage-codex-app.socket; do
          state=$(systemctl show "$unit" -p ActiveState --value)
          case "$state" in active|inactive|failed) ;; *) exit 1 ;; esac
          printf "%s %s\n" "$unit" "$state"
        done > units.before
        for unit in tg-triage-codex-app.socket tg-triage-codex-app@.service; do
          if [ -f "/etc/systemd/system/$unit" ]; then cp -p "/etc/systemd/system/$unit" "$unit.before"; fi
        done
        systemctl show tg-triage-codex-app.socket -p UnitFileState --value > socket-enablement.before
      ' sh "$BACKUP_DIR"
      sudo cat "$BACKUP_DIR/units.before"
      sudo systemctl stop tg-triage.service tg-triage-admin.service
      sudo systemctl stop tg-triage-secretd.service tg-triage-codex-app.socket
      for unit in tg-triage.service tg-triage-admin.service tg-triage-secretd.service tg-triage-codex-app.socket; do
        test "$(systemctl show "$unit" -p ActiveState --value)" = inactive
      done
      sessions=$(systemctl list-units --no-legend --plain 'tg-triage-codex-app@*')
      test -z "$sessions"
      ~~~

   b. Deploy khi tất cả vẫn dừng. Kết quả phải có `"success": true` và `health_skipped`. Ghi `backup_path` thành `<LISTENER_BACKUP>`; so sánh byte với bản độc lập trước khi áp cấu hình mới. Nếu driver lỗi, dùng bước 7 để xác minh hoặc khôi phục release cũ.

      ~~~sh
      sudo /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service listener --stage <LISTENER_STAGE>
      sudo cmp <LISTENER_BACKUP>/config.toml /var/backups/agentfleet-config/<ROLLOUT_ID>/listener.toml.before
      ~~~

   c. Áp cấu hình mới (giữ chủ sở hữu và mode) rồi kiểm bằng venv vừa cài. Giữ các unit dừng nếu kiểm tra lỗi và làm bước 7.

      ~~~sh
      sudo cp -p /var/tmp/agentfleet-config/<ROLLOUT_ID>/listener.toml.new /etc/tg-triage/listener.toml
      sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage check-config --config /etc/tg-triage/listener.toml --env-file /etc/agentfleet/tg-triage.env
      ~~~

   d. Kiểm bot, Admin và helper còn dừng, không còn phiên, rồi đưa socket mới lên. Driver đã chạy `daemon-reload` khi cài unit. Kiểm đường socket từ cấu hình đã stage và xác nhận cả hai giới hạn kết nối là 4. Nếu lỗi, làm bước 7 trước khi bật bất kỳ client nào.

      ~~~sh
      set -eu
      for unit in tg-triage.service tg-triage-admin.service tg-triage-secretd.service tg-triage-codex-app.socket; do
        test "$(systemctl show "$unit" -p ActiveState --value)" = inactive
      done
      sessions=$(systemctl list-units --no-legend --plain 'tg-triage-codex-app@*')
      test -z "$sessions"
      sudo systemctl start tg-triage-codex-app.socket
      systemctl show tg-triage-codex-app.socket -p MaxConnections -p MaxConnectionsPerSource -p Listen
      systemctl is-active tg-triage-codex-app.socket
      test -S <SOCKET_TỪ_STAGED_CONFIG>
      ~~~

   e. Khôi phục các service ghi `active` trong `units.before`. Khởi động bot trước nếu trước đó chạy; đợi ít nhất 30 giây rồi kiểm `ActiveState=active`, `MainPID>0`, `NRestarts=0` và journal từ lúc start không có ` ERROR ` hay `Traceback`. Sau khi đạt, khởi động helper trước Admin nếu cả hai từng chạy. Nếu chỉ Admin từng chạy, dùng `systemctl start --job-mode=ignore-dependencies tg-triage-admin.service` để giữ helper dừng. Service vốn dừng vẫn dừng. Nếu không đạt, làm bước 7.

6. **Hậu kiểm.** Chỉ đọc, chỉ đếm, mở DB `mode=ro` (hoặc bản sao); không in chat:

   ~~~sh
   sudo -u tglistener sqlite3 "file:/var/lib/agentfleet/tg/triage.sqlite3?mode=ro" \
     "SELECT provider, role, outcome, count(*), sum(cost) FROM model_usage WHERE role IN ('decide','propose') AND ts > CAST(strftime('%s','now','-1 day') AS INTEGER) GROUP BY 1,2,3"
   sudo -u tglistener sqlite3 "file:/var/lib/agentfleet/tg/triage.sqlite3?mode=ro" \
     "SELECT m.provider, m.error_class, count(*) FROM classification_model_calls m JOIN classification_runs r USING(run_id) WHERE r.created_at > CAST(strftime('%s','now','-1 day') AS INTEGER) GROUP BY 1,2"
   sudo journalctl -u tg-triage --since "-1h" | grep -c 'Assistant .* breaker open'
   ~~~

   Hàng `app_server` có `cost` 0 là đúng (gói OAuth không có bảng giá); hàng `deepseek` tính theo bảng giá DeepSeek. Admin hiện provider trước tên model ở từng lần gọi; hàng cũ chưa có provider hiện `router`, `deepseek` hoặc `app_server` suy từ link. Trong cửa sổ canary sau chuyển đã được Owner duyệt, nghiệm thu năm loại tin (chữ rõ ràng, thiếu thông tin, trùng ticket, có ảnh, tin chỉ có link) bằng tin do Owner cung cấp; không gửi tin test hay replay ticket thật khi Owner chưa đồng ý. Thử lỗi (cũng cần Owner đồng ý): tắt socket thì tin chữ phải chuyển sang DeepSeek, tin có ảnh phải chờ mà không mất lượt (WAIT_INFRA, tối đa 24 giờ).

   Đọc `error_class` của lượt phân loại: `rate_limited` và `gate_busy` giữ ưu tiên của phân loại trên Code Repro (Code Repro không nhận ca mới tới khi tin chạy xong, hết hạn hoặc DeepSeek trả lời); `auth`, `unsupported`, `other`, breaker riêng, cap và thiếu consent **không** giữ ưu tiên và không tốn lượt, tin chờ tối đa 24 giờ rồi mới escalate. `model_refused` là từ chối theo nội dung (`cyberPolicy`, `misalignmentPolicyViolation`, `inferenceHookDenied`): đúng một lượt thất bại, không repair, không chuyển nhà cung cấp, không mở breaker. `other` có thể che từ chối nội dung (0.169.1 hạ `BioPolicy` và `InvalidPrompt` thành `other`): lượt dừng ngay, không gửi tin đó cho nhà cung cấp khác, không tốn lượt và không ghi breaker. **Dừng và báo Owner** khi có `auth` liên tiếp, `unsupported` lặp lại (sai model hoặc giao thức), `model_refused` hoặc `other` dồn vào một nhóm, `rate_limited` kéo dài, hoặc `gate_busy` thường xuyên.

7. **Rollback ở cả hai cửa sổ.** Dùng cùng bản lưu từ 5a, kể cả khi rollback sau khi socket, bot hoặc Admin đã chạy ở 5d–5e. Trước khi driver đổi wheel, có thể bỏ lệnh rollback driver khi đã xác minh release và cấu hình cũ vẫn đang áp. Sau khi driver có thể đã đổi wheel (kể cả thất bại giữa chừng), cần rollback với `backup_path` đã xác minh từ driver. Không có backup và không chứng minh được release cũ còn nguyên thì giữ các unit dừng và báo Owner.

   a. Dừng bot, Admin, helper và socket theo đúng khối dừng ở 5a, xác minh tất cả đã dừng và không còn phiên. Dùng `units.before` cũ, tuyệt đối không chụp lại trạng thái sau cutover.

   b. Khi wheel đã đổi, xác minh `<LISTENER_BACKUP>/config.toml` bằng `cmp` với bản độc lập, rồi khôi phục release bằng driver. Driver thấy bot và web đã dừng nên không bật chúng. Giữ DB hiện hành.

      ~~~sh
      sudo /opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service listener --stage <LISTENER_STAGE> --rollback <LISTENER_BACKUP>
      ~~~

   c. So sánh TOML với bản độc lập; khôi phục bản độc lập bằng `cp -p` nếu khác. Kiểm lại byte, chủ sở hữu và mode. Chạy `check-config` bằng release vừa khôi phục. Giữ các unit dừng và báo Owner nếu một kiểm tra lỗi.

      ~~~sh
      set -eu
      BACKUP_DIR=/var/backups/agentfleet-config/<ROLLOUT_ID>
      if ! sudo cmp -s /etc/tg-triage/listener.toml "$BACKUP_DIR/listener.toml.before"; then
        sudo cp -p "$BACKUP_DIR/listener.toml.before" /etc/tg-triage/listener.toml
      fi
      sudo cmp /etc/tg-triage/listener.toml "$BACKUP_DIR/listener.toml.before"
      sudo stat -c '%U:%G %a %n' /etc/tg-triage/listener.toml "$BACKUP_DIR/listener.toml.before"
      sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage check-config --config /etc/tg-triage/listener.toml --env-file /etc/agentfleet/tg-triage.env
      ~~~

   d. Khôi phục socket unit và template cũ từ `*.before` ở 5a (nếu tên nào trước đây không có trong `/etc/systemd/system` thì bỏ đúng file driver vừa cài ở đó). Chạy `systemctl daemon-reload`. Đối chiếu enablement với `socket-enablement.before` và trả về đúng trạng thái nếu driver đã đổi. Chỉ start socket nếu `units.before` ghi `active`, rồi kiểm socket của cấu hình cũ trước khi bật client. Nếu trước đây socket dừng thì giữ dừng.

   e. Bật và kiểm sức khoẻ các service theo 5e, dùng trạng thái gốc trong `units.before`. Chỉ coi rollback hoàn tất khi TOML, release, socket và các service khớp bản ghi trước cutover.

   Cột `classification_model_calls.provider` chỉ được thêm mới nên release cũ vẫn đọc DB bình thường. Bản cũ gọi lại 9router cho phân loại, nên cần `router-key` và quota 9router còn dùng được trước khi rollback.

## Subsequent deployment and recovery

~~~sh
/opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service listener --stage <LISTENER_STAGE>
/opt/agentfleet/nailhub/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service nailhub --stage <NAILHUB_STAGE>
~~~

Production units/code/config/state paths are bound to the selected service. The target
interpreter runs its real staged tests; guards pass before stop. Stop, backup code/config
and SQLite, install --no-index --no-deps --force-reinstall, verify bytes, start, wait >=30s,
then require active/NRestarts=0. NailHub additionally needs the ready log within 60s.

For reviewed intentional removals, pass --allow-removed once per exact installed RECORD
path. No wildcard, directory prefix or unrecorded/unknown-package exception is granted.
A recorded .pyc whose source .py is listed is also allowed, including __pycache__
entries for each Python/cache tag. List the source, not every generated bytecode path;
both source and bytecode removals are printed and recorded. For example, listing
tg_triage/retired.py also permits tg_triage/__pycache__/retired.cpython-312.pyc.
All other missing RECORD paths still abort before stop/install. Accepted removals print as
ALLOW-REMOVED and appear in deployment.json (allowed_removed and guard.allowed_removed),
including the backup's copy. Review the list against the staged commit before deployment:

~~~sh
/opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service listener --stage <LISTENER_STAGE> --allow-removed tg_triage/retired.py --allow-removed tg_triage/retired_data.json
~~~

Journal readiness is read at ANY priority. Listener logging writes to stdout; NailHub
logging writes to stderr. Both use formatted INFO/ERROR lines, and journald does not infer
Python severity from either stream: priority=err filters can miss errors.
The script scans ALL lines since start for ' ERROR ' or 'Traceback'. deployment.json records
commit, wheel SHA256, backup, start-issued boundary, health results and other-unit warnings.

Automatic rollback restores code+config. DB is restored ONLY for failure before start was
issued. After start, keep live DB/WAL/SHM intact. Manual rollback also preserves DB by default:

~~~sh
/opt/agentfleet/listener/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service listener --stage <LISTENER_STAGE> --rollback <LISTENER_BACKUP>
/opt/agentfleet/nailhub/.venv/bin/python /srv/agentfleet-split/deploy/agentfleet_deploy.py --service nailhub --stage <NAILHUB_STAGE> --rollback <NAILHUB_BACKUP>
~~~

Only when the Owner explicitly elects older data, add --restore-db to the chosen manual
rollback command. It validates backup integrity and restores DB with all writers stopped.
If restoration reports failure, preserve backups/failed code and perform manual recovery.
The controller independently verifies real login/browser/systemd and monitors both services
for 24h after cutover; offline tests do not establish those production facts.

## Changelog

| Ngày | Thay đổi |
|---|---|
| 2026-12-27 | Cài đặt, kiểm tra, khôi phục và gỡ cấu hình dự án chính của Listener Admin. |
| 2026-12-09 (GATE 0b vòng 3) | Replay dựng cohort theo lô và giữ `input_not_provable` ngoài mọi cổng. `--diagnostic-reconstructed` là chế độ chẩn đoán riêng. |
| 2026-12-10 (GATE 0b closeout) | Audit lịch sử thiếu bằng chứng để so đầu vào. Cổng replay báo thiếu mẫu trước khi gửi. Lượt PR-2 dùng cổng synthetic 15 ca đã đóng băng và cửa sổ App Server độc quyền, giữ canary/drill sau chuyển riêng. |
| 2026-12-09 (GATE 0b vòng 2) | Mục "Chuyển phân loại tin": lệnh preflight dùng đúng layout stage (`<LISTENER_STAGE>/source/scripts`, `source/listener`, không có `.venv`) với interpreter production và `PYTHONPATH` của mã ứng viên; mã riêng cho từng lần chuyển (`<ROLLOUT_ID>`) cho backup cấu hình, cấu hình stage (thư mục `0750 root:tglistener`) và bản sao DB (thư mục `0700 tglistener`); replay mô tả cohort có bằng chứng, hạn chót riêng cho từng lô, lô đã gửi và lô chấm được, `--strict-history`, dòng tóm tắt mỗi pass và `--compare` quyết mã thoát sau cả hai pass; lúc đổi socket dừng Admin (driver bật lại nó) và kiểm lại không còn phiên ngay trước restart; rollback khi bot đã dừng kiểm cấu hình cũ, kiểm socket, khởi động bot bằng systemd và đọc sức khoẻ. |
| 2026-12-08 (GATE 0b vòng 1) | Mục "Chuyển phân loại tin": lưu cấu hình cũ ra thư mục riêng của root trước khi đổi (`cp -p`, SHA-256, độc lập với wheel và backup của driver); smoke `--decide` đọc socket, workspace và model từ `<STAGED_CONFIG>`, thoát 0 chỉ khi parser và guard production nhận đúng một group `CHAT`; replay đếm theo lô duy nhất, có bước `--cohort-only`, `--min-samples` và `--min-agreement` do Owner chốt, file kết quả luôn mới; trình tự chuyển dừng bot trước để driver không khởi động bot, áp cấu hình mới sau backup của driver rồi mới restart socket và khởi động bot; rollback đối chiếu cấu hình với bản độc lập. |
| 2026-12-08 (C) | Thêm mục "Chuyển phân loại tin (Assistant) sang App Server": kiểm `[assistant.app_server]`, `MaxConnections=4`, smoke `--decide`, replay trên bản sao với `--confirm-remote` và ngưỡng do Owner chốt, hậu kiểm provider/usage, điều kiện dừng và rollback bằng release trước. |
| 2026-12-08 | Thêm mục "Cổng phiên App Server": khoá phiên chống hai tiến trình CLI cùng làm mới token, lỗi `-32050`, thử lại của Code Repro và `code_repro_busy` của `codex-auth`. |
| 2026-12-07 23:50 | Thêm hướng dẫn khi Admin từ chối chạy thử do có phiên Code Repro hoặc truy vấn systemd lỗi, và ghi rõ khoảng chồng lấn còn lại. |
| 2026-12-07 23:08 | Cập nhật hiệu lực theo ca khi sửa danh sách, cách lưu lại mặc định, thời gian giữ khóa và quota dùng chung. |
| 2026-12-07 22:44 | Thêm hướng dẫn danh sách model App Server, đọc kết quả `check-config`, đổi/quay về trên Admin và xóa lựa chọn trong tình huống khẩn cấp. |
| 2026-12-07 | Hướng dẫn đối soát, cập nhật và kiểm tra unit `tg-triage-secretd.service` dùng UID root mặc định để verify `codex-auth` và `secretd-probe` với `NoNewPrivileges=yes`. |
