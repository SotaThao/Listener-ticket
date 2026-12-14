# Tasks: P2 tái hiện bug/task bằng source code Nexora

**noissue · v1.0.0 · 03/12/2026 · Owner AlexChu · Trạng thái: bản nháp từ `nx-planner`, chờ Owner duyệt trước khi giao executor**

## Metadata
- **Master Doc**: [code-repro-noissue_master_261202_v1.0.0.md](../00-master/code-repro-noissue_master_261202_v1.0.0.md)
- **Product Doc**: [code-repro-noissue_product_261202_v1.0.0.md](../01-product/code-repro-noissue_product_261202_v1.0.0.md)
- **Engineering Doc**: [code-repro-noissue_engineering_261202_v1.0.0.md](../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md) (review vòng 3 APPROVED; §10 checklist M1–M10)
- **QA Doc**: chưa tạo (cần trước P3)
- **Nhánh tích hợp**: `feat/noissue_code-repro-p2` từ `main` `90a33a3`. Mọi stream merge vào nhánh này, không vào `main`, cho tới khi W2-F làm policy checker xanh.
- **Task file**: `.agent-tasks/T-261203-p2-code-repro-tai-hien-bug-task-bang-sou.md` (route C, `/dispatch`, GATE 0b)
- **Nguồn kế hoạch**: `nx-planner` 03/12/2026, đối chiếu code tại `90a33a3`. Kế hoạch do Claude ghi lại, không sửa nội dung kỹ thuật.

## Phase 0: Điều kiện trước khi code

| # | Việc | Trạng thái |
|---|---|---|
| 0.1 | Owner duyệt tài liệu này | ✅ 03/12/2026 |
| 0.2 | Owner chốt Q1–Q4 (§Câu hỏi mở) trước đợt 1 | ✅ 03/12/2026: theo đề xuất |
| 0.3 | Owner chọn `executor · model · effort` cho từng stream đợt 1 | ✅ 03/12/2026: Codex `gpt-6.2-sol` · `max` cho cả S1, S2, S3. Quota: cả ba pool còn nhiều. Hồ sơ năng lực model quá hạn (Codex 03/11, Gemini 13/11), Owner chọn đi tiếp bằng số cũ |
| 0.4 | Xác minh Git trên gw-01 ≥ 2.53 (`safe.directory` ở scope dòng lệnh) | ✅ 02/12/2026: `git version 2.53.0` |
| 0.5 | Xác minh `startechai` đọc được `/opt/agentfleet/listener/.venv` (unit sync chạy code từ venv này) | ✅ 03/12/2026 |

## Năm phát hiện từ code làm đổi cách chia

1. **Policy checker đỏ suốt từ đợt 1 tới W2-F.** `scripts/check-telegram-triage-policy.py` hash mọi `listener/src/tg_triage/*.py`, `listener/prompts/*.md`, `listener/templates/**/*.md`. Thêm hay sửa file ở đó là checker báo `REVIEW_REQUIRED`. Chỉ W2-F sửa trace/inventory. Trong lúc làm, chỉ chấp nhận đúng hai lỗi `REVIEW_REQUIRED runtime inventory changed` / `runtime hash mismatch`; lỗi loại khác là chặn.
2. **`tests/test_assistant_pack_runtime.py:186-189`** assert thư mục `share/tg-triage/assistant/` của wheel có đúng 3 file. Stream đóng gói `nexora-modules.json` phải sửa luôn test này.
3. **`ticket_templates.validate` từ chối file `.md` lạ.** `evidence.md`, `evidence-update.md`, entry trong `CATALOG` và dòng data-files trong `pyproject.toml` (bị `test_packaging.py` cưỡng chế) phải nằm cùng một stream, cùng một commit.
4. **Không dùng lại `secret_ipc.request`**: hàm này đòi peer UID 0 và frame 16 KiB. Sync tự viết frame 4 KiB. Không sửa `secret_ipc.py`/`secretd.py`.
5. **Wrapper argv/env git (D4) dùng chung cho sync fetch (D5) và tool đọc** nên khai báo đúng một nơi (`code_tools.py`). S1 phụ thuộc bước S2-a.

## Các đợt

