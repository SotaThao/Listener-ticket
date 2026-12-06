# Plan: Nối Codex App Server vào luồng Code Repro và chạy thật để test

**noissue · v1.0.0 · 06/12/2026 · Owner AlexChu · Trạng thái: Owner đã trả lời Q1–Q5 (06/12); chờ duyệt plan và chọn executor**

## Metadata

| Mục | Giá trị |
|---|---|
| Nhánh nền | `feat/noissue_code-repro-p2` @ `86944cb` (chưa merge `main`; `main` có thêm `7a4c6ef` nhưng file catalog trùng blob `05ed79c`, merge không xung đột) |
| Đầu vào | [Bàn giao App Server](code-repro-noissue_app-server-handoff_261206_v1.0.0.md) · [Tasks P2](code-repro-noissue_tasks_261203_v1.0.0.md) · [QA P3](../03-qa/code-repro-noissue_qa_261205_v1.0.0.md) · [Engineering Doc](../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md) · [Secret UI Product](../01-product/secret-ui-noissue_product_261127_v1.0.0.md) · [Secret UI Engineering](../02-engineering/secret-ui-noissue_engineering_261127_v1.0.0.md) |
| Phân loại | GATE 0b (ghi GitHub, đổi máy production gw-01, quản lý credential) ⇒ `/dispatch` Route C, review độc lập bắt buộc. Có thay đổi UI admin ⇒ Visual Gate trước khi code S4 |
| Mục tiêu | Code Repro chạy bằng Codex App Server trên gw-01, qua ca nghiệm thu rồi **giữ chạy dài hạn** để test, tài khoản OAuth đổi được trên UI admin |

## 1. Hiện trạng code (đọc ngày 06/12 trên `86944cb`)

| Thành phần | Hiện trạng | Hệ quả |
|---|---|---|
| `codex_app_server.py` | Có `connect_app_server_chat(...)` (context manager **theo từng ca**), `_Chat` trả `RouterReply`. Không file nào import; không có test | Chưa chạy được trong daemon |
| `telegram_io._make_repro_worker` | Gắn `chat = bind_repro_chat(...)` (router `127.0.0.1:20128`) **một lần** khi tạo worker: `run_turn=partial(run_turn, chat=chat)` | Cần chỗ mở/đóng kết nối App Server cho từng ca |
| `config.CodeReproConfig.models` | Bắt buộc đúng 2 model tiền tố `ag/`/`cx/` (`assistant_models`) | Mã model gốc của App Server không qua được validator ⇒ cần trường riêng |
| `code_repro_turn.run_turn` | Trần gói `MAX_REQUEST_BYTES = 8 MiB`; không giới hạn số lượt, chỉ ép kết luận sau `stall_rounds` (6) | Lệch với adapter: gói 256 KiB, khung 384 KiB, tối đa 8 lượt, chốt ở lượt 6, cả ca 135 s, mỗi lượt ≤ 55 s |
| Ảnh trong tool result | Tool `get_image` chèn `image_url` base64 (tới 5 MiB/ảnh) vào history | Adapter dump nguyên messages thành text ⇒ một ảnh đã vượt khung 384 KiB |
| UI admin + `secretd` | Đổi key qua IPC `status/set/rollback/job_status/history`, verify trước khi lưu, giữ bản trước, audit, notice group ops. Danh sách key cố định trong `secrets_store.py` | Thêm tài khoản Codex như một key mới, tái dùng toàn bộ đường này |
| `systemd/tg-triage.service` | `User=tglistener`, `ProtectHome=yes`, `ProtectSystem=strict`, ghi được `/run/agentfleet` | Socket App Server đặt dưới `/run/agentfleet/`; App Server chạy user riêng |

### Giả thuyết nguyên nhân 3 lượt thật thất bại (chưa xác minh, kiểm ở Phase 1)

| Lượt | Hiện tượng | Giả thuyết |
|---|---|---|
| 1 | Chạm giới hạn gói | `run_turn` dựng gói theo trần 8 MiB → adapter trả `too_large` → loop chỉ thu gọn 1 lần → bỏ model → `router_failure`. Ảnh base64 góp phần |
| 2 | Hết lượt trước khi kết luận | `_MAX_TURNS`/deadline 135 s; mỗi lượt mở thread mới, gửi lại toàn bộ ngữ cảnh nên chậm |
| 3 | `invalid_contract` | Sửa hợp đồng 2 lần vẫn sai trong `run_turn`, hoặc `validate_result` lần 2 trong `ReproWorker._execute` từ chối. Hai đường cùng một mã nên log hiện tại không phân biệt |

