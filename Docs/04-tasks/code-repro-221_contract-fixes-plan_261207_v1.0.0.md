# Plan: sửa lỗi hợp đồng Code Repro sau review PR #37/#38

**#221 · v1.0.1 · 07/12/2026 · Owner AlexChu · Trạng thái: đã duyệt, đã code, GATE 0b APPROVED, chờ follow-up + commit**
Branch `bugfix/221_code-repro-contract-fixes` (pointer, base `feat/noissue_code-repro-p2` = release `5df708c`). Task harness `T-261207-code-repro-sua-loi-hop-dong-sau-review-p`.

## 1. Bối cảnh

- Release `5df708c` (PR #37 + #38) đã chạy trên gw-01 từ 12:36. Ca tổng hợp lúc 12:46 qua router: bước 1 đọc được code, hai phản hồi GPT đều thiếu `impact` ⇒ `invalid_contract`.
- Review độc lập (nx-reviewer, xhigh): CHANGES REQUESTED. Planner (nx-planner) đã đối chiếu từng lỗi với code; số dòng dưới đây là số dòng thật của bản `5df708c`.
- Đo trên gw-01 (catalog đóng gói, 223 module, SHA đang ghim): 1 module tự vượt 512 file (`fe_app:app-native-shell` 8.483); tính cả module liên kết thì 11/223 vượt (cao nhất `pos-sms-marketing`→BE 1.057). Module Thẻ quà tặng không bị.

## 2. Lỗi đã xác nhận

| Mã | Mức | Lỗi | Bằng chứng |
|---|---|---|---|
| B1 | Chặn (có từ `23d939e`) | Prompt bảo bug chỉ kèm `cause`, task chỉ kèm `impact`; bộ kiểm bắt đủ 14 trường; lượt sửa chỉ gửi câu chung chung, không nói thiếu gì; router không gửi schema. Prompt router cũng thiếu các giới hạn (chuỗi ≤600, modules ≤3, flow/change_points ≤8) | `prompts/code-repro.md:20` · `evidence_format.py:77-79,94-97,139,171,191` · `code_repro_turn.py:432-433,463-468` · `router_transport.py:158-160` · `codex_app_server.py:59-62,109-112` |
| M3 | Nặng (mới) | App Server vứt cả lượt khi model xin hơn 4 lệnh (prompt nói lệnh thứ 5 chỉ trả `limit_reached`, router làm đúng như vậy) | `codex_app_server.py:452-454` → `code_repro_turn.py:286-287`; router `code_repro_turn.py:346-347` |
| M2 | Nặng (mới) | Bước 1 bỏ `cursor`/`scan_incomplete`, đánh dấu câu tìm là đã chạy ⇒ model không lật trang được, `not_found` vẫn được nhận | `code_repro_retrieval.py:213-225,256,265-266,292-293` · `code_repro_turn.py:178-179,417,454` · `code_tools.py:331,656-702` |
| m5 | Nhỏ (mới) | Một lỗi kỹ thuật ở bước 1 (timeout/git) dừng luôn việc đọc các hit đã có | `code_repro_retrieval.py:164-170,179-181,270-272` |
| m4 | Nhỏ (mới, một phần) | Lượt bị loại không ghi lý do cụ thể (chỉ `invalid_contract`). Admin chỉ hiện độ dài query — **đúng** với Business DOCS TG-34 dòng 431 hiện hành | `code_repro_turn.py:434,469-471` · `code_repro_trace.py:111-113` |

## 3. Cách sửa

**B1 (S1).**
- `evidence_format.py`: `cause`/`impact` thành tuỳ chọn, thiếu thì gán `""` (chờ Owner duyệt Q1). Giữ nguyên mọi kiểm provenance, `unproven_conclusion` và `missing_questions`.
- `EvidenceContractError` vẫn có `str()=="invalid_contract"`, thêm:
  - `detail`, lấy từ tập cố định: `missing_field`, `unknown_field`, `text_too_long`, `too_many_items`, `bad_value`;
  - `fields`, chỉ chứa tên nằm trong 14 trường, không bao giờ chép key lạ của model.
- `code_repro_turn.py`:
  - Repair note dựng từ câu cố định theo `detail`, kèm các trường bị lỗi, danh sách 14 trường và các giới hạn. Không chứa chữ nào của model.
  - `error_class` trong trace/log có dạng `invalid_contract:missing_field:impact`, ≤120 ký tự (quá trần thì ghi số lượng trường), vì `classification_log._code` âm thầm ghi NULL khi dài hơn.
- `prompts/code-repro.md`:
  - "luôn có cả `cause` và `impact`, dùng `\"\"` khi không áp dụng";
  - ghi rõ các giới hạn;
  - mô tả `host_evidence.searches`.

**M3 (S3).** `_unpack` chuyển cả các lệnh từ vị trí `MAX_CALLS_PER_ROUND` trở đi (import hằng số, không viết cứng 4) cho `_execute_calls`, để các lệnh dư trả `limit_reached` như router. Trần cứng 16 lệnh, quá thì vẫn trả `schema`. Không dùng `maxItems` vì chưa kiểm App Server 0.169.1 có nhận từ khoá này không.

**M2 (S2 + S1).**
- Bước 1 thêm `host_evidence.searches = [{target, query, hits, more, cursor, scan_incomplete}]`; model lật trang bằng cursor. Lời gọi có cursor mang chữ ký khác nên không bị `duplicate_call`.
- Bước 1 không tự lật trang (12 lệnh của bước 1 đã dùng hết).
- S1 thêm `searched_complete`: chưa có lần tìm nào quét hết mà model trả `not_found` thì từ chối với mã `search_incomplete` (chờ Owner duyệt Q3).

**m5 (S2).** Tách `stopped` (hết lệnh, hết giờ, bị huỷ) khỏi `partial` (trạng thái báo cáo). `spent()` chỉ đọc `stopped`.

**m4.** Phần lý do đi cùng B1. Phần hiện query chờ Q2: nếu duyệt thì `find_modules` vẫn chỉ hiện độ dài (đó là 200 ký tự đầu của tin chat thô), `search_code` hiện tối đa 80 ký tự đã che, và Business DOCS dòng 431 sửa theo.

## 4. Stream và thứ tự

| Stream | File | Việc | Giờ |
|---|---|---|---|
| S1 Contract | `prompts/code-repro.md`, `evidence_format.py`, `code_repro_turn.py`, `tests/test_evidence_format.py`, `tests/test_code_repro_turn.py` | B1, lý do m4, `search_incomplete` | ~5 |
| S2 Retrieval | `code_repro_retrieval.py`, `tests/test_code_repro_retrieval.py` | M2 phần bước 1, m5 | ~3 |
| S3 App Server | `codex_app_server.py`, `tests/test_codex_app_server.py` | M3 | ~1,5 |
| S2b (nếu duyệt Q2) | `code_repro_trace.py`, `tests/test_code_repro_trace.py`, `tests/test_admin_service.py`, `tests/test_admin_static.py`, Business DOCS dòng 431 | hiện query `search_code` đã che | ~1,5 |
| I Tích hợp | Business DOCS `runtime_inventory`/`runtime_fingerprint` | merge S1 → S3 → S2 (→ S2b), tính lại hash, full suite, policy | ~1,5 |

**Tài nguyên chia sẻ ở runtime (mỗi thứ một owner):**

| Tài nguyên | Owner |
|---|---|
| `prompts/code-repro.md` (và `prompt_sha`) | S1 |
| Shape `host_evidence.searches` (chốt như §3) | S2 sinh dữ liệu; S1 mô tả trong prompt |
| `MAX_CALLS_PER_ROUND`, `MODEL_EXTRA_ROUNDS` (không đổi giá trị) | S1 sở hữu; S3 import |
| `EvidenceContractError.detail/fields` và định dạng `error_class` | S1 |
| Business DOCS `runtime_inventory`/`runtime_fingerprint` | I |

Trong lúc các stream đang chạy, checker policy chỉ được phép đỏ với `REVIEW_REQUIRED runtime inventory changed` và `REVIEW_REQUIRED runtime hash mismatch`.

## 5. Test

**S1**
- Model giả làm đúng như prompt cũ (bug chỉ có `cause`) ⇒ `ok` sau 1 lần gọi.
- Hai lần thiếu `flow` ⇒ note lần 2 có `missing_field` và `flow`, không chứa sentinel model gài vào.
- Thiếu đủ 14 trường ⇒ `error_class` ≤120 ký tự.
- `cause` 601 ký tự, 4 modules, key lạ ⇒ đúng mã lỗi, không lặp lại tên key lạ.
- `not_found` sau một lần tìm còn trang ⇒ bị từ chối; sau một lần tìm đã quét hết ⇒ `ok`.
- Giữ xanh `test_contract_rejection_logs_only_the_fixed_reason_code`.

**S2**
- Phạm vi hơn 512 file, hit ở trang 2: `searches[0].more` là true, cursor 32-hex; model gọi lại bằng cursor đó thì tìm được hit và không bị `duplicate_call`.
- Test git thật với 513 file (chạy trên Linux).
- Target A timeout ⇒ hit của target B vẫn được đọc.

**S3**
- 5 lệnh ⇒ 4 lệnh chạy, lệnh thứ 5 nhận `limit_reached`, không mất lượt sửa.
- 17 lệnh ⇒ `schema`.

**Kiểm cuối**
- Test trọng tâm.
- Full suite Windows: chỉ được fail `test_process_lock.test_abnormal_exit_releases_lock`.
- Policy checker + policy test (`PYTHONUTF8=1`).
- Suite Linux trên gw-01 khi preflight.
- Sau đó chạy lại Phase 5.0 (smoke + dry-run ca Thẻ quà tặng) trên cả router và App Server.

## 6. Rủi ro

- `evidence_format.py` là bộ kiểm Evidence lên GitHub (được gọi lại ở `code_repro.py:329`): test phải chứng minh chỉ `cause`/`impact` được nới.
- `error_class` quá 120 ký tự sẽ âm thầm thành NULL.
- Cursor vào context của model: `app-native-shell` có 17 trang nhưng model chỉ có 3 lượt × 4 lệnh, nên không lật hết được. Chấp nhận, vì `not_found` bị chặn (Q3).
- Mọi file đổi đều đổi hash `runtime_inventory`; prompt đổi thì `prompt_sha` đổi.

## 7. Quyết định Owner

Owner chốt 07/12/2026: Q1 nới `cause`/`impact` (có) · Q2 hiện query `search_code` đã che ≤80 ký tự (có) · Q3 chặn `not_found` khi chưa tìm hết (có) · executor Codex `gpt-6.2-sol` · high, tài khoản Orca 59688725 (Team), 3 worker song song + 1 worker tích hợp. Sau GATE 0b, Owner yêu cầu sửa luôn 2 điểm nặng: gợi ý `search_incomplete` theo loại ca (bug `matched`, task `located`) và che dãy ≥9 chữ số trong query `search_code`.

Kết quả: mỗi stream qua `nx-verifier` (PASS) và lượt sửa sau kiểm; full suite Windows trên bản ghép 3.457 test, chỉ lỗi baseline `test_process_lock`; policy checker PASS (34 quy tắc, 167 file); `nx-reviewer` GATE 0b APPROVED.

## Changelog

| Version | Date | Time | Author | Description |
|---|---|---|---|---|
| v1.0.1 | 2026-12-07 | 17:30 | Claude (harness AlexChu) | Ghi quyết định Owner Q1–Q3, executor và kết quả verify/GATE 0b |
| v1.0.0 | 2026-12-07 | 14:20 | Claude (harness AlexChu) | Plan từ review nx-reviewer + nx-planner, số đo phạm vi >512 trên gw-01 |