| Đợt | Nội dung | Chạy |
|---|---|---|
| **1** | S1 service sync · S2 bộ đọc code, che secret, danh mục, Evidence · S3 client GitHub Projects | **1a:** S2 ‖ S3. **1b:** S1 sau khi S2 đã verify và Owner commit vào nhánh tích hợp (S1 import `run_git`/`hardened_env`/`base_git_args`/`GitTarget` của S2, mà agent không tự commit được nên S1 không thể bắt đầu từ S2-a riêng) |
| **2** | Schema, state machine, runtime: một stream, 6 bước tuần tự W2-A → W2-F, mỗi bước một commit và một lượt review GATE 0b riêng | Tuần tự (NO-GO "Migration — tuần tự" của `/dispatch`) |
| **3** | Cổng trên gw-01 và P3 | Operator/verifier, không phải stream code |

Thứ tự merge nội bộ S2: **S2-a** `code_redact.py` + phần nền `code_tools.py` (`GitTarget`, `hardened_env`, `base_git_args`, `run_git`) → **S2-b** phần còn lại của `code_tools` → **S2-c** `code_catalog` + JSON + pyproject → **S2-d** `evidence_format` + templates.

## Phase 1: Đợt 1

### Streams

| # | Cụm file | Do NOT touch | Phụ thuộc |
|---|---|---|---|
| S1 | MỚI `listener/src/tg_triage/code_sync_status.py`, `code_sync_service.py`, `systemd/tg-triage-code-sync.service`, `systemd/tg-triage-code-sync.timer`, `listener/tests/test_code_sync.py`, `listener/tests/test_code_sync_linux.py` · SỬA `deploy/agentfleet_deploy.py`, `deploy/README.md`, test deploy | Cụm S2, S3 · `secret_ipc.py`, `secretd.py`, `systemd/tg-triage.service`, `config.py`, `__main__.py`, `pyproject.toml`, Business DOCS, checker | Import `run_git/hardened_env/base_git_args/GitTarget` từ S2-a |
| S2 | MỚI `code_redact.py`, `code_tools.py`, `code_catalog.py`, `evidence_format.py`, `listener/assistant/nexora-modules.json` (copy nguyên byte từ `Docs/02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.json`), `listener/templates/github-ticket/evidence.md`, `evidence-update.md`, test mới · SỬA `ticket_templates.py` (chỉ thêm 2 entry `CATALOG`), `listener/pyproject.toml` (2 dòng data-files), `tests/test_ticket_templates.py`, `tests/test_assistant_pack_runtime.py` | Cụm S1, S3 · `issue_format.py` (chỉ import `sanitize/redact/line_safe`), `config.py`, `group-replies.md`, mọi `rules_*`/`pipeline`/`store`, checker, Business DOCS | Không |
| S3 | MỚI `github_projects.py`, `tests/test_github_projects.py` · SỬA `github_issues.py` (chỉ thêm method), `tests/test_github_issues.py` | Cụm S1, S2 · `secret_verify.py`, `secrets_store.py`, `secret_ipc.py`, method hiện có của `GitHubIssues` | Không |

### Tài nguyên chia sẻ ở runtime (chốt trước khi giao)

Câu bắt buộc trong prompt từng stream: *"Shape/chữ ký tại `<X>` do file `<Y>` sở hữu — import từ đó, KHÔNG tự khai báo lại. Cần thêm field thì DỪNG và báo."*