## 2. Luồng đích

```mermaid
sequenceDiagram
    participant W as ReproWorker (tglistener)
    participant T as run_turn
    participant A as codex_app_server
    participant S as App Server (user codexapp, socket /run/agentfleet/codex-app/app.sock)
    participant G as Git/Knowledge MCP (tool chỉ đọc)
    W->>A: mở kết nối cho 1 ca (initialize, account/read)
    W->>T: run_turn(models=(app_model,), chat)
    loop tối đa max_turns
        T->>A: chat(messages ≤ cap của transport)
        A->>S: thread/start + turn/start (text + ảnh tách riêng, outputSchema)
        S-->>A: calls hoặc kết luận JSON
        A-->>T: RouterReply
        T->>G: chạy tool đã đăng ký (Listener thực thi)
    end
    T-->>W: TurnOutcome (validate_result)
    W->>W: validate lần 2, Evidence tóm tắt, cổng tạo issue như cũ
    W->>A: đóng kết nối
```

```mermaid
flowchart LR
    U[Owner trên UI admin] -->|dán auth.json + mật khẩu xác nhận| H[Admin HTTP]
    H -->|IPC set codex-auth| D[secretd root]
    D -->|verify: App Server tạm, account/read| V{Hợp lệ?}
    V -->|Có| I[Ghi CODEX_HOME của codexapp, giữ bản trước, audit, notice ops]
    V -->|Không| R[Giữ tài khoản cũ, báo lỗi cố định]
    I --> N[Ca kế tiếp mở kết nối mới dùng tài khoản mới, bot không restart]
```

Nguyên tắc giữ nguyên: Listener thực thi tool và kiểm bằng chứng; `validate_result`, cổng tạo issue, reserve-before-POST, mẫu ticket không đổi. App Server chỉ là transport.

## 3. Quyết định Owner (06/12/2026)

| # | Câu hỏi | Quyết định | Hệ quả trong plan |
|---|---|---|---|
| Q1 | Tài khoản Codex OAuth | Đã có tài khoản OAuth; **cho phép đổi thủ công sau này bằng UI admin** | Thêm S4 (UI + `secretd`). Lần cài đầu cũng đi qua UI này |
| Q2 | Model và phiên bản CLI | Chốt: ghim CLI `0.169.1`, model ghi trong config | Deploy kiểm phiên bản |
| Q3 | Ảnh Telegram | **Cho phép gửi** | S2 gửi ảnh thành input riêng, không nhét vào gói chữ; cần `model.cloud_image_consent = true` |
| Q4 | Rơi về router khi App Server lỗi | Không | Lỗi đi xử lý nội bộ như hiện nay |
| Q5 | Phạm vi ca thật | **Đưa vào test dài hạn** | Phase 5 tách: 5a nghiệm thu 1 ca, 5b giữ chạy dài hạn kèm theo dõi và điều kiện dừng |

### Đề xuất cần xác nhận ở cổng duyệt plan

| # | Điểm | Đề xuất |
|---|---|---|
| X1 | Cách đổi tài khoản trên UI | Dán nội dung `auth.json` (lấy bằng `codex login` ở máy bất kỳ) + mật khẩu xác nhận, như các key khác. Đăng nhập device-code ngay trên UI để đợt sau, vì cần job dài và chưa kiểm App Server `0.169.1` hỗ trợ headless |
| X2 | Phạm vi test dài hạn (5b) | Mọi ca đủ điều kiện Code Repro trên traffic thật của bot, ticket vào repo private đang cấu hình; board giữ nguyên trạng thái hiện tại (bật board vẫn theo TC-11 duyệt riêng); không đặt trần số issue |
| X3 | Trần ảnh mỗi lượt | Tối đa 2 ảnh mới nhất, tổng base64 ≤ 8 MiB; ảnh cũ hơn thay bằng dòng đánh dấu đã xem |

## 4. Phase 1 — Chẩn đoán và kiểm giao thức (chỉ đọc, không code sản phẩm)

