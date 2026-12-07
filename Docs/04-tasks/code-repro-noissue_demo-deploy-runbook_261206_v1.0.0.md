# Runbook: deploy cho demo Code Repro sáng 07/12/2026

**noissue · v1.0.0 · 06/12/2026 · Owner AlexChu · Người chạy: Owner/operator trên gw-01 (agent không có quyền vào máy)**

Chia hai luồng. **Luồng A** chạy ngay tối nay và là đường demo an toàn. **Luồng B** (S4, nạp OAuth qua UI admin) chỉ làm sau khi S4 qua review và được merge; nếu S4 không kịp, demo bằng Luồng A.

| Mục | Giá trị |
|---|---|
| Commit Luồng A | `8f826e0` (`feat/noissue_code-repro-p2`, PR #35). `main` chưa có P2 |
| Transport khi demo Luồng A | `router` (không đổi config hiện tại) |
| Model App Server (Luồng B) | `gpt-6.2-sol` (Owner chốt 06/12) |
| Tài liệu gốc | `deploy/README.md` mục "Owner setup for Codex App Server (Code Repro)" và "Subsequent deployment and recovery"; `listener/rules/preflight.md` |

Quy ước: `$SRC` là checkout Git tin cậy của repo Listener-ticket trên gw-01 (nơi chạy `deploy/agentfleet_deploy.py`), `$STAGE` là thư mục stage mới.

## Luồng A — tối nay (khoảng 60–90 phút)

> **Kết quả 07/12 (Owner chốt demo bằng Luồng A, S4 deploy sau demo):** không deploy `8f826e0` trước demo — bản đang chạy trên gw-01 đã có Code Repro qua router (`code_repro.enabled = true`, models `cx/gpt-6.1-sol` + `ag/gemini-3.8-flash-medium`, `board.enabled = false`; chưa có `codex_app_server.py`). A0 đạt 08:55; A6 đạt 09:03: ticket https://github.com/personalprojectjob/telegram-agent/issues/221 (8 lượt router `outcome=ok`). A1–A5 dời sang sau demo, làm cùng Luồng B.

### A0. Ghi hiện trạng (2 phút, chỉ đọc)

```sh
systemctl is-active tg-triage tg-triage-secretd tg-triage-admin
ls -t /var/backups/agentfleet* 2>/dev/null | head -3        # hoặc nơi driver ghi backup; tìm deployment.json mới nhất
sudo /opt/agentfleet/listener/.venv/bin/python -m tg_triage check-config --config /etc/tg-triage/listener.toml --env-file /etc/agentfleet/tg-triage.env | grep -E '"enabled"|transport|mode'
```

Ghi lại: commit đang chạy (trong `deployment.json`), `code_repro.enabled` có `true` không. Nếu bản đang chạy chưa có P2 (`code_repro` không có trong check-config) thì DỪNG và báo — deploy lần này sẽ kéo cả P2, cần thêm bước code-sync ở `deploy/README.md` mục "Owner setup for Listener code sync".

### A1. Phiếu preflight (Owner ký trước khi cài)

Chép mẫu ở `listener/rules/preflight.md` vào ghi chú release, điền theo commit `8f826e0`. Bằng chứng offline đã có (máy điều phối Windows, 06/12): full suite `Ran 3283`, `FAILED (errors=1, skipped=41)` — lỗi duy nhất `test_process_lock` có sẵn ở nhánh nền; deploy tests `Ran 87 OK`; policy checker `PASS` (34 rules, 156 runtime files); nx-verifier PASS; nx-reviewer GATE 0b APPROVED. P4/P11 phải lấy từ chính lần chạy của driver trên gw-01 (driver tự chạy test staged trước khi dừng bot). P13: Owner ghi `GO · 2026-12-06`.

### A2. Đưa checkout về đúng commit và build stage

```sh
git -C "$SRC" fetch origin
git -C "$SRC" checkout --detach 8f826e0
git -C "$SRC" rev-parse HEAD        # phải in 8f826e0...
cd "$SRC" && python deploy/build_wheel.py --service listener --commit 8f826e0 --stage "$STAGE"
```

### A3. Chuẩn bị máy cho App Server (chưa bật gì) — `deploy/README.md` bước 1–4

```sh
getent group codexapp >/dev/null || sudo groupadd --system codexapp
getent group tgcodex  >/dev/null || sudo groupadd --system tgcodex
id -u codexapp >/dev/null 2>&1 || sudo useradd --system --gid codexapp --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin codexapp
getent group tgcodex                         # cột cuối phải rỗng

sudo install -d -o root -g root -m 0755 /opt/codex-app
sudo npm install --prefix /opt/codex-app --save-exact --no-audit --no-fund --ignore-scripts @openai/codex@0.169.1
sudo chown -R root:root /opt/codex-app && sudo chmod -R go-w /opt/codex-app
node -p "require('/opt/codex-app/node_modules/@openai/codex/package.json').version"   # 0.169.1

sudo install -m 0644 "$SRC/systemd/agentfleet-tmpfiles.conf" /etc/tmpfiles.d/agentfleet.conf
sudo systemd-tmpfiles --create /etc/tmpfiles.d/agentfleet.conf
stat -c '%a %U:%G %n' /run/tg-triage-codex-app /var/lib/tg-triage-codex /var/lib/tg-triage-codex-workspace
# mong đợi: 750 root:tgcodex · 700 codexapp:codexapp · 555 root:root
```

Bước 4 (unit `secretd` mới có `-/var/lib/tg-triage-codex`): làm theo quy tắc GĐ2 trong `deploy/README.md` — không có job dở, cài unit, `daemon-reload`, restart helper khi rảnh.

### A4. Deploy (bước 5)

```sh
sudo /opt/agentfleet/listener/.venv/bin/python "$SRC/deploy/agentfleet_deploy.py" --service listener --stage "$STAGE"
```

Đạt khi: test staged qua, bot `active`, `NRestarts=0` sau ≥30 s, kết quả có `codex_app_units_installed`. Lỗi health ⇒ driver tự rollback; giữ nguyên output để báo.

### A5. Bật socket (bước 6) — chưa nạp OAuth, chưa đổi transport

```sh
sudo /opt/agentfleet/listener/.venv/bin/python "$SRC/deploy/agentfleet_deploy.py" codex-app check
sudo /opt/agentfleet/listener/.venv/bin/python "$SRC/deploy/agentfleet_deploy.py" codex-app enable
ls -l /run/tg-triage-codex-app/app.sock      # srw-rw---- codexapp tgcodex
```

`check` dừng nếu `/opt/agentfleet` không cho "other" search hoặc venv không thuộc root — sửa quyền theo thông báo, không thêm `codexapp` vào group nào. Bot chưa có group `tgcodex` cho tới lần restart sau; với transport `router` thì không ảnh hưởng.

### A6. Tổng duyệt đường demo bằng router (bắt buộc, làm tối nay)

1. Gửi **một** tin mô tả bug mẫu (kịch bản demo §2) vào group nguồn QA đã duyệt.
2. Xác nhận: bot thả reaction ở group nguồn, tin chữ vào group xử lý; issue mới ở repo private đúng mẫu Bug, có mục Evidence tóm tắt, không có trích đoạn code.
3. Đọc `scripts/repro-report.py --db /var/lib/agentfleet/tg/triage.sqlite3 --days 1` (dưới `tglistener`).
4. **Chụp màn hình** issue + Evidence + group xử lý. Đây là đường lùi cuối nếu demo trực tiếp hỏng.

Nếu ca router ra "Chưa tái hiện được": vẫn là luồng hợp lệ để demo (bot hỏi lại / Define), nhưng chọn tin mẫu khác và chạy lại để có một ca "Khớp code".

## Luồng B — khi S4 đã merge (khoảng 30–45 phút)

1. A2 với commit S4 (stage mới) ⇒ **cài lại unit `tg-triage-secretd.service`** từ commit S4 (có `TasksMax=160`, cần cho `codex app-server` lúc verify; driver deploy KHÔNG tự cài unit này): kiểm không có job đổi key dở, `sudo install -m 0644 "$SRC/systemd/tg-triage-secretd.service" /etc/systemd/system/`, `sudo systemctl daemon-reload`, `sudo systemctl restart tg-triage-secretd` khi rảnh, `systemctl show tg-triage-secretd -p TasksMax` phải ra 160 ⇒ A4 (deploy). Driver giữ socket đã bật.
   - Smoke trước khi dán token thật (khuyến nghị của review): **chỉ sau khi A3 đã tạo user `codexapp`** (nếu chưa, lỗi hạ quyền làm `secretd` khoá ghi ở `recovery_required` cho tới khi `secretd --list-recovery` rồi `--ack-recovery`). Dán một `auth.json` đúng định dạng nhưng token giả — `id_token` phải là JWT giả có phần payload là JSON base64url hợp lệ (ví dụ `{"email":"x@example.com"}`), không phải chuỗi bất kỳ — ⇒ mong đợi lỗi verify (`auth`/mạng), KHÔNG được ra `unsupported`/`cli_missing`/`recovery_required` (nếu ra ⇒ sandbox/TasksMax/CLI có vấn đề, dừng Luồng B).
   - `auth.json` dán lên phải là **một phiên `codex login` riêng cho bot** (đăng nhập xong không dùng tiếp Codex trên máy đó bằng file này), vì App Server sẽ xoay refresh token.
2. Mở UI admin → thẻ **Tài khoản Codex (App Server)** → "Cấu hình tài khoản" → dán nội dung `auth.json` (lấy bằng `codex login` trên máy của Owner) + mật khẩu Admin → chờ hộp xanh "Đã đổi tài khoản Codex… áp dụng ở kết nối kế tiếp" và dòng "Đang dùng: x***@… · Gói: …". Không chép file tay. Lỗi "OpenAI không chấp nhận" ⇒ đăng nhập lại `codex login` rồi dán bản mới. Nếu báo chưa kiểm tra được với OpenAI, thử lại sau rồi đăng nhập lại nếu lỗi còn tiếp diễn. Nếu báo tài khoản có thể đã đổi, đối soát theo mục GĐ2 trong hướng dẫn deploy trước khi thử tiếp. Lưu ý: khi đã đặt `transport = "app_server"` mà chưa nạp `codex-auth`, `tg-triage secrets status` thoát mã 2 — nạp tài khoản TRƯỚC khi đổi transport (đúng thứ tự runbook).
3. Smoke (bước 8) có ảnh: `sudo -u tglistener -g tgcodex /opt/agentfleet/listener/.venv/bin/python "$SRC/scripts/app-server-smoke.py" --model gpt-6.2-sol --image <png>` ⇒ `outcome` hợp lệ.
4. Đếm `unsupported` = 0 (bước 8). Khác 0 ⇒ dừng, demo bằng router.
5. Đổi transport (bước 9): thêm vào `/etc/tg-triage/listener.toml`

   ```toml
   [code_repro]
   transport = "app_server"

   [code_repro.app_server]
   model = "gpt-6.2-sol"
   ```

   `check-config` phải thoát mã 0 ⇒ `sudo systemctl restart tg-triage` ⇒ `systemctl show tg-triage -p SupplementaryGroups` có `tgcodex`.
6. Lặp A6 với transport `app_server`; journal có dòng `app_server role=repro outcome=ok`.

Khi App Server đã chạy, tạm ngừng nhận ca Code Repro và đợi mọi instance App Server kết thúc trước khi đổi hoặc quay về tài khoản. Một instance đang xử lý ca vẫn có thể ghi token làm mới của tài khoản cũ.

## Đường lùi (bất kỳ lúc nào, kể cả giữa demo)

| Tình huống | Làm |
|---|---|
| Ca App Server lỗi | `transport = "router"` (hoặc xoá khối `[code_repro]` vừa thêm) ⇒ `sudo systemctl restart tg-triage` (~10 s) |
| Socket/App Server có vấn đề | `agentfleet_deploy.py codex-app disable` |
| Bản mới lỗi nặng | `agentfleet_deploy.py --service listener --stage "$STAGE" --rollback <BACKUP>` (giữ DB) |
| Demo trực tiếp không ra issue kịp | Mở ảnh chụp ở A6 bước 4 / issue tổng duyệt |

## Changelog

| Version | Date | Time | Author | Description |
|---|---|---|---|---|
| v1.0.0 | 2026-12-06 | 21:30 | Claude (harness AlexChu) | Runbook Luồng A (router, an toàn) + Luồng B (S4 + App Server) cho demo 07/12 |