| Tài nguyên | File sở hữu | Shape/giá trị đã chốt | Ai đọc |
|---|---|---|---|
| Target / allowlist | `code_tools.py` | `TARGETS=("be","fe_webapp","fe_app")`; `GITHUB_REPOS={"be":"vlink-group/vlink-nexora","fe_webapp":"vlink-group/vlink-nexora-fe","fe_app":"vlink-group/vlink-nexora-fe"}`; `ALLOWED_REFS={"be":"refs/remotes/origin/master","fe_webapp":"refs/remotes/origin/master","fe_app":"refs/remotes/origin/app-master"}`; `@dataclass(frozen) GitTarget(name, path, github, ref)` | S1, S2, W2-A, W2-D |
| Git hardening (D4) | `code_tools.py` (S2-a) | `hardened_env(*, home)->dict`; `base_git_args(git, clone)->list` (gồm `--no-pager --no-optional-locks -c core.fsmonitor=false -c core.hooksPath=/dev/null -c safe.directory=<clone>`); `run_git(argv, *, cwd, env, timeout_s, stdout_cap=8MiB, stderr_cap=16KiB, stdin=None, cancel=None)->GitOutput(returncode, stdout, stderr_code)`; `ToolError(code)` | S1, S2, W2-D |
| Mã lỗi tool | `code_tools.py` | `bad_args, denied, out_of_scope, not_found, not_text, too_large, timeout, truncated, cancelled, git_failed, sha_missing, redact_failed` | W2-D |
| Pin SHA | `code_tools.py` | `pin_targets(readers, reported)->dict[str, Pin(target, sha40, ref, stale)]`; SHA `None` ⇒ last-good + `stale=True` | W2-D |
| Tool §4.4 | `code_tools.py` | `CaseTools(readers, pins, catalog, *, cancel=None)`: `.schemas()`, `.call(name,args)->{"tool","ok","untrusted_data"}` / `{"tool","ok":False,"error"}`, `.signature(name,args)`, `.ledger.proven(target,path,line)`, `.files_read`, `.lines_read`. Tool: `find_modules, get_module, search_code, read_file, list_dir, file_history`. `get_messages/get_image/get_ticket` thuộc W2-D | W2-D, `evidence_format` |
| Deny path + mẫu secret | `code_redact.py` | `REDACTED="[ĐÃ CHE]"`; `DENY_PATTERNS` (đúng Engineering Doc §5); `PathMatcher`; `is_denied(path)`; `redact_code(text)` (che secret + email, không che SĐT); `redact_text(text)`; `contains_secret(text)`; `POLICY_DIGEST`; `RedactError` | S2, W2, P3 scan |
| Danh mục | `code_catalog.py` + `listener/assistant/nexora-modules.json` | `load(path=None, *, expected_sha256="", live)->Catalog(source, sha256, commits)`; `.prefilter(text,*,platform,limit=10)`; `.expand_links(selected)`; `.scope_paths(target, ids)`; `normalize_vi(text)`; `CatalogError` | S2, W2-D, W2-A |
| Contract/render Evidence | `evidence_format.py` | `CONTRACT="code_repro/v1"`; hằng `MAX_EXCERPTS=3, MAX_EXCERPT_LINES=15, MAX_TEXT=600, MAX_FLOW=8, MAX_QUESTIONS=5, EVIDENCE_MAX_BYTES=16384, BODY_MAX_CHARS=65536`; `validate_result`, `ReproResult`, `render_evidence`, `render_update`, `compose_body`, `compute_delta`, `status_target`, `code_link`, `evidence_marker(run_id)`, `update_marker(job_id)`, `EvidenceTooLarge` | W2-B, W2-E |
| Template | `ticket_templates.CATALOG` | Thêm `evidence.md`, `evidence-update.md`; không nằm trong `NUMBERED` | S2 |
| File trạng thái sync (O12, thay IPC socket) | `code_sync_service.py` (ghi) | `/var/lib/tg-triage-code-sync/status.json`, `startechai:tglistener` 0640, thư mục 0750; ghi nguyên tử (temp cùng thư mục + fsync + replace + fsync thư mục); shape `{"v":1,"started_at","finished_at","repos":{"<github>":{"code","refs"?}}}`, `refs` chỉ có khi `code=ok`; không chứa path/stderr/token; exit 0 khi đã chạy (kể cả lỗi từng repo), exit 2 khi lỗi cấu hình cố định; deadline chung 240 giây | S1, W2-D |
| API đọc trạng thái sync | `code_sync_status.py` | `DEFAULT_STATUS="/var/lib/tg-triage-code-sync/status.json"`, `MAX_STATUS_BYTES=4096`, `SYNC_CODES={ok,auth,timeout,invalid_repo,fetch_failed}`; `read_sync_status(path=DEFAULT_STATUS)->SyncStatus(started_at, finished_at, repos: dict[github, RepoSync(github, code, refs)])`; `SyncStatusError.code ∈ {missing, unreadable, invalid}`. Không còn `code_sync_client.py`/`SyncCall`/`busy` | W2-D |
| Unit + timer sync | `systemd/tg-triage-code-sync.service` + `.timer` | Service: `Type=oneshot`, `User=startechai`, `Group=tglistener`, `StateDirectory=tg-triage-code-sync`, `StateDirectoryMode=0750`, `UMask=0027`, `ExecStart=… -I -B -m tg_triage.code_sync_service`, `InaccessiblePaths=` theo O13, `ReadWritePaths` chỉ `.git/{objects,refs,logs,packed-refs}`. Timer: `OnCalendar=*-*-* 00/8:00:00`, `Persistent=true`, `RandomizedDelaySec=10min`, `AccuracySec=1min`. Deploy cài nhưng không enable (Q3) | S1, deploy |
| GitHub Projects | `github_projects.py` | `BoardRef`, `GitHubProjects(token, *, opener=None, timeout=15)`: `.resolve_board`, `.locate_item`, `.add_item`, `.set_status`, `.read_item`; `ProjectsError(code ∈ {forbidden, not_found, invalid, rate_limited, transport, ambiguous}, proven_not_written)` | W2-E |
| Đọc lại issue/comment | `github_issues.py` (chỉ thêm) | `issue_node(number)->str`, `list_comments(number, *, max_pages)`, `get_comment(comment_id)` | W2-B, W2-E |
| `[code_repro]` TOML + dataclass | `config.py` (W2-A) | Đúng Engineering Doc §4.2; đợt 1 không đọc config, nhận tham số tường minh | W2 |
| Bảng/cột SQLite | `rules_creation_store.py`, `code_repro_store.py` (W2-A) | Đúng Engineering Doc §4.5; đợt 1 không tạo bảng | W2 |
| Trace/inventory policy | Business DOCS + checker (W2-F) | TG-01..34 | W2-F |