- Mở DB máy thử nghiệm `mode=ro`, lấy theo `run_id` của 3 lượt cũ: `outcome`, `counters` (`model_calls`, `compactions`, `tool_calls`), `prompt_sha`, log `router role=repro`. Không trích nội dung chat/code. Đầu ra: bảng xác nhận/bác bỏ 3 giả thuyết ở §1.
- Kiểm trên App Server `0.169.1` bằng script tạm ngoài repo: (a) dạng input ảnh `turn/start` nhận được (`image` với data URL hay `localImage` với đường dẫn); (b) `account/read` có `refreshToken: true` có ghi lại `auth.json` không; (c) cấu hình tắt được tool shell có sẵn của model không. Kết quả ghi vào doc này trước khi giao S2/S4.

## 5. Phase 2 — Docs cho S4 (trước code UI)

- Cập nhật Secret UI Product Doc: mục tài khoản Codex (hiện account đang dùng ở dạng che bớt, lần verify gần nhất, lỗi gần nhất `auth`/`rate_limited`, đổi, quay về bản trước), copy và 8 trạng thái theo §6.3 hiện có.
- Ảnh/mockup "Mong muốn" cho panel tài khoản Codex ⇒ Owner duyệt (Visual Gate).
- Cập nhật Secret UI Engineering Doc: key `codex-auth`, probe verify, nơi ghi, rollback, audit.

## 6. Phase 3 — Code (4 stream, chốt interface trước khi giao)

Interface chung:
- `connect_app_server_chat(socket_path, *, workspace, model, cancel, case_timeout_s, max_turns)` → chat có `max_request_bytes` (trần phần chữ) và nhận ảnh tách riêng.
- `run_turn` lấy trần gói `getattr(chat, "max_request_bytes", MAX_REQUEST_BYTES)`; router không có thuộc tính này nên giữ 8 MiB.
- Key mới `codex-auth`; `secretd` là bên duy nhất ghi `CODEX_HOME`.

### S1 — Cấu hình và nối vào worker

| File | Việc |
|---|---|
| `config.py` | `code_repro.transport = "router" \| "app_server"` (mặc định `router`). Bảng `[code_repro.app_server]`: `socket` (tuyệt đối), `workspace` (tuyệt đối, thư mục rỗng chỉ đọc), `model` (không rỗng), `case_timeout_s`, `max_turns`, `max_images`. Từ chối khóa lạ; `transport=app_server` trên máy không có `AF_UNIX` bị từ chối khi `check-config` |
| MỚI `repro_app_server.py` | `bind_app_server_turn(config, store)` trả hàm cùng chữ ký `run_turn` của worker: mở kết nối theo ca, gọi `run_turn(models=(model,), chat=...)`, đóng kết nối. Lỗi khi kết nối (`auth`, `transient`, `invalid_endpoint`) → `TurnOutcome("router_failure", ...)`, không ném ra worker. Ghi `store.record_model_usage(..., "app_server", model, "repro", outcome, latency_ms=...)` |
| `telegram_io.py` | `_make_repro_worker` chọn `run_turn` theo `transport`; đường router giữ nguyên |
| `__main__.py` / `check-config` | In `transport`, đường socket, socket có tồn tại không. Không in token |

### S2 — Gia cố adapter và vòng lặp

| File | Việc |
|---|---|
| `codex_app_server.py` | Tách phần `image_url` khỏi messages: chữ đi trong gói text, ảnh đi thành input riêng của `turn/start` theo dạng Phase 1 xác nhận, trần theo X3. Nâng giới hạn khung cho phần ảnh, giữ trần phần chữ. `max_request_bytes` = trần chữ trừ lời dẫn. Nhận `case_timeout_s`, `max_turns` từ config; `_FINALIZE_AT = max_turns - 2`. Item loại khác (lệnh shell, sửa file) → `RouterError("unsupported")` kèm log loại item, không log nội dung |
| `code_repro_turn.py` | Dùng trần theo transport. Khi `validate_result` lỗi, log mã con (`missing_questions`, `unproven_conclusion`…) để phân biệt nguyên nhân `invalid_contract`. Không đổi hành vi router |

### S3 — Vận hành gw-01

