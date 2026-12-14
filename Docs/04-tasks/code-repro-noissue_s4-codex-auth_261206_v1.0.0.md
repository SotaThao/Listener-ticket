# Plan S4: đổi tài khoản OAuth Codex trên UI admin

**noissue · v1.0.0 · 06/12/2026 · Owner AlexChu · Trạng thái: bản sửa sau review đã kiểm offline. Chờ review độc lập và kiểm Linux**

Plan cha: [App Server wiring](code-repro-noissue_app-server-wiring_261206_v1.0.0.md) §6 "S4", quyết định Q1/X1. Runbook demo: [demo deploy](code-repro-noissue_demo-deploy-runbook_261206_v1.0.0.md) Luồng B. Thiết kế nền: [Secret UI Product](../01-product/secret-ui-noissue_product_261127_v1.0.0.md), [Secret UI Engineering](../02-engineering/secret-ui-noissue_engineering_261127_v1.0.0.md).

## 1. Mục tiêu

Owner nạp và đổi tài khoản OAuth Codex mà bot dùng cho App Server ngay trên UI admin, đi đúng đường đổi key hiện có (`secretd`: verify trước khi lưu, giữ bản trước, audit, notice group ops). Token không bao giờ được chép tay vào máy, không in ra log/UI/audit.

## 2. Hành vi (Product)

- Trang Secrets có thêm một dòng **Tài khoản Codex (App Server)**, key `codex-auth`.
- Trạng thái hiển thị: chưa cấu hình / đang dùng `a***@domain` · gói `<plan>` · verify lúc `<thời gian>` · có bản trước hay không. Không hiện token.
- **Đổi tài khoản**: Owner dán nội dung `auth.json` (lấy bằng `codex login` trên máy của Owner) vào ô ẩn ký tự + mật khẩu xác nhận → `secretd` verify với OpenAI → thành công thì thay tài khoản; thất bại thì giữ tài khoản cũ, báo lý do cố định (`auth`, `network`, `timeout`, `bad_format`, `unsupported`).
- **Quay về bản trước**: đổi lại tài khoản trước đó (verify trước khi đổi; refresh token của bản trước có thể đã hết hiệu lực ⇒ báo phải đăng nhập lại).
- Không restart bot: kết nối App Server kế tiếp dùng tài khoản mới.
- Giữ nguyên 8 trạng thái job, CSRF, Origin, rate limit, lịch sử và notice của Secret UI hiện có.

## 3. Thiết kế (Engineering) — điểm chốt

| Chủ đề | Quyết định |
|---|---|
| Key | `codex-auth` thêm vào `CATALOG` của `secrets_store.py`; chỉ bắt buộc khi `code_repro.transport = "app_server"` |
| Nơi giữ token | **Chỉ trong `CODEX_HOME`** (`/var/lib/tg-triage-codex/auth.json`, `0600 codexapp`). Bản trước: `CODEX_HOME/auth.json.prev` (snapshot bản **đang chạy** lúc đổi, vì App Server tự làm mới token). `secretd` chỉ lưu metadata (email che, gói, thời điểm) trong state của nó. Không chép token vào `/etc/tg-triage/secrets` |
| Ai ghi | `secretd` (root, không có `CAP_DAC_OVERRIDE`) chạy một tiến trình con đã hạ quyền xuống `codexapp` (`setgid`/`setuid`, có sẵn `CAP_SETUID`/`CAP_SETGID`) để verify và ghi. Token đi qua pipe tới tiến trình con, không qua file tạm ngoài `CODEX_HOME` |
| Kiểm định dạng | JSON object ≤ 64 KiB, có các trường token mà Codex 0.169.1 đòi (executor xác nhận tên trường trên source tag `rust-v0.169.1`); sai ⇒ `bad_format`, không echo nội dung |
| Verify | Tiến trình con (`codexapp`) tạo thư mục tạm `0700` trong `CODEX_HOME`, ghi bản mới, chạy CLI ghim `codex app-server` với `CODEX_HOME` tạm, `initialize` + `account/read {refreshToken: true}`, timeout 60 s. Có tài khoản ChatGPT ⇒ đạt; lấy email (che) + gói. Vì refresh có thể xoay token, **bản cài vào là bản sau verify** trong thư mục tạm, không phải bản dán |
| Cài | Đổi tên nguyên tử: bản đang chạy → `auth.json.prev`, bản sau verify → `auth.json`; dọn thư mục tạm |
| Audit/notice | Như key khác: `{ts, action, name, actor, source, result}`; không có token, không có email đầy đủ |
| IPC | `status` thêm `codex: {configured, account, plan, verified_at, previous_available}` (account đã che). `set`/`rollback` dùng lại schema hiện có với `name = "codex-auth"`, không có `restart` |
| systemd | `tg-triage-secretd.service`: kiểm `TasksMax=24` có đủ cho `codex app-server` (Node + Rust); nâng nếu cần, ghi lý do |
| UI | Dùng lại panel đổi key hiện có (ô mật khẩu nhận JSON dán vào), thêm dòng trạng thái tài khoản; theo ảnh Mong muốn đã duyệt |