### Test và lệnh kiểm

Lệnh chung (từ `listener/`): `PYTHONPATH="src;C:/Users/AD/Documents/GitHub/AgentBuilder-agentfleet-common/common/src" python -m unittest <module>` (gw-01 dùng `:`). Từ gốc repo: `python scripts/check-telegram-triage-policy.py` (chỉ chấp nhận lỗi REVIEW_REQUIRED) và `python scripts/test_telegram_triage_policy.py`.

| Stream | Test trên Windows | Test chỉ Linux (gw-01) | Kiểm |
|---|---|---|---|
| S1 | `tests.test_code_sync`: ghi/đọc `status.json` (round-trip, giới hạn 4096 B, khoá trùng, NaN, SHA 40 hex, ref/mã ngoài allowlist), argv fetch (refspec tường minh, `--atomic --refmap= --no-tags --no-write-fetch-head …`, thứ tự `credential.helper`), env đã scrub, `repos.toml`, lint unit + timer (`InaccessiblePaths`, `OnCalendar`), deploy với timer (mask, rollback khôi phục trạng thái) | `tests.test_code_sync_linux`: ghi nguyên tử + quyền file, khoá một instance, dọn `*.lock` cũ chỉ dưới `refs/remotes/origin/`; fetch thật từ bare repo cục bộ ⇒ chỉ remote-tracking ref đổi, HEAD/index/config/`packed-refs` không đổi | Hai module + `deploy.test_listener_deploy_lock` + full suite |
| S2 | `tests.test_code_redact`, `tests.test_code_tools`, `tests.test_code_catalog`, `tests.test_evidence_format`, `tests.test_ticket_templates`, `tests.test_packaging`, `tests.test_assistant_pack_runtime` | `tests.test_code_tools_git` (repo thật, replace object, fsmonitor/textconv trong config, file deny, binary, blob > 1 MiB, `safe.directory` scope dòng lệnh) | Full suite + checker |
| S3 | `tests.test_github_projects` (opener giả: user/org, single-select, phân trang, `errors` ở HTTP 200 ⇒ `ambiguous`, lỗi validation ⇒ `proven_not_written`, byte cap, không redirect, timeout), `tests.test_github_issues` | — | Hai module + full suite |

Merge (theo `/dispatch` 2e.5): S2-a → S1/S3 → phần còn lại của S2. Trước mỗi lần merge: grep chéo các hằng/hàm ở bảng tài nguyên xem có khai báo hai nơi không, rồi chạy lại full suite trên nhánh tích hợp.

## Phase 2: Đợt 2 (tuần tự)