| File | Việc |
|---|---|
| MỚI `systemd/tg-triage-codex-app.socket` | `ListenStream=/run/agentfleet/codex-app/app.sock`, `Accept=yes`, `SocketGroup=tglistener`, `SocketMode=0660` |
| MỚI `systemd/tg-triage-codex-app@.service` | `StandardInput=socket`, `StandardOutput=socket` (không cần relay), `User=codexapp`, `ExecStart=<codex> app-server`, `Environment=CODEX_HOME=/var/lib/tg-triage-codex`, `WorkingDirectory` = thư mục rỗng chỉ đọc, `ProtectSystem=strict`, chỉ ghi `CODEX_HOME` (token tự làm mới) |
| `systemd/agentfleet-tmpfiles.conf` | Thư mục socket, workspace rỗng, `CODEX_HOME` `0700 codexapp` |
| `systemd/tg-triage-secretd.service` | Thêm `/var/lib/tg-triage-codex` vào `ReadWritePaths` |
| `deploy/agentfleet_deploy.py`, `deploy/README.md` | Cài/gỡ 2 unit mới, tạo user `codexapp`, kiểm phiên bản CLI `0.169.1`, rollback = `transport=router` hoặc `code_repro.enabled=false` rồi restart |
| MỚI `scripts/app-server-smoke.py` | Kết nối socket, chạy 1 ca fixture có 1 ảnh với tool giả, in `outcome` và counters; không đụng GitHub |
| MỚI `scripts/repro-report.py` | Đọc DB `mode=ro`, in theo ngày: số ca theo `outcome`, tỉ lệ `need_info`/`matched`, p50/p95 thời gian ca, số `rate_limited`/`auth`, số issue tạo. Không in nội dung |

### S4 — Tài khoản Codex trên UI admin (sau khi Phase 2 được duyệt)

| File | Việc |
|---|---|
| `secrets_store.py` | Key `codex-auth` (JSON, giới hạn kích thước, bản trước), không gắn với restart bot |
| `secret_verify.py` | Probe: chạy App Server tạm dưới `codexapp` với `CODEX_HOME` tạm chứa bản mới, `initialize` + `account/read`; không gửi nội dung chat. Trả loại tài khoản và email đã che |
| `secret_rotation.py` / `secretd.py` | Ghi atomic vào `CODEX_HOME/auth.json` (`0600 codexapp`). "Bản trước" = snapshot `auth.json` **đang chạy** lúc đổi (đã được làm mới), không phải bản dán lần trước. Audit + notice ops như key khác |
| `admin.py`, `admin_static/` | Panel tài khoản Codex theo mockup đã duyệt; trạng thái lấy từ `status` của `secretd` và lỗi gần nhất từ `model_usage` (`auth`/`rate_limited`) |

### Test (mỗi stream tự kèm)

- MỚI `tests/test_codex_app_server.py`: App Server giả qua `socket.socketpair`, chạy trên Linux (Windows bỏ qua vì thiếu `AF_UNIX`). Phủ: auth lỗi; lượt gọi tool → `ToolCall`; chốt kết luận ở lượt `max_turns - 2`; sai schema → `schema`; server gửi request ngược → `unsupported`; item lệnh shell → `unsupported`; quá trần chữ → `too_large`; ảnh tách đúng input, quá trần ảnh thì giữ ảnh mới nhất; hết giờ/huỷ.
- `test_code_repro_worker.py`: ca đi trọn `ReproWorker` qua App Server giả → `TerminalRun ok` có Evidence; lỗi kết nối → xử lý nội bộ; đường router không đổi.
- `test_config.py`: khóa mới, giá trị sai, mặc định `router`.
- Secret: set/rollback/verify `codex-auth` với probe giả; quyền file; snapshot bản đang chạy; audit không chứa token.
- Admin: API trả trạng thái đã che; CSRF/Origin như key khác; chụp ảnh panel thật (headless) so với mockup.
- Unit systemd: mẫu kiểm như `test_code_sync.py`.
- Full suite trên Linux (gw-01 hoặc WSL), `check-telegram-triage-policy.py` (cập nhật hash `runtime_inventory`/TG-34 nếu đổi), `test_telegram_triage_policy.py`.

## 7. Phase 4 — Verify và review

- `nx-verifier` chạy lại test/diff, đối chiếu scope.
- GATE 0b: `nx-reviewer` (khác executor) soát: token Codex chỉ `codexapp` và `secretd` đọc được, Listener không đọc được; ranh giới tool chỉ đọc; App Server không tự đọc code; provenance Evidence; ảnh đi đúng đồng ý cloud; rollback.
- Merge `main` vào nhánh nền (không xung đột catalog) trước khi mở PR.

