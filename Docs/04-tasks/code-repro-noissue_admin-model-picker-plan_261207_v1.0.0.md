# Plan: Admin chọn model Codex App Server từ danh sách duyệt

**noissue · v1.0.0 · 07/12/2026 · Owner AlexChu · Trạng thái: chờ duyệt (Route C)**
Task harness `T-261207-admin-chon-model-codex-app-server-tu-dan`. Base dự kiến: `feat/noissue_code-repro-p2` @ `5755a67` hoặc mới hơn.

## 1. Bối cảnh

- Model App Server hiện cố định ở `[code_repro.app_server] model` trong `/etc/tg-triage/listener.toml` (`0640 root:tglistener`). Muốn đổi phải sửa file trên máy rồi restart bot.
- Owner (07/12) muốn đổi model trên Admin, chọn từ **danh sách duyệt** chứ không nhập tự do. Trước mắt dùng `gpt-6.2-astra`.
- Phase 5.0 trên gw-01, dry-run ca Thẻ quà tặng kèm ảnh: astra 41 s, sol 62,8 s, cả hai `ok`, `unsupported=0`, `bad_args=0`.
- Relay `codex_app_relay` không ghim model, chỉ kiểm định dạng id. Model do client gửi trong `thread/start`.

## 2. Thiết kế (theo nx-planner, dùng lại mẫu S4)

| # | Quyết định |
|---|---|
| D1 Lưu | Setting mới do `secretd` quản: `codex-model` ở `/etc/tg-triage/secrets/codex-model`, nội dung `<id>\n`. Ghi atomic và có `.prev` để quay về. Chỉ root (`secretd`) ghi. Bot (`tglistener`) đọc ở mỗi kết nối, không cần restart. Dùng sẵn audit, notice, job, idempotency, recovery và quota của store |
| D2 Smoke trước khi lưu | `secretd` chạy tiến trình con `tg_triage.codex_model_smoke`. Tiến trình con hạ quyền xuống `codexapp` rồi chạy relay thật qua `socketpair`. Vì vậy Admin và `secretd` không cần group `tgcodex`. Gửi 1 case giả, chỉ đạt khi nhận được kết luận `code_repro/v1` hợp lệ. Câu trả lời là mã cố định. Giữ khoá ghi khoảng 70 s, `restart=False` |
| D3 Cấu hình | `[code_repro.app_server] models = [...]` (tuỳ chọn, 1–8 id theo `MODEL_RE`, không trùng). Thiếu thì mặc định là `(model,)` và bộ chọn bị khoá. `model` phải nằm trong `models`. Resolver chung là `effective_model()`. Lựa chọn thiếu, hỏng hoặc không còn trong danh sách thì quay về `model` mặc định (fail-closed) và `check-config` in WARNING. `secretd` từ chối `set`/`rollback` với id ngoài danh sách |
| D4 Quay về | "Quay về model trước" dùng `rollback` của store: kiểm danh sách, không smoke. Model mặc định của cấu hình luôn chọn được. CLI từ chối `codex-model`. Break-glass: xoá file, ca kế tiếp dùng mặc định (không có audit, ghi trong runbook) |
| D5 Dữ liệu | Không gửi thêm gì ra ngoài (cùng tài khoản, cùng đích OpenAI). `model_usage` đã ghi model của từng lượt gọi |

## 3. Stream

| Stream | File | Giờ |
|---|---|---|
| S1 config, resolver, bot | `config.py`, `codex_model.py` (mới), `repro_app_server.py`, `__main__.py` (check-config), `config/listener.example.toml` | 5 |
| S2 secretd | `secrets_store.py`, `secret_ipc.py`, `secret_rotation.py`, `secretd.py`, `codex_model_smoke.py` (mới), `secret_notices.py` | 10 |
| S3 Admin + UI | `admin.py`, `admin_static/{app.js,index.html,app.css}` (khối "Model Code Repro" trong thẻ Tài khoản Codex) | 6 + 2 mockup |
| Gộp | Business DOCS (TG-34/TG-30, inventory, fingerprint), Secret UI Engineering, kiểm trên gw-01 | 2,5 |

Thứ tự merge: S1 → S2 → S3 → gộp. Bảng tài nguyên dùng chung: tên `codex-model`, file và định dạng, `models`, `effective_model()`, khối `status.codex_model`, enum CHECKS/PUBLIC_ERRORS. Mỗi mục có đúng một stream sở hữu (chi tiết trong báo cáo planner).

## 4. Visual Gate (bắt buộc trước khi code UI)

Cần ảnh mockup "Mong muốn" ở 1200 px và 390 px, gồm các trạng thái:
- model hiện tại và nguồn của nó (mặc định cấu hình hay chọn trên Admin), lần đổi gần nhất, model trước;
- bộ chọn có đánh dấu model mặc định, ô mật khẩu, nút "Chạy thử và lưu";
- đang chạy thử;
- đã lưu, "áp dụng từ ca kế tiếp";
- chạy thử thất bại: auth, mạng, timeout, model bị từ chối;
- sai mật khẩu hoặc bị khoá;
- quay về, có bước xác nhận;
- model đã chọn không còn trong danh sách;
- chỉ có một model nên bộ chọn bị khoá;
- transport là router nên khối chỉ đọc;
- `secretd` không khả dụng.

## 5. Kiểm thử

Thêm test ở các module:
- `test_config_cli`, `test_codex_model` (mới), `test_repro_app_server`;
- `test_secrets_store`, `test_secret_rotation`, `test_secretd`, `test_codex_model_smoke` (mới), `test_secretd_linux`;
- `test_secrets_admin`, `test_admin_static`, `test_secret_notices`, `test_secrets_cli`.

Sau đó chạy full suite Windows và policy checker.

Trên gw-01:
1. Thêm `models`, chạy `check-config`.
2. Đổi sang astra trên Admin, xác nhận `verified`, có audit và notice.
3. Chạy dry-run, `model_usage` phải ghi astra.
4. Quay về, ca kế tiếp phải dùng sol.
5. Bỏ astra khỏi danh sách, phải có WARNING và quay về mặc định.
6. Thử một id có trong danh sách nhưng không hợp lệ, smoke phải thất bại và không lưu gì.

## 6. Rủi ro

- Đụng root helper, store, IPC, audit và hạ quyền, nên bắt buộc GATE 0b.
- Smoke giữ khoá ghi khoảng 70 s và tính vào quota 10 job/giờ.
- Mỗi lần smoke tốn quota ChatGPT và chạy thêm một app-server.
- Relay không tự áp danh sách; danh sách chỉ được áp ở bot và `secretd`.
- Quay về mặc định diễn ra âm thầm; dấu hiệu duy nhất là cảnh báo trên Admin và WARNING của `check-config`.
- Quay về không smoke: model đã bị khai tử sẽ lỗi ngay ở ca đầu.

## 7. Quyết định Owner (chờ)

- Q1: audit và notice có ghi id model không. Đề xuất: có.
- Q2: smoke chỉ chữ hay kèm ảnh. Đề xuất: chỉ chữ.
- Q3: "astra trước mắt" là chọn astra trên Admin (giữ mặc định cấu hình) hay đổi mặc định trong toml. Đề xuất: chọn trên Admin.
- Q4: quay về không smoke có chấp nhận được không.
- Executor, model, effort.

## Changelog

| Version | Date | Time | Author | Description |
|---|---|---|---|---|
| v1.0.0 | 2026-12-07 | 22:10 | Claude (harness AlexChu) | Plan từ nx-planner, chờ duyệt |