| Bước | Việc | File | Checklist |
|---|---|---|---|
| **W2-A** Schema + gate | Bảng §4.5 (CHECK cặp nullable), helper transaction, `REPRO`/`CREATE_CLAIMED`, cạnh `PLANNED→REPRO→RESERVED` và `PLANNED→DONE` (bàn giao O8), hai bound query, đăng ký preflight (ledger phụ dùng registry chẩn đoán riêng), recovery bỏ qua row intent-owned, parse `[code_repro]`, startup từ chối non-rules khi còn intent | MỚI `rules_creation_store.py`, `code_repro_store.py` · SỬA `rules_pending_store.py`, `legacy_preflight.py`, `store.py`, `autonomy_store.py`, `config.py`, `__main__.py` | M1, M8 (helper), M9, M10 (startup) |
| **W2-B** Đỗ + T1–T4/E | Cổng đỗ cho 4 caller, resume trong sweep, tách prepare/render/reserve/post, ghép Evidence, tên asset tất định, nhánh E với notice mới, N7, aging | `rules_intake.py`, `pipeline.py`, `attachments.py`, `followup_store.py`, `issue_format.py`, `telegram_io.py`, `ticket_templates.py` + `group-replies.md` | M2 (làm đầu), M3, M7, M10 (runtime) |
| **W2-C** Hoãn/replay + O8 | Nhánh `parked` cho reply, bảng deferred, release ở T4/E, replay, `upcoming` trong `recent_tickets`, contract/prompt/pack/audit, bàn giao trong `save_batch` | `rules_intake.py`, `rules_pending_store.py`, `recent_tickets.py`, `assistant_contract.py`, `assistant.py`, `assistant_extractor.py`, `classification_log.py` | M4, M5, M6 (chờ Owner), M8 (`save_batch`) |
| **W2-D** Worker + runtime | `code_repro.py` (worker/supervisor/O5), `code_repro_turn.py` (vòng tool, sổ tiến triển, nén, model dự phòng), 3 tool case, hook cancel router, arbiter, start/stop/wake, prompt | MỚI `code_repro.py`, `code_repro_turn.py`, `listener/prompts/code-repro.md` · SỬA `router_transport.py`, `assistant_extractor.py`, `config.py`, `__main__.py`, `telegram_io.py`, `pyproject.toml` | — |
| **W2-E** Side effect phụ | Followup job từ APPEND, ledger comment, worker board (O7), quyền Projects trong `secret_verify`, giữ Evidence khi refresh/reformat | `code_repro.py`, `rules_intake.py`, `followups.py`, `followup_store.py`, `github_issues.py`, `secret_verify.py`, `scripts/reformat-telegram-issue.py` | — |
| **W2-F** TG-34 | TG-34 trong Business DOCS, mở rộng `inventory_paths` (danh mục đóng gói), fixture 34 rule, tính lại `runtime_inventory` cùng Owner, Rulebook | `scripts/check-telegram-triage-policy.py`, `scripts/test_telegram_triage_policy.py`, Business DOCS | — |

Mỗi bước: an toàn khi `enabled=false` (chạy luồng cũ); full suite Windows + checker (chỉ lỗi REVIEW_REQUIRED) + review độc lập GATE 0b. W2-B chưa có worker nên test dùng helper của `code_repro_store` đóng vai worker giả.

### Ghi chú cho W2-E từ review S3 (03/12/2026)

- `get_comment(comment_id)` không ràng số issue: W2-E phải tự so số issue trong `issue_url` với ledger.
- `set_status` nhận mọi option của board: giới hạn chỉ `Define`/`Todo` (O7) là việc của caller.
- `list_comments` dùng 15 comment mỗi trang: chọn `max_pages` theo đó.
- `transport` và `rate_limited` từ client Projects có thể lặp lại y hệt ở mỗi lần thử (hết cap membership, membership không đọc được, HTTP 403 kéo dài): W2-E phải có **ngân sách retry theo số lần hoặc tuổi op**, tôn trọng `Retry-After`/`X-RateLimit-Reset`; hết ngân sách thì giữ `ambiguous`, log mã lỗi và báo Owner, không backoff vô hạn.
- Lưu `ResolvedBoard` vào ledger bằng `asdict(rb)` hoặc `dict(rb.options)`; không pickle/`copy.copy` riêng `rb.options`. Dựng lại từ DB với dữ liệu hỏng ném `TypeError` (không phải `ProjectsError`) — phải bắt khi đọc receipt.
- Mutation không có `data` mà có RATE_LIMITED tường minh hoặc `Retry-After` được coi là chắc chắn chưa ghi; buổi diễn tập P3 nên quan sát thật một lần.
- Review GATE 0b S3: vòng 3 **APPROVED** (03/12/2026), không còn BLOCKER/MAJOR.

## Phase 3: Cổng trên gw-01 (P3)

- Staged suite trên gw-01.
- `legacy-preflight` và `check_before_recovery` trên bản sao DB live có inject intent/job không batch (M1).
- Sync fetch commit mới qua unit, rồi `rev-parse`/`cat-file -s`/đọc blob dưới UID `tglistener` trong sandbox bot.
- Quét mọi blob của ba nhánh bằng `code_redact`/deny.
- Dry-run trên DB riêng; diễn tập Status trên board SotaThao #1.

## Rủi ro