## 8. Phase 5 — Chạy trên gw-01

### 5.0 Chạy thử, chưa ghi GitHub

1. Operator cài CLI đã ghim, tạo user `codexapp`, bật socket unit.
2. Nạp tài khoản OAuth lần đầu **qua UI admin** (S4) → verify qua, audit có dòng.
3. `scripts/app-server-smoke.py` → `outcome` hợp lệ, ảnh fixture được nhận.
4. Dry-run một ca cũ có ảnh trên bản sao DB (kiểu TC-05) với `transport=app_server`: Evidence render được, `validate_result` qua, không có issue. Ghi thời gian, số lượt để chỉnh `case_timeout_s`/`max_turns`/`max_images`.

### 5a Nghiệm thu (cần Owner GO trong phiên)

1. Phiếu preflight mới cho release + config (P1–P13), Owner ký GO.
2. Đổi config gw-01 sang `transport=app_server`, restart, đọc lại PID và fingerprint.
3. Gửi **một** tin Telegram mới có ảnh trong nguồn QA đã duyệt.
4. Trước khi ghi, xác nhận: nguồn đúng, log có lượt App Server, `mode=mcp`, hợp đồng Evidence, đích repo private, mẫu Bug.
5. Đọc lại issue: body/comment không có trích đoạn code, biên nhận SHA khớp, lưu biên nhận.
6. Thử đổi tài khoản trên UI rồi quay về bản trước một lần; ca kế tiếp chạy được.

### 5b Test dài hạn

- Giữ `transport=app_server` theo phạm vi X2; gộp với P5 "Đo 2 tuần" của Master Doc.
- Mỗi ngày chạy `scripts/repro-report.py`, ghi số liệu vào QA Doc; dev chấm Evidence theo P5.
- Dừng (`code_repro.enabled=false` hoặc `transport=router`, báo Owner) khi: lỗi `auth` liên tiếp (tài khoản hết hạn ⇒ đổi trên UI), `rate_limited` kéo dài làm ca tồn đọng, issue sai đích/trùng, Evidence lộ trích đoạn code hoặc secret, hoặc H1–H7 của preflight.

## 9. Định nghĩa xong

- [x] Q1–Q5 có quyết định Owner (06/12/2026)
- [ ] X1–X3 được xác nhận ở cổng duyệt plan
- [ ] Phase 1: bảng nguyên nhân 3 lượt cũ + kết quả kiểm giao thức (ảnh, refresh token, tắt tool shell)
- [ ] Phase 2: Product/Engineering Secret UI cập nhật, mockup được duyệt
- [ ] S1–S4 merge vào nhánh tích hợp; full suite Linux PASS (dán output); policy checker PASS
- [ ] `nx-verifier` PASS, `nx-reviewer` APPROVED
- [ ] 5.0: nạp tài khoản qua UI, smoke + dry-run có ảnh PASS trên gw-01, có số đo thời gian
- [ ] 5a: 1 issue thật đúng tiêu chí, đọc lại và biên nhận lưu; đổi/quay về tài khoản trên UI chạy được
- [ ] 5b: chạy dài hạn, báo cáo ngày đầu tiên ghi vào QA Doc; hoặc **BLOCKED** kèm bằng chứng

## 10. Rủi ro

| Rủi ro | Giảm thiểu |
|---|---|
| Giao thức App Server còn thử nghiệm (`experimentalApi`) | Ghim CLI `0.169.1`; deploy kiểm phiên bản; test dựng theo đúng bản này |
| Model tự dùng tool có sẵn (shell) làm hỏng lượt | Workspace rỗng chỉ đọc; tắt tool nếu Phase 1 xác nhận được; adapter dừng có mã rõ; đếm số lần ở 5.0 |
| Mỗi lượt mở thread mới, gửi lại toàn bộ ngữ cảnh và ảnh ⇒ chậm, tốn quota | Trần ảnh X3; số đo 5.0; chỉnh `max_turns`/`case_timeout_s`; tái dùng thread là việc sau nếu số đo không đạt |
| Refresh token xoay vòng: bản `auth.json` cũ có thể hết hiệu lực | "Bản trước" là snapshot bản đang chạy lúc đổi; quay về mà verify lỗi thì giữ tài khoản hiện tại và báo phải đăng nhập lại |
| Token OAuth tài khoản người trên máy chủ | User `codexapp`, `CODEX_HOME` 0700, chỉ `secretd` và App Server chạm; audit không chứa token |
| Quota tài khoản cạn khi chạy dài hạn | `repro-report.py` theo dõi `rate_limited`; điều kiện dừng 5b; đổi tài khoản trên UI |
| Sửa `run_turn` chạm đường router | Trần lấy theo thuộc tính transport; test hồi quy router |
| Windows không có `AF_UNIX` | Test App Server chỉ chạy trên Linux; ghi rõ khi báo kết quả |
| Code Nexora và ảnh Telegram gửi tới OpenAI qua tài khoản ChatGPT | Đối chiếu `cloud_consent`, `cloud_image_consent` và O11 trước 5a |

