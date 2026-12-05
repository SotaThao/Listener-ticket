# THINKPAD: isolated services, cutover and rollback

Owner/controller commands only. Nothing below has been executed on production by the
agent. Use a reviewed split commit and finish the independent production gate first.
Keep configs, credentials, sessions, browser profiles and backups outside Git.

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

The deploy driver reads code-sync units from the reviewed commit in the
trusted Git checkout. Keep that commit available locally and verify the
installed units separately on gw-01.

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