- GATE 0b bắt buộc cho cả S1 (quyền, credential, deploy), S2 (rò secret), S3 (ghi Projects) và toàn bộ đợt 2.
- Tầng dùng chung, mỗi tầng chỉ một stream đụng: `github_issues.py` chỉ S3 (chỉ thêm; `_issue_request` đọc contextvar `thinking.CURRENT`, gọi từ thread worker ở đợt 2 thì contextvar phải rỗng); `ticket_templates.py` và `pyproject.toml` chỉ S2; `config.py`, `__main__.py`, `secret_*` không stream nào ở đợt 1.
- Deploy S1: service sync là oneshot do timer kích, chạy code từ venv listener dưới `startechai` ⇒ không cần restart sau khi đổi venv (lượt kế tiếp tự dùng code mới); deploy chờ lượt đang chạy xong tối đa 275 giây. Rollback về bản không có `code_sync_service` phải stop + disable timer và stop service trước khi đổi code. Còn treo lỗi 2 (timer bắn đúng lúc thay venv) — xem §O12–O13.
- Đổi template làm đổi `templates.fingerprint` (hiện chỉ log). Rules fingerprint không gồm templates nên batch cache không bị coi là đổi.

## Câu hỏi mở

| # | Câu hỏi | Đề xuất | Chặn |
|---|---|---|---|
| Q1 | Shape response sync: `busy` toàn cục hay theo repo? | **Chốt 03/12:** `busy` toàn cục khi đang có sync khác; `auth/timeout/fetch_failed/invalid_repo` theo từng repo | S1 |
| Q2 | Service sync đọc allowlist (clone, URL, refspec) và credential từ đâu? | **Chốt 03/12:** file cấu hình hệ thống `/etc/tg-triage-code-sync/repos.toml` (root, chỉ đọc); token ở `/etc/tg-triage-code-sync/git-credentials`; dùng helper `store` có sẵn của git, không ship script | S1 |
| Q3 | Deploy có tự bật unit sync không? | **Chốt 03/12:** cài unit nhưng không bật; Owner bật sau khi qua P3 | S1 |
| Q4 | Body Evidence có in dòng "Status" như ví dụ Product §6.1 không? | **Chốt 03/12:** không in (Status đặt sau khi tạo ticket, board có thể tắt); đã sửa ví dụ Product §6.1 | S2 |
| Q5 | Bỏ label `needs-human` cho bug/task khi repro bật có phải việc của P2 không? (rules mode hiện không gắn label này) | Không có gì để bỏ trong rules mode; ghi rõ vào Product §4.3 | W2-B |
| Q6 | Câu chữ notice nhánh E (M7) | Soạn ở W2-B, Owner duyệt | W2-B |
| Q7 | Làm M6 (cửa sổ recent 10 phút tính từ T4) không? | Owner quyết ở W2-C | W2-C |
| Q8 | Cách `reformat-telegram-issue.py` lấy lại block Evidence đã lưu | Chốt ở W2-E | W2-E |
| Q9 | Nội dung TG-34 và tính lại fingerprint | Owner AlexChu trực tiếp ở W2-F | W2-F |

### Quyết định Owner O9 (03/12/2026): không che thông tin tài khoản trong ticket

"Log ticket không nên che vì có thể là evidence để xử lý vấn đề của riêng tài khoản." Owner chọn:
- **Giữ nguyên** email, số điện thoại, ID tài khoản/merchant mà người báo đưa ra, trong **body ticket** (thay đổi TG-31 hiện có) và trong **mục Evidence**.
- **Vẫn che secret thật** (mật khẩu, token, API key, private key, connection string…) dù xuất hiện trong chat hay trong code Nexora.

Phân việc:
- **S2 (đợt 1):** `evidence_format` thôi che email/SĐT trong text tự do và đoạn trích; `code_redact.redact_code` thôi che email (chỉ che secret). Vẫn giữ `sanitize`/`line_safe` (chống chèn Markdown/mention).
- **W2-B:** `issue_format.format_issue` thôi áp `redact` (email/SĐT) cho body ticket bug/task/feedback.
- **W2-F:** sửa TG-31 trong Business DOCS + Rulebook cho khớp, kèm trace.
- **Không đổi:** che dữ liệu gửi lên model cloud (`ai_transport.redact`, `assistant_extractor.redact_data`) — đó là bảo vệ dữ liệu khi gửi ra ngoài, không phải log ticket. Muốn đổi thì Owner quyết riêng.

### Quyết định Owner O10 (03/12/2026): ghi đầy đủ nội dung chat vào ticket