## 11. Ước lượng

Phase 1 ~0,5 ngày · Phase 2 ~0,5 ngày (chưa tính chờ duyệt mockup) · S1 ~0,5 · S2 ~1 · S3 ~0,5 · S4 ~1–1,5 · verify/review ~0,5–1 · 5.0–5a ~0,5 ngày. Tổng ~5–6 ngày công AI, chưa tính thời gian chờ Owner/operator.

## Dispatch log

Task harness: `D:\Listener\Listener-ticket\.agent-tasks\T-261206-code-repro-noi-codex-app-server-vao-code.md`. Hợp đồng dùng chung giữa các stream: §1–§8 trong spec controller (chép lại vào doc này khi đợt 1 merge).

| Khi | Việc | Executor · model · effort | Branch (base) | Worktree | Trạng thái |
|---|---|---|---|---|---|
| 2026-12-06 | Cổng duyệt Route C: Owner chọn executor `nx-executor` (Sonnet 5.5) · high; verifier `nx-verifier` xhigh; reviewer GATE 0b `nx-reviewer` xhigh; đi tiếp bằng số liệu matrix cũ (Codex 03/11, Claude 14/10) | — | `feat/noissue_code-repro-app-server` (`feat/noissue_code-repro-p2` @ `86944cb`) | `C:\Users\AD\orca\workspaces\Listener-ticket\MCP-1` (nhánh tích hợp) | Đã duyệt |
| 2026-12-06 | S1 config + nối worker | nx-executor · Sonnet 5.5 · high | `…--s1` | `D:\Listener\Listener-ticket-appserver-s1` | ✅ nx-verifier PASS (97 test OK; 7 MINOR) |
| 2026-12-06 | S2 adapter + ảnh + trần vòng lặp + kiểm giao thức 0.169.1 | nx-executor · Sonnet 5.5 · high | `…--s2` | `D:\Listener\Listener-ticket-appserver-s2` | ✅ nx-verifier PASS (61 OK, 1 skip AF_UNIX; 1 MAJOR tool có sẵn, 6 MINOR) |
| 2026-12-06 | S3 systemd + deploy + script smoke/report | nx-executor · Sonnet 5.5 · high | `…--s3` | `D:\Listener\Listener-ticket-appserver-s3` | ✅ nx-verifier PASS có điều kiện (1 MAJOR report thiếu tỉ lệ conclusion; F3/F4 xem ở 5.0) |
| 2026-12-06 | Gộp S2→S1→S3 vào nhánh tích hợp (chép file, chưa commit; 3 cụm file rời nhau, kiểm chéo chữ ký `connect` + mặc định socket/workspace khớp) | controller | `feat/noissue_code-repro-app-server` | `MCP-1` | ✅ Đã gộp, full suite đang chạy |
| 2026-12-06 | Owner quyết: `thread/start` tắt hết tool có sẵn (`shell_tool`, `view_image`, `goals`, `multi_agent`, `web_search`) | — | — | — | Đã chốt |
| 2026-12-06 | Lượt sửa finding (16 mục: tool có sẵn, khung gửi, trần nhận, deadline gửi, `_limits`, lỗi socket, log, test bổ sung, report conclusion, `RuntimeMaxSec`, README, build_wheel, hash policy) | nx-executor · Sonnet 5.5 · high | `…--fix` | `D:\Listener\Listener-ticket-appserver-fix` | ✅ Executor xong 16/16; đã chép về `MCP-1` |
| 2026-12-06 | Cổng máy trên `MCP-1` (bản gộp + lượt sửa) | controller | `feat/noissue_code-repro-app-server` | `MCP-1` | ✅ Full suite `Ran 3198`, `FAILED (errors=1, skipped=41)` — tập test fail trùng baseline (chỉ `test_process_lock.test_abnormal_exit_releases_lock`), 0 regression; policy checker `PASS` (34 rules, 155 runtime files) |
| 2026-12-06 | `nx-verifier` lượt sửa 1 | nx-verifier · xhigh | — | `…-fix` | ✅ PASS sau khi nối lại (bị ngắt 1 lần do quota): 16/16 mục có test, mutation kill từng mục; 0 BLOCKER/MAJOR, 3 MINOR |
| 2026-12-06 | `nx-reviewer` GATE 0b toàn bộ | nx-reviewer · xhigh | — | `MCP-1` | 🟠 CHANGES_NEEDED — B1: ai vào được socket (bot, admin web, code-sync cùng group `tglistener`) bật lại được shell vì tắt tool nằm phía client ⇒ đọc được `auth.json`; M1: `/run/agentfleet` group-writable ⇒ socket giả; M2: tắt tool mới kiểm với provider giả, còn `request_user_input`; 7 MINOR |
| 2026-12-06 | Owner quyết B1: group riêng `tgcodex` (chỉ bot) + relay `codex_app_relay` chạy dưới `codexapp` ép cấu hình thread/turn phía server; socket chuyển `/run/tg-triage-codex-app/` (root sở hữu) | — | — | — | Đã chốt |
| 2026-12-06 | Lượt sửa 2: B1 relay + group, M1 socket + kiểm peer, M2, m1–m7, 2 MINOR verifier, Business DOCS TG-30/TG-34 nơi nhận dữ liệu | nx-executor · Sonnet 5.5 · high | `…--fix` | `D:\Listener\Listener-ticket-appserver-fix` | ✅ Xong; đã chép về `MCP-1` |
| 2026-12-06 | Cổng máy sau lượt 2 trên `MCP-1` | controller | — | `MCP-1` | ✅ Full suite `Ran 3274`, `FAILED (errors=1, skipped=41)`, tập fail trùng baseline; policy `PASS` (34 rules, 156 runtime files) |
| 2026-12-06 | `nx-verifier` lượt 2 | nx-verifier · xhigh | — | `…-fix` | ✅ PASS; fuzz relay 60.000 dòng: 0 field/method lạ tới process con; MINOR F1 (=N1), F2 kiểm quyền venv relay, F3 test reset hàng đợi yếu, F4/F5 test |
| 2026-12-06 | `nx-reviewer` GATE 0b lần 2 | nx-reviewer · xhigh | — | `MCP-1` | ✅ APPROVED — B1, M1 đóng; M2 còn chứng minh ở 5.0 với tài khoản/model thật; N1 (MAJOR) group `tgcodex` trong unit bot làm bot không khởi động khi thiếu group; N2–N4 MINOR. Rủi ro còn lại Owner cần biết: bot bị chiếm ⇒ gửi được nội dung tuỳ ý dưới tài khoản ChatGPT của Owner (không lấy được token) |
| 2026-12-06 | Lượt sửa 3: N1 drop-in `tg-triage.service.d/codex-app.conf`, N2 Business DOCS đủ dữ liệu gửi đi, N3 cận dưới `case_timeout_s` > 110, N4 regex model dùng chung, + F2–F5, F8 của verifier | nx-executor · Sonnet 5.5 · high | `…--fix3` | `D:\Listener\Listener-ticket-appserver-fix3` | ✅ nx-verifier PASS; nx-reviewer APPROVED delta (N2-a MINOR) |
| 2026-12-06 | Lượt sửa 4 (cuối): N2-a câu che dữ liệu, `codex-app disable` làm đủ bước dù lỗi, kiểm toàn vẹn venv relay mở rộng, test ghi nguyên tử + hằng smoke | nx-executor · Sonnet 5.5 · high | `…--fix3` | `…-fix3` | ✅ nx-verifier PASS (0 BLOCKER/MAJOR) |
| 2026-12-06 | Cổng máy cuối trên `MCP-1` (trạng thái bàn giao) | controller | `feat/noissue_code-repro-app-server` | `MCP-1` | ✅ Full suite `Ran 3283`, `FAILED (errors=1, skipped=41)` — tập fail trùng baseline; deploy `Ran 87 OK (skipped=4)`; report `Ran 14 OK`; test policy `Ran 24 OK`; checker `PASS` (34/156). Chưa commit — chờ Owner |