## 4. Visual Gate (bậc 2, HAS_CODE = true)

Patch tạm `admin_static` + dữ liệu giả, chụp bằng Chromium headless (cùng cách `test_x3_secret_panel_real_dom_events_and_breakpoints`), 2 chiều rộng (1200, 390), 3 trạng thái: chưa cấu hình · đã cấu hình · đổi thành công. Ảnh để ngoài repo: `D:\Listener\evidence\T-261206-s4-codex-auth\prompts\01-mockup\`. Patch vứt sau khi Owner duyệt; code thật chỉ bắt đầu sau đó.

## 5. Stream code (sau khi duyệt ảnh)

| Stream | Cụm file | Phụ thuộc |
|---|---|---|
| S4-BE | `secrets_store.py`, `secret_verify.py`, `secret_rotation.py`, `secretd.py`, `secret_ipc.py`, `systemd/tg-triage-secretd.service`, test tương ứng | Sở hữu hợp đồng IPC `status.codex` + mã kết quả |
| S4-FE | `admin.py`, `admin_static/*`, `test_admin_static.py` + test admin API | Đọc hợp đồng IPC, không tự khai báo lại |
| Docs | Secret UI Product + Engineering: thêm mục `codex-auth`; `deploy/README.md` bước 7 bỏ BLOCKED | Sau BE/FE |

Cổng: nx-verifier từng stream → gộp → full suite → nx-reviewer GATE 0b (credential).

## 6. Rủi ro

| Rủi ro | Giảm thiểu |
|---|---|
| Làm trong một đêm | Luồng A (router) là đường demo dự phòng; S4 không kịp review thì không deploy |
| Refresh token xoay vòng làm hỏng bản trước | Bản trước là snapshot bản đang chạy; quay về mà verify lỗi thì giữ hiện tại, báo đăng nhập lại |
| Verify cần mạng + nhiều thread | Kiểm `TasksMax`, timeout 60 s, lỗi trả mã cố định |
| Windows không test được `setuid` thật | Runner tiến trình con inject được; test trên Linux ở bước 5.0 |

## Dispatch log

| Khi | Việc | Executor | Branch | Worktree | Trạng thái |
|---|---|---|---|---|---|
| 2026-12-07 | Cổng Route C: Owner duyệt plan, executor nx-executor Sonnet 5.5 · high; verifier/reviewer xhigh | — | `feat/noissue_codex-auth-admin-ui` (từ `feat/noissue_code-repro-p2` @ `8f826e0`) | `D:\Listener\Listener-ticket-s4` (tích hợp) | Đã duyệt |
| 2026-12-07 | 01-mockup (Visual Gate bậc 2, patch tạm + Chromium headless, 6 ảnh) | nx-executor | `mockup/s4-codex-auth` (đã xoá) | đã gỡ | ✅ VISUAL APPROVED — ảnh + patch tham chiếu ở `D:\Listener\evidence\T-261206-s4-codex-auth\prompts\01-mockup\`; Owner duyệt kèm sửa lỗi CSS nút chính |
| 2026-12-07 | S4-BE (secretd, verify tiến trình con codexapp, IPC `status.codex`) | nx-executor · high | `…--be` | `D:\Listener\Listener-ticket-s4-be` | ✅ 62 test mới; `TasksMax` 24→160; cần 3 sửa tích hợp |
| 2026-12-07 | S4-FE (admin HTTP + UI theo ảnh duyệt, evidence sau code) | nx-executor · high | `…--fe` | `D:\Listener\Listener-ticket-s4-fe` | ✅ nx-verifier PASS; 6 ảnh actual trùng byte 6/6 với ảnh duyệt (`02-fe-code\`) |
| 2026-12-07 | Gộp BE+FE + lượt sửa tích hợp (nhãn `previous_invalid`, `codex-auth` required khi app_server, giới hạn body 64 KiB theo `value_limit`, sửa `admin._secret_status`, inventory, e2e HTTP→IPC→secretd, 7 MINOR FE) | nx-executor · high | `feat/noissue_codex-auth-admin-ui` | `D:\Listener\Listener-ticket-s4` | ✅ 290 test OK (skipped=27 Linux-only); policy PASS (157) |
| 2026-12-07 | Full suite + nx-verifier BE/tích hợp + nx-reviewer GATE 0b | controller / nx-verifier xhigh / nx-reviewer xhigh | — | `…-s4` | Verifier PASS, GATE 0b APPROVED trên bản tích hợp. Windows chạy 3.358 test, 42 skip và 1 lỗi `test_abnormal_exit_releases_lock` trùng baseline. |
| 2026-12-07 | Sửa sau review | Codex | `feat/noissue_codex-auth-admin-ui--fix` | `D:\Listener\Listener-ticket-s4-fix` | Cập nhật hướng dẫn deploy, phân loại lỗi xác thực và lỗi tạm, chốt đối soát khi kết quả ghi không chắc chắn, sửa email che và chặn CLI ghi tài khoản. |

### Kết quả bản sửa sau review

- Listener trên Windows: `python -m unittest discover -s tests -t .` chạy 3.364 test trong 1.258 giây. Kết quả `FAILED (errors=1, skipped=40)`, exit 1. Tập lỗi trùng baseline `8f826e0`. Ca `test_abnormal_exit_releases_lock` tái hiện riêng ở cả hai bản với `AlreadyRunning`.
- Kiểm tập trung 237 test, `OK (skipped=27)`, có chạy Chromium headless. Deploy 87 test, `OK (skipped=4)`. Policy checker PASS (34 rules, 157 file runtime), 24 policy test OK. Compile Python, syntax JavaScript và kiểm whitespace đều exit 0.
- Dựng wheel trong bộ nhớ, đối chiếu `RECORD` và byte của `codex_auth.py` cùng ba tệp Admin với worktree. Đây là kiểm đóng gói trước khi có commit release.
- Harness hiện không phân được reviewer khác executor cho lượt sửa này khi Claude không khả dụng. `harness-verify.mjs` báo chỉ hỗ trợ project Node nên kết quả Python lấy từ các lệnh kiểm trực tiếp ở trên.

- Delta lượt sửa sau review: nx-reviewer **APPROVED** (07/12 08:4x; MINOR N1: lỗi trước khi chạm `CODEX_HOME` vẫn khoá `recovery_required`), nx-verifier **PASS** (296 test OK skipped=27, deploy 87 OK, policy PASS, sentinel 3/3 sạch). Owner chốt: demo 10h bằng Luồng A, S4 deploy sau demo.

### Cổng còn lại

- [ ] Đối chiếu lượt sửa với bản đã APPROVED trước khi merge.
- [ ] Chạy Linux và smoke 5.0 trên `gw-01`. Xác nhận unit `TasksMax=160`, helper chạy được CLI ghim dưới sandbox, thử token giả rồi mới dùng OAuth của Owner.
- [ ] Ghi kết quả tổng duyệt Luồng A và chọn Luồng B sau khi có bằng chứng smoke. Với App Server đã chạy, chờ ca hiện tại hoàn tất và ngừng nhận ca mới trước khi đổi/rollback tài khoản. Điều phối tự động giữa luồng đổi tài khoản và App Server đang chạy còn mở.

Hợp đồng BE↔FE: `status.codex = {configured, account(che), plan, verified_at, previous_available}`; kết quả thành công dùng mã có sẵn `saved_next_start`; `restart` luôn false; route `/api/secrets/codex-auth[/rollback]` dùng lại cơ chế hiện có.

## Changelog

| Version | Date | Time | Author | Description |
|---|---|---|---|---|
| v1.0.0 | 2026-12-06 | 21:40 | Claude (harness AlexChu) | Plan S4 làm gấp cho demo 07/12 |