"Đây là phần log ticket để team tiến hành thực hiện nên sẽ không có phần che secret khi log ticket. Yêu cầu log đầy đủ thông tin từ chat." Mở rộng O9:
- Body ticket ghi **nguyên văn** nội dung chat, **không che gì** (kể cả mật khẩu/token nếu người báo dán vào chat). Vẫn giữ `sanitize`/`line_safe` chống chèn Markdown/mention.
- **Điều kiện:** repo ticket phải **private**. Owner chuyển `PersonalProjectJob/telegram-agent` sang private (việc của Owner, ghi nhận 03/12/2026 repo đang public). Bot kiểm lúc khởi động (`GET /repos/{repo}` → `private`): repo public thì giữ che như TG-31 hiện tại và log cảnh báo.
- **Cập nhật 04/12/2026 (Owner):** "Repo hiện tại cứ public, sau khi chuyển deploy sẽ tự động chuyển private." ⇒ trong giai đoạn còn public, nhánh che của TG-31 là hành vi đúng; khi deploy thì repo chuyển private và bot tự chuyển sang ghi đầy đủ ở lần khởi động kế tiếp. Không cần thêm cơ chế nào ngoài phép kiểm lúc khởi động.
- Làm ở **W2-B** (`issue_format`, kiểm private lúc khởi động) và **W2-F** (TG-31 trong Business DOCS + Rulebook).
- Mục Evidence (dựng từ code Nexora) vẫn theo O11.

### Quyết định Owner O11 (03/12/2026): giữ che secret cho code Nexora ở trạng thái hiện tại + cổng P3

Sau 4 vòng sửa `code_redact` (review GATE 0b vòng 4 vẫn CHANGES_NEEDED), Owner chọn **dừng sửa**, giữ che secret ở trạng thái vòng 4, ghi các dạng lộ còn lại thành **giới hạn đã biết**, và dựa vào deny list + **cổng P3**:
- **Giới hạn đã biết** (review S2 vòng 4, ví dụ dùng giá trị trung tính):
  - Tên khoá chỉ xét phần cuối: `"SecretKey"`, `SECRET_KEY`, `JWT_SECRET_KEY`, `TokenKey`, `DB_PASSWORD_PROD`, `PASSWORD2`, `"ApiKeys": {…}`, `"ConnectionStrings": {…}` (chỉ còn bắt theo regex connection string).
  - Đối số có tên / indexer / cặp literal: `password: "…"`, `connect(password="…")`, `login(password = "…")`, `["Jwt:Secret"] = "…"`, `{ "Password", "…" }`, `headers.Add("X-Api-Key", "…")`.
  - `KEY=VALUE` trong literal: Redis `…,password=…`, compose `"SMTP_PASSWORD=…"`, URL `?token=…`/`?password=…`, form `client_secret=…`.
  - YAML: mapping/list lồng dưới key secret (chỉ dòng con đầu bị che), `- password: …`.
  - Khác: INI/properties không nháy, field private TS `#apiKey`, `--password=…`, `.Equals("…")`, getter trả literal, Dockerfile `ENV API_TOKEN …`.
- **Cổng P3 bắt buộc trước khi bật:** quét toàn bộ blob của BE `master`, FE `master`, FE `app-master` bằng `code_redact` + thêm bộ phát hiện rộng (regex theo tên khoá thô, như vòng 1–2) để liệt kê **dòng nghi vấn chưa bị che**; Owner duyệt danh sách. Có secret thật chưa che ⇒ thêm file/đường dẫn vào deny list hoặc sửa luật trước khi bật.

### Quyết định Owner O12–O13 (03/12/2026): sync theo lịch, chạy bằng startechai có chặn socket

- **O12:** timer systemd chạy `git fetch` **8 tiếng/lần**; bot không gọi sync. Bỏ IPC socket (client/server, `SO_PEERCRED`, frame JSON) khỏi S1. Thay hai dòng "Socket/IPC sync" và "API client sync" của bảng tài nguyên bằng **file trạng thái**:
  - File sở hữu: `code_sync_status.py` (đọc) + `code_sync_service.py` (ghi), đường dẫn `/var/lib/tg-triage-code-sync/status.json` (`startechai:tglistener` 0640, thư mục 0750).
  - Shape: `{"v":1,"started_at":"<UTC ISO>","finished_at":"<UTC ISO>","repos":{"<github>":{"code":"ok|auth|timeout|fetch_failed|invalid_repo","refs":{"refs/remotes/origin/master":"<40hex>",…}}}}`; ghi nguyên tử (temp + fsync + rename).
  - Owner đặt deadline chung 240 giây cho lượt chạy lại TC-06 trên `gw-01`. Systemd cấp 255 giây khởi động và 15 giây dừng.
  - API đọc: `read_sync_status(path=DEFAULT_STATUS) -> SyncStatus(started_at, finished_at, repos: dict[github, RepoSync(github, code, refs)])`, lỗi `SyncStatusError(code ∈ {missing, unreadable, invalid})`. W2-D dùng để ghi "đồng bộ lúc …" và cờ `stale` (thiếu file, lỗi, hoặc quá 2 chu kỳ).