### Việc còn lại sau đợt 1

| # | Việc | Ai | Ghi chú |
|---|---|---|---|
| 1 | Commit + PR nhánh `feat/noissue_code-repro-app-server` về `feat/noissue_code-repro-p2` (nhánh đó còn phải merge `main`, catalog trùng blob) | Owner | Agent không commit |
| 2 | Quyết: Code Repro (cả router lẫn app_server) có buộc `model.cloud_consent` cho phần chữ không — hiện chỉ ảnh bị gác (`telegram_io.py:934`); TG-30 đã ghi hiện trạng | Owner | Lỗ có sẵn, không do đợt này |
| 3 | Biết rủi ro còn lại: bot bị chiếm ⇒ gửi được nội dung tuỳ ý dưới tài khoản ChatGPT của Owner (không lấy được token) | Owner | Từ review GATE 0b |
| 4 | Phase 1 phần DB: đọc biên nhận 3 lượt thật cũ (`mode=ro`) | Operator gw-01 | Máy điều phối không có SSH |
| 5 | Đợt 2: cập nhật Secret UI Product/Engineering Doc + mockup panel tài khoản Codex (Visual Gate bậc 2, HAS_CODE=true) → Owner duyệt → S4 | Claude điều phối | `secretd` thiếu `CAP_DAC_OVERRIDE` ⇒ ghi `CODEX_HOME` phải setuid sang `codexapp` |
| 6 | 5.0 trên gw-01: tạo user `codexapp` + group `tgcodex`, cài CLI 0.169.1 ghim, tmpfiles, `codex-app check/enable`, restart bot, nạp OAuth (cần S4), smoke, đếm `unsupported` = 0 với tài khoản/model thật, ghi tool list thật | Operator | `deploy/README.md` mục Owner setup for Codex App Server |
| 7 | MINOR gia cố còn để lại: `check_codex_app_relay` chưa kiểm `pyvenv.cfg`, `sitecustomize.py`, thư mục trên `.venv`; test glob `*.pth`; refresh token xoay vòng khi 2 instance chồng (`MaxConnections=2`); `ephemeral` có để lại nội dung trong `CODEX_HOME` không (kiểm ở 5.0) | Đợt sau | Venv đã là điểm tin cậy của driver root |