- **O13:** unit chạy bằng `startechai`; bắt buộc `InaccessiblePaths=` cho `/run/docker.sock`, `/var/run/docker.sock`, `/run/containerd`, `/var/snap/lxd`, `/var/lib/lxd`, `/run/libvirt`, `/var/log`, `/run/log/journal` (dạng `-` nếu không tồn tại), `NoNewPrivileges=yes`, `PrivateDevices=yes`; runbook đối chiếu `id startechai`.
- Đã xác minh gw-01 (03/12/2026): `startechai` thuộc `adm, sudo, lxd, docker, …`; `remote.origin.url` của hai clone không chứa token; `startechai` đọc được venv bot (Phase 0.5 ✅).
- Review GATE 0b S1 vòng 2 (04/12/2026): **APPROVED**, 4 MINOR. Owner chọn:
  - Sửa ngay: (1) runbook kiểm `.git/config` bắt thêm `url.*` (token nằm trong tên khoá `insteadOf`), `http.*`, `remote.*.proxy` + lệnh quét giá trị chỉ in verdict; (3) chặn thêm `-/run/cups -/var/run/cups` vì `startechai` thuộc `lpadmin`; (4) bảng tài nguyên chuyển sang file trạng thái.
  - **Treo, define khi có dữ liệu vận hành:** (2) timer có thể bắn đúng lúc deploy thay venv ⇒ lượt sync đó hỏng, `status.json` cũ thêm 8 tiếng mà cờ `stale` (quá 2 chu kỳ) chưa báo. Hướng sửa đã nêu: `systemctl stop` timer (không disable) trước khi dừng bot, khôi phục `ActiveState` ở cả nhánh thành công/thất bại. Xem lại sau P3 khi có log chạy thật.
  - Đề xuất không bắt buộc: backup unit file cùng code để rollback trả cả unit cũ (chưa tác động vì đây là bản đầu có sync).

### Quyết định Owner 04/12/2026: thứ tự tới go-live

- "GĐ1 tạm thời không sửa gì cả, tập trung triển khai giai đoạn 2 để golive." ⇒ trong đợt 2 không đổi luật/hành vi GĐ1 (Status, `status_target`, contract v1).
- "Chạy xong đợt 2 sẽ triển khai thay đổi vào đợt 1 các feedback để đồng bộ feature." ⇒ sau W2-F mở một bước **đồng bộ feedback** vào code đợt 1, gồm ít nhất: Status tách UI/UX vs logic khi chỉ dựa vào code (Master Doc GĐ2 §10 "Status v2"), các MINOR treo (lỗi 2 timer S1), O11 nếu Owner mở lại.
- "MCP làm trước golive để run workflow hoàn chỉnh." ⇒ giữ Q4 của Knowledge MCP: **W2-D chờ Knowledge MCP Phase 1**; go-live chỉ sau khi workflow chạy qua MCP.
- GĐ2 (tái hiện chạy thật) cắm vào cùng đường ống đợt 2: Master Doc `../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md`. Cổng P3 gộp GĐ1 + GĐ2 thành một lần trước go-live.

## Dependencies & Blockers

- Đợt 1 chờ Phase 0 (duyệt doc, Q1–Q4, chọn executor).
- Đợt 2 chờ đợt 1 merge xanh vào nhánh tích hợp.
- P3 chờ QA Doc và đợt 2.

## Changelog

| Thời gian | Phiên bản | Thay đổi |
|---|---|---|
| 03/12/2026 09:40 | v1.0.0 | Tạo từ kế hoạch `nx-planner` (đối chiếu code `90a33a3`): 3 đợt, 3 stream đợt 1 với bảng tài nguyên chia sẻ, 6 bước tuần tự đợt 2, cổng P3, rủi ro, Q1–Q9. |
| 03/12/2026 10:05 | v1.0.0 | Owner duyệt; chốt Q1–Q4 theo đề xuất; Codex `gpt-6.2-sol` · `max` cho S1–S3. Đợt 1 chia 1a (S2 ‖ S3) và 1b (S1 sau khi S2 được commit), vì agent không tự commit. |