Kết quả kiểm giao thức App Server 0.169.1 (S2, Phase 1 phần giao thức): ảnh gửi bằng `{"type":"image","url":"data:..."}` (đã chạy thật với provider giả); `account/read` + `refreshToken:true` ghi `CODEX_HOME/auth.json` (đọc source, chưa chạy thật); `thread/start.config.features.shell_tool=false` bỏ `exec_command`/`write_stdin` (đã chạy thật). Baseline Windows nhánh nền `86944cb`: `Ran 3098`, `FAILED (errors=1, skipped=40)` — lỗi có sẵn `test_process_lock.test_abnormal_exit_releases_lock`. Policy checker đã FAIL sẵn ở `86944cb` (commit bàn giao không cập nhật hash).
| — | Đợt 2: Phase 2 docs + mockup S4 (Visual Gate bậc 2) → S4 | chưa giao | — | — | Chờ đợt 1 merge |

Môi trường test trên máy điều phối (Windows, không WSL): venv tạm có `telethon`, `agentfleet_common` lấy từ clone nông AgentBuilder; Python Windows không có `AF_UNIX` nên test kết nối socket thật chỉ chạy được trên Linux (gw-01). Máy điều phối không có SSH tới gw-01 ⇒ Phase 1 (đọc DB 3 lượt cũ) và Phase 5 do operator chạy.

## Changelog

| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---|---|---|---|---|---|---|
| v1.0.0 | 2026-12-06 | 16:10 | Claude (harness AlexChu) | Ghi quyết định Owner Q1–Q5; thêm S4 đổi tài khoản Codex trên UI admin, Phase 2 docs + Visual Gate, gửi ảnh qua App Server, Phase 5 tách nghiệm thu và test dài hạn, đề xuất X1–X3 | — | Draft |
| v1.0.0 | 2026-12-06 | 15:30 | Claude (harness AlexChu) | Tạo plan nối App Server vào Code Repro và chạy thật | — | Draft |
