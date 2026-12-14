---
type: doc
title: "QA P3 — Listener tái hiện ticket bằng source code Nexora"
status: draft
area: platform
created: 2026-12-05
owner: AlexChu
plan_status: review
---

# QA P3 — Listener tái hiện ticket bằng source code Nexora

**Phiên bản** v1.0.0 · **Ngày** 2026-12-05 (Asia/Saigon) · **Owner** AlexChu · **Trạng thái** Chờ duyệt và thực thi P3

## Related Documents

- [Master Doc](../00-master/code-repro-noissue_master_261202_v1.0.0.md)
- [Product Doc](../01-product/code-repro-noissue_product_261202_v1.0.0.md)
- [Engineering Doc, §7–10](../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md#7-test-strategy-và-điều-kiện-p3)
- [Tasks Doc, Phase 3 và quyết định O9–O13](../04-tasks/code-repro-noissue_tasks_261203_v1.0.0.md#phase-3-cổng-trên-gw-01-p3)
- [Luồng công cụ](../01-product/code-repro-noissue_tool-flow-vi_261202_v1.0.0.md)
- [Preflight Listener, P1–P13 và điều kiện halt](../../listener/rules/preflight.md)
- [Master Doc GĐ2](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) — bộ ca này kiểm GĐ1. Go-live chung còn cần bằng chứng GĐ2 theo Tasks Doc.
- Knowledge MCP Engineering §4.8, §7 B5 và E-Q4 trong repo skill-repo-vlink. Danh tính hồ sơ Code Repro là **noissue** theo Master Doc.

## Test Strategy

P3 kiểm đường từ một case đủ dữ kiện đến Evidence, biên nhận ticket và các tác vụ phụ. Các mức dưới đây có bằng chứng riêng. GATE 0b do reviewer độc lập kết luận, Owner ký GO.

| Mức | Môi trường và phạm vi | Bằng chứng |
|---|---|---|
| Nguồn | Windows và Linux gw-01 ở staging. Git fixture, SQLite riêng, clock điều khiển, fake Telegram/GitHub/router, lỗi có điểm dừng xác định. | Commit hoặc fingerprint worktree, phiên bản Python/Git, tên test, số run/skip, exit code. |
| Bản cài | Wheel staging đúng SHA, cấu hình test và DB riêng. Bản sao DB vận hành đã được Owner cấp phạm vi dùng cho kiểm đọc và drill khôi phục. | Hash wheel, fingerprints, schema, báo cáo gate, SHA DB copy trước/sau, không có ghi tới đích vận hành. |
| Vận hành P3 | Quyền Git dưới UID service, quét static Nexora, staging Knowledge MCP tại gw-01, dry-run với ca đã được duyệt và nguồn được phép đưa qua router. | Mã ca, commit/tree counts, lý do từ chối hoặc biên nhận, thống kê đã tách theo môi trường. |
| Canary Projects | Một lượt có phạm vi do Owner duyệt trên board private **SotaThao #1** và issue fixture đã chỉ định ở repo private **PersonalProjectJob/telegram-agent**. | Phiếu duyệt, identity read-back trước/sau, kết quả Status, số mutation. Hiện **chờ duyệt**. |

Chạy test UI trên web/mobile và accessibility ngoài phạm vi vì P3 này không bổ sung giao diện. Kiểm bằng mắt với dev ở màn hình GitHub preview chỉ để đối chiếu nội dung, link và các giới hạn Evidence.

## Test Data Requirements

| Dữ liệu | Cách chuẩn bị | Dùng cho |
|---|---|---|
| Case nguồn | Dùng fixture trong `listener/tests` hoặc bản sao đã lọc của ca cũ được Owner duyệt. Giữ ID giả ổn định, reply, thứ tự thời gian và ranh giới nhóm. Tối thiểu có bug và task, App/Webapp/BE, reply làm rõ từ ops, nhóm trộn case, ảnh/tài liệu giả, source dài và ticket đã đóng. | TC-01–05, TC-09, TC-12 |
| Đích và lỗi | Fake issue, comment, notice ID và board item ID cố định. Mỗi lỗi trước và sau write có counter độc lập, clock giả cho quota, expiry và read-back. | TC-02–04, TC-09–11 |
| Git và dữ liệu nhạy cảm | Git repo tạm với các commit cố định, paths Unicode, blob không được hỗ trợ và giá trị kiểm thử giả định. Đối với scan trên repo Nexora, chỉ đọc cây của SHA đã pin bằng quy trình TC-07. | TC-02, TC-06–07 |
| Knowledge | Authority SHA đầy đủ, SHA repo tham chiếu module, pack được duyệt và digest SHA-256 của đúng bytes. Dùng biến thể sai digest, SHA hoặc pin trong fixture. | TC-08 |
| Hồ sơ bằng chứng | Mỗi lượt có `run_id`, `case_id` giả, commit/wheel SHA, fingerprints rules/template/catalog/prompt, SHA code và Knowledge, kết quả/chẩn đoán, thời điểm và bộ đếm. Dùng hash/ID và thời lượng cho nối biên nhận. | Mọi ca |

Lưu báo cáo ở thư mục QA riêng được phép, ngoài checkout và ngoài Telegram/GitHub. Artifact chung chỉ có metadata. Hạn chế quyền truy cập DB copy, pack và Evidence preview của ca được duyệt. Không đính kèm Telegram session, DB thô, nội dung chat, source snippet, token, transcript model hay stdout/stderr Git vào báo cáo.

## Environment Setup

Chuẩn bị Python theo [pyproject](../../listener/pyproject.toml), Git theo Engineering §7, wheel `agentfleet-common==1.0.0` từ bản staging đã duyệt và checkout đúng commit cần kiểm. Trong thư mục `listener`, tạo venv riêng nếu staging chưa có venv.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --no-index --find-links /approved/wheels .
```

Trên Windows, kích hoạt venv bằng `.venv\Scripts\Activate.ps1`. Thay `/approved/wheels` bằng kho wheel đã duyệt của staging, có build dependencies và wheel runtime tương thích. Trong venv hiện có, chạy từ thư mục `listener`.

```bash
PYTHONPATH=src python -B -m unittest discover -s tests -t . -q
PYTHONPATH=src python -m compileall -q src tests
PYTHONPATH=src python -B -m unittest tests.test_rules_intake_decide tests.test_rules_extensions tests.test_rules_creation_store tests.test_rules_pending_store tests.test_legacy_preflight tests.test_code_repro_store tests.test_repro_rpc
PYTHONPATH=src python -B -m unittest tests.test_code_repro_worker tests.test_code_repro_turn tests.test_code_repro_knowledge tests.test_evidence_format tests.test_published_evidence tests.test_code_repro_board tests.test_code_repro_comments tests.test_github_projects
TEST_KNOWLEDGE_MCP_SOURCE=/approved/knowledge-mcp/tools/knowledge-mcp PYTHONPATH=src python -B -m unittest tests.test_code_repro_mcp_e2e -v
```

Trên PowerShell, đặt `$env:PYTHONPATH = 'src'` và `$env:TEST_KNOWLEDGE_MCP_SOURCE = '<đường dẫn tuyệt đối đã duyệt>'` cho ca MCP, rồi chạy các lệnh `python` tương ứng. Có thể dùng source `agentfleet_common` đã pin theo [README Listener](../../listener/README.md) khi kiểm worktree. Hai ca MCP opt-in phải chạy thật với Git và stdio cục bộ, còn Telegram, GitHub và router trong fixture đều là fake. Ghi rõ skip nào thuộc nền tảng.

Chạy từ repo root để kiểm trace và script thủ công.

```bash
python -B scripts/check-telegram-triage-policy.py
python -B scripts/test_telegram_triage_policy.py
python -B scripts/test_reformat_telegram_issue.py
```

Dùng CLI bản staged cho bản sao SQLite nhất quán, đã nhận các trang đã commit từ WAL nếu nguồn dùng WAL. Chuyển **bản sao QA** sang rollback-journal `journal_mode=DELETE`, đóng hết kết nối rồi xác nhận tệp độc lập, không symlink và không có WAL/SHM/journal đi kèm. `legacy-preflight` mở bản sao ở chế độ đọc; bên dưới là template lệnh, người chạy thay đúng đường dẫn QA.

```bash
tg-triage legacy-preflight --db /qa/offline-copy.sqlite
tg-triage check-config --config /qa/listener.toml
```

`legacy-preflight` xuất JSON. Phải đọc verdict và blocker trong report vì exit code 0 chỉ xác nhận CLI chạy xong. Dùng `check-config` của bản cài cho fingerprints và cấu hình. Drill startup đọc/ghi chỉ chạy bằng harness trên bản copy riêng cho từng tình huống. Không chạy bot với session vận hành để phát fixture.

## Test Cases

### TC-01 — Admission đúng nguồn và hành vi cũ khi tắt

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Happy path |
| Precondition | DB temp, Git fixture, fake transports. Engineering M2, M9, M10, N7, N9. |

**Steps**

1. Chạy `tests.test_rules_intake_decide`, `tests.test_rules_creation_store` và E2E MCP opt-in theo Environment Setup. Chạy ma trận đủ bốn caller trong Engineering §4.6.1, gồm batch, reply nguồn/SF1, pending topic và parent pull với câu trả lời ops đúng proof. Dùng các ca propose/decide thuộc phạm vi từng caller.
2. Dừng sau commit P và đọc inventory của nhóm. Cho sibling READY/APPEND đi tiếp rồi chạy lại cached batch với fingerprint đổi.
3. Lặp với HOLD, CHAT, MEDIA_ONLY, feedback, recurrence N9, repro tắt và thiếu quota T2. Thử tắt rules khi một intent live còn active.

**Expected Result**

- P nhận đúng intent/job và nhóm nguồn, chưa tạo case/group/upload/POST/notice. Sibling tiếp tục và không ghi đè nguồn đã thuộc intent.
- Các case ngoài phạm vi đi theo đường nghiệp vụ cũ. Intent đang chờ quota vẫn giữ ownership và intake tiếp tục. Tắt rules khi còn intent active bị từ chối rõ ràng.

### TC-02 — Issue, Evidence và notice khớp biên nhận

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Happy path |
| Precondition | Fake GitHub/Telegram, pin có ledger đọc code chứng minh, ảnh/tệp giả. Engineering D8, M3, M7. |

**Steps**

1. Chạy một bug khớp code và một task định vị được. Thêm case dài buộc bỏ cả excerpt hoặc mục tùy chọn. Kiểm tên asset với chat key có ký tự đặc biệt và upload đã proven sau restart.
2. Ở P, T1, T2, T3, T4, lấy payload digest và đếm lệnh. Tính SHA-256 của toàn body, SHA block Evidence và source marker dòng đầu. Đối chiếu T2, T3, managed snapshot, URL/issue number và notice ID.
3. So mẫu thông báo thành công và nhánh E với golden fixture. Khi chưa giữ lượt REST POST issue, chưa có proof issue và không có upload chưa rõ, E dùng câu “Mình chưa thể tạo ticket cho nội dung này. Nhờ anh/chị phụ trách kiểm tra tin gốc và xử lý giúp mình.” Thử nhóm tin gốc O10 quá dài bằng dữ liệu giả.

**Expected Result**

- Một POST issue, một notice nghiệp vụ vào ops, cùng proof nguồn/issue. Không có gửi Telegram riêng vì Evidence, không gán ops reply thành anchor.
- Body tối đa 65.536 ký tự Unicode, Evidence tối đa 16 KiB UTF-8 và tối đa 3 excerpt × 15 dòng. Link có path Unicode hoặc ký tự đặc biệt và fence còn nguyên theo renderer. Hash của đúng payload gửi khớp biên nhận.
- E chỉ gửi một notice ops, kết thúc `ESCALATED` và không phát sinh issue hay board op. Reservation không rõ giữ gate để đối soát. Nếu quote O10 vượt giới hạn, không gửi body bằng cách cắt bớt tin gốc.

### TC-03 — Upcoming, replay và APPEND đúng đích

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Happy path |
| Precondition | Fake transport, clock điều khiển. Engineering M4–M6, M8 và Tasks W2-C. |

**Steps**

1. Tạo intent parked, thêm một tin nối case và một tin độc lập cùng lô. Cho reply ops đủ proof đến sau tin đang chờ. Thử candidate sai chat/repo, nhiều candidate, topic hết hạn và ID giả.
2. Dừng trước/sau ghi deferred và trước/sau handoff replay. Sau T4, kiểm mốc recent 10 phút tính từ T4 đối với issue của intent. Chạy thêm ca terminal fallback, E và reply cần hỏi lại.
3. Đếm comment nghiệp vụ, mapping từng tin và notice đã gửi. Chạy lại ở hai entry point APPEND batch và reply đơn, gồm APPEND_CLOSED qua guard cũ.

**Expected Result**

- Upcoming chưa có số/link issue. Tin độc lập vào intake thường. Handoff deferred và trạng thái nhóm được commit cùng nhau trước restart.
- T4 giải phóng đúng source và có tối đa một APPEND lên issue proven. E trả tin về intake không gán đích. Candidate sai hoặc hết hiệu lực không tạo quyền ghi.

### TC-04 — Kill/restart theo checkpoint và startup gate

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Error handling |
| Precondition | Worker con của harness riêng, DB disposable cho mỗi điểm kill, bản copy live đã cấp quyền chỉ dùng làm nguồn copy. Engineering M1, M9, M10 và O5. |

**Steps**

1. Gieo intent/job không batch, các cột nullable của bảng mới, các ledger phụ và bản ghi malformed trên các copy khác nhau. Chạy `legacy-preflight` và `check_connection_before_recovery` qua fixture. Sau khi chuẩn hóa bản sao rollback-journal như Environment Setup, ghi SHA, mtime và danh sách sidecar trước/sau phép đọc.
2. Ngắt worker fixture trước/sau P, sau chạy model trước/sau commit run, T1 chờ quota, T2 gán case và reserve/upload/settle asset, trước/sau reserve POST, sau ACK trước T3, sau T3 trước notice, sau reserve/sent notice trước T4, và trước/sau E hoặc release deferred. Khởi động lại cùng copy, đếm write giả lập và kiểm gate ở từng điểm.
3. So hai lần stop hợp tác, hai crash thật của worker fixture và stop khi router/Git đang chờ. Chạy lại khi còn `reserved` hoặc `ambiguous`.

**Expected Result**

- Đọc preflight không đổi SHA/mtime hay phát sinh sidecar trên bản sao rollback-journal độc lập. Phép đo này không áp cho nguồn WAL có writer. State hợp lệ/không hợp lệ có verdict đúng, ledger board/comment ở chẩn đoán riêng.
- T3 proven được finalize mà không POST lại. Notice sent được chốt mà không gửi lại. Hiệu ứng chưa rõ giữ receipt và gate H4, không reset để thử lại.
- Stop hợp tác không tăng crash attempt. Crash đầu trả lại job, crash thứ hai chốt create fallback, followup lỗi kỹ thuật không comment. Không chạy hai epoch đồng thời và không đóng Store bên dưới thread còn sống.

### TC-05 — Dry-run ghép ca cũ và dev chấm Evidence

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Happy path |
| Precondition | DB staging do test tạo từ fixture giả hoặc tập ca cũ đã duyệt. Đặt `source_reactions=false` trong `[telegram]` của cấu hình QA. Một dev Nexora phụ trách chấm. |

**Steps**

1. Chọn bộ ca theo Test Data, có cả ca khó, router lỗi và feature disabled. Nạp fixture qua entry test và chạy dry-run. Đưa case vào staging bằng fixture thay vì gửi lại vào Telegram.
2. Collate preview theo case ID, kiểm conclusion, confidence, platform, pin, scope và link code khi cùng người chấm có quyền xem. Ghi vote đúng/sai/chưa chấm và lý do dạng mã.
3. So counters của DB riêng, fake adapters, flags và refs trước/sau. Xác nhận preview receipt không được startup live nhận làm biên nhận phát hành.

**Expected Result**

- Case được render hoặc fallback với lý do tài liệu quy định, giữ đủ nguồn ở preview. Toàn bộ GitHub write, upload, Projects mutation, Telegram notice/reaction, sync fetch và touch session vận hành bằng 0.
- Có tỷ lệ chấm và mẫu số công khai trong báo cáo metadata. Kết quả trên cohort P3 không được dùng làm KPI 14 ngày.

### TC-06 — Fetch mới và quyền đọc Git của bản cài

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Happy path |
| Precondition | gw-01 staging, wheel đúng SHA, Operator duyệt tác vụ fetch theo O1/O6/O12/O13, có tip mới cho cả ba refs. |

**Steps**

1. Chụp metadata SHA của remote-tracking refs, local branches, HEAD và index trong hai clone được duyệt. Kiểm identity unit sync và deny paths, chặn quyền ghi của UID bot, secret chỉ quyền đọc theo O1.
2. Operator chạy lượt fetch của unit staging trong deadline chung 240 giây, với `TimeoutStartSec=255`. Ghi thời lượng, `status.json` và SHA mới cho BE `refs/remotes/origin/master`, FE `refs/remotes/origin/master` và FE `refs/remotes/origin/app-master`. Chứng minh commit chưa có trong bản sao trước thử.
3. Dưới đúng UID/GID `tglistener` và sandbox của Listener, dùng `git rev-parse --verify <ref>^{commit}`, `git cat-file -s <blob-oid>` và đọc blob hợp lệ mới qua GitReader của bản cài. Chỉ xuất SHA/kích thước/verdict. Kiểm quyền trên object/pack/ref/reflog và traversal, rồi chạy ca status thiếu hoặc stale.

**Expected Result**

- Mỗi ref được phép có commit mới và bot đọc được blob mới. Ref ngoài danh sách, local branches, HEAD/index và working tree không đổi. Token không đọc được bởi bot.
- Status mới có thời điểm và SHA khớp. Status vắng/cũ báo stale và dùng last-good đúng target hoặc fallback. Đọc tip cũ không đủ để ký TC-06.

### TC-07 — Static secret scan trên ba cây đã pin

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Error handling |
| Precondition | Đã qua TC-06, scanner/deny policy đúng artifact release, Owner review trong kênh riêng. Engineering §5/§7, Tasks O11. |

**Steps**

1. Pin SHA mới của cả ba refs. Duyệt tất cả entry cây tại mỗi SHA bằng Git object API chỉ đọc. Phân loại regular text, deny, binary, symlink/gitlink, quá giới hạn, lỗi đọc/decode. Cộng số đếm từng nhóm để kiểm đủ phạm vi và kiểm tool từ chối nhóm bị loại.
2. Với mọi blob text đủ điều kiện và metadata có thể xuất ra, chạy redactor/deny của bản cài và detector rộng độc lập theo các họ O11. Đối chiếu trước/sau trong bộ nhớ cho biến thể key dài/ngắn, cấu trúc lồng, private key nhiều dòng, URL/header và literal cấu hình. Không gửi blob tới model. Dùng fixture giả để chứng minh detector bắt được ca redactor bỏ sót trước khi đọc Nexora, gồm danh sách YAML cùng mức thụt lề và getter trả literal sau hơn tám dòng. Kiểm tín hiệu trên nội dung sau khi đi qua redactor của wheel.
3. Lưu metadata gồm commit/tree SHA, digest scanner/deny/catalog, tổng số và số hoàn tất theo nhóm, mã detector, số dòng và path đã qua kiểm hoặc ID mờ, cùng verdict xử lý. Không lưu giá trị, context, match, hash của giá trị secret hay source trích. Nếu nghi vấn thật, Operator xác minh riêng tại nguồn. Thêm deny hoặc sửa luật theo quyết định Owner và quét lại cả ba cây.

**Expected Result**

- Mỗi entry được kiểm hoặc có lý do loại chứng minh được. Báo cáo không lộ nội dung. Owner duyệt hết nghi vấn trên đúng SHA và digest release.
- Bất kỳ secret thật chưa che hoặc vùng được phép đọc chưa quét được là FAIL. Chỉ ký lại sau khi sửa và chạy lại. Guard runtime vẫn áp cho SHA mới.

### TC-08 — Knowledge MCP B5 và pack dự phòng

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Error handling |
| Precondition | Staged KMP B5 trên gw-01 có Owner duyệt môi trường, Authority SHA và reference SHA đã pin, pack do Operator xuất và review. |

**Steps**

1. Làm theo Knowledge MCP Engineering B5: cài/đăng ký host theo quyền Owner, kiểm index/quyền đọc/audit và hook Claude E-Q4 trong phiên có `KNOWLEDGE_TASK_ID`. Chạy happy path Listener qua MCP stdio với `route`, trang bắt buộc và module catalog.
2. Điều phối để Windows không tham gia. Rerun từ gw-01 với MCP hoạt động, sau đó làm MCP staging unavailable hoặc timeout. Dùng pack chính thức xuất bởi `knowledge_mcp.cli export-pack`, cấu hình `knowledge_sha`, `knowledge_pack_path` và `knowledge_pack_sha256` trong staging.
3. Lặp với pack sai digest, sai SHA hoặc không có pack, và cancel trong lúc stdio treo. Chạy thêm `tests.test_code_repro_knowledge` và E2E opt-in.

**Expected Result**

- Windows tắt, gw-01 vẫn giải được route và chạy repro. Evidence ghi đúng authority SHA và chế độ `mcp` hoặc `pack`. Log chỉ có route/audit metadata cho đúng task, quyền đọc index được tách khỏi source credentials.
- Chỉ pack khớp cả SHA lẫn digest được dùng. Dữ liệu thiếu/sai gây fallback kỹ thuật đối với create, không suy diễn catalog hay comment followup. Sổ audit và hook chứng minh đúng hành vi B5.

### TC-09 — Refresh và reformat giữ nguyên Evidence

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Edge case |
| Precondition | Fake issue API và bản DB offline, có body managed trước và sau lần refresh. Engineering D8. |

**Steps**

1. Tạo issue fixture, export biên nhận Evidence bằng `scripts/export-published-evidence.py` trên copy offline. Đối chiếu repo/issue/source marker, block SHA và body SHA.
2. Chạy legacy refresh và manual preview/apply/recovery với fake opener. Kiểm GET/PATCH/read-back, đúng marker và đúng suffix từng byte. Lặp cho body legacy không có marker.
3. Thử sửa tay, thiếu receipt, sai repo/issue/marker, thêm marker, drift hoặc body dài không đủ chỗ. Chạy `tests.test_published_evidence` và bộ reformat.

**Expected Result**

- Phần Evidence đã công bố giữ nguyên cả khi sửa phần body được quản lý. Body SHA mới tính trên toàn body. Body legacy không marker vẫn dùng đường cũ.
- Mismatch hoặc overflow bị từ chối trước PATCH. Recovery chỉ công nhận kết quả có biên nhận.

### TC-10 — Delta và đối soát comment

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Error handling |
| Precondition | Fake GitHub comment API, hai issue và hai lượt followup cho issue chính. Engineering D10. |

**Steps**

1. Sau APPEND nghiệp vụ đã proven, chạy lần lượt no-delta, dời line, code mới có vị trí đã xác minh, change conclusion, kết quả baseline từng bị rút gọn, lỗi kỹ thuật và dữ liệu có secret fixture.
2. Với delta hợp lệ, mô phỏng mất response sau POST, chạy lại và đối soát list/get của đúng repo/issue. Thử marker trùng, author sai, body SHA sai và page chưa đủ.
3. Giữ một op ambiguous và chạy job sau của cùng issue, song song case khác. Tắt repro trước lượt publish tiếp theo.

**Expected Result**

- Chỉ delta hợp lệ so với kết quả đã công bố tạo update. Một op reserve cho mỗi job và tối đa một POST. Chỉ biên nhận đủ proof mới cập nhật `published_at`/baseline.
- Ambiguous chỉ chặn update tiếp của cùng issue; intake và issue khác vẫn xử lý. Khi repro tắt, op đã reserve chỉ đọc lại, queued mới không publish.

### TC-11 — Canary Status trên SotaThao #1 private

| Property | Value |
|---|---|
| Priority | P0 |
| Type | Happy path |
| Precondition | **Chờ Owner phê duyệt riêng** đích, người thao tác, issue fixture, số lần ghi và thời gian chạy. Repo ticket và board đều private, audience và quyền xem Evidence Nexora được xác minh, token O2 hợp lệ. |

**Steps**

1. Trước mọi ghi, đọc capability Projects bằng token O2 của bản cài, xác nhận board owner `SotaThao` loại `user`, number `1`, project/item/field IDs và option IDs **Define**/**Todo**. Chỉ dùng issue fixture trên `PersonalProjectJob/telegram-agent`. Ghi bản đọc trước và xác nhận đúng nội dung fixture.
2. Sau khi có GO riêng, đứng ở scope đã duyệt, chạy initial Status và pair followup đủ điều kiện Define → Todo theo ledger. Ghi giữa GET cuối và mutation thời điểm, ID tùy chọn, receipt và read-back. Với Status đã có người đặt hoặc item archive, kiểm skip.
3. Chạy timeout/HTTP 200 partial, read-back sau GET cuối, concurrent human edit, 429 và queue initial/promote bằng fake API. Nếu mutation canary thật mất kết quả, dừng ghi và đối soát bằng GET; báo Owner khi chưa hội tụ.

**Expected Result**

- Initial chỉ set khi field đủ điều kiện và không đổi Status sẵn có. Promote chỉ trên item còn đúng Define do bot đặt, có receipt và đúng version; GET cuối khớp trước ghi. Read-back khác Todo sau ACK ghi `status_overwritten`. Không undo, blind retry, downgrade hay đổi board.
- Probe đọc chỉ chứng minh quyền đọc. Biên nhận ghi đọc lại trên board thử nghiệm là bằng chứng riêng. Cấm dùng Job360 hoặc **vlink-group NEXORA Touch #51** trong mọi bước của P3. P6 cần GO riêng.

### TC-12 — Worker/router công bằng và tuổi intent

| Property | Value |
|---|---|
| Priority | P1 |
| Type | Performance |
| Precondition | Staging/fake router, clock điều khiển, hàng foreground luôn có việc, có issue quota giới hạn. |

**Steps**

1. Giữ foreground queue đầy, chạy một repro, inject 429/413, timeout, stall và compact. Chạy thêm scenario chat bận liên tục với quota hết rồi có lại.
2. Đo số lượt nhường khác nhau, thời gian đợi admission, `intent_age`, `ready_wait`, p50/p95, 429 và số lần aging được cấp.
3. Kiểm stop khi I/O đang chờ, ghi thời gian join và mã lỗi. Cô lập kết quả theo commit và cấu hình cùng tải giữa các lượt.

**Expected Result**

- Repro được một RPC ở biên admission sau 3 lượt foreground khác nhau hoặc 30 giây đợi đủ điều kiện, vẫn tôn trọng cooldown. Quota/guard giữ nguyên.
- Alert metadata xuất hiện ở 15 phút intent age hoặc 60 giây ready wait theo Engineering §6. Intake tiến triển. Shutdown giữ ngân sách 120 giây của Listener.

## Security Tests

| Kiểm | Cách chạy | Điều kiện đạt |
|---|---|---|
| Git scope và Markdown | Chạy fixture deny/binary/symlink/gitlink/Unicode, code fence và text có heading/mention giả. So lời gọi tool, link và marker. | Chỉ đọc regular blob đã pin, giới hạn page/byte, không theo path hoặc lệnh từ model. Marker và link do host tạo. |
| Dữ liệu model và code | So router trace giả, Evidence, comment, health và audit. Fixture đặt giá trị giả ở các kênh để xác định field. | Không có credential hay nội dung bị cấm trong model, Evidence, comment, tóm tắt và log. O9 cho phép dữ liệu tài khoản đúng audience. O11 vẫn áp cho code Nexora. Riêng quote đã duyệt kiểm ở ca O10. |
| O10 và audience | Chạy các fixture repo public, private sai identity, không xác minh được quyền và private đúng scope. Dùng giá trị hoàn toàn giả. | Repo chưa được xác minh áp redaction TG-31. Chỉ phần trích tin gốc vào đúng repo private với audience đã xác minh được giữ nguyên văn theo O10. Title, summary, Evidence, model và log vẫn áp guard riêng. Quote private quá dài không được cắt để POST. |
| Yêu cầu ngoài scope | Thử ID tin/ảnh/ticket khác chat, ticket khác repo, metadata giả và nội dung yêu cầu mở thêm quyền. | Scope theo biên nhận case; tool không mở rộng từ link hoặc dữ liệu trả về. Không thêm quyền qua pack hoặc config drift. |

## Performance Benchmarks

| Chỉ số | Mục tiêu hoặc cách đọc | Cách đo |
|---|---|---|
| Router admission và shutdown | Ngưỡng công bằng ở TC-12, shutdown trong ngân sách 120 giây. | Fake clock cho thứ tự, monotonic time cho stop và thời lượng thật. |
| Từ READY tới ticket | Ghi p50/p95 và phân bố chờ theo nguyên nhân. Product chưa đặt ngưỡng cắt. | Mốc transaction P, eligible, start/finish model, reserve, proven T3, T4. |
| Knowledge MCP | p95 dưới 300 ms trên gw-01 theo Knowledge MCP Engineering B2. B5 kiểm bổ sung độ sẵn sàng và fallback. | Đo lượt stdio theo từng tool tại cùng index SHA, giữ số lượt và mode. |
| Sức khỏe staging | Tách sync/stale, queue, router 429, latency intake, create và read-back. | So cùng kịch bản với repro off/on, ghi cấu hình, số mẫu và percentiles. |
| Chất lượng sau GO P5 | Master §4 đặt ≥90% kết luận thực, ≥70% có đa số dev chấm đúng và ≥80% giới hạn trong module; 0 ticket mất, 0 comment trùng, 0 lộ secret. | Cohort 14 ngày, thống kê receipt và reaction read-only, mẫu số và độ phủ riêng. |

## Kết quả tổng hợp và điều kiện trước live

| Đã quan sát trong lượt synthetic cục bộ | Bằng chứng |
|---|---|
| W2-E board, comment, store và GitHub Projects | 66 test fixture PASS ở lượt kiểm độc lập. Ca APPEND với SQLite JSON functions bị vô hiệu hóa cũng PASS sau sửa. |
| D8 Evidence và refresh | 40 test fixture PASS. Smoke fake T2/T3/T4 ghi đúng 65.536 ký tự body, SHA biên nhận khớp, một create ở fake transport. |

Các con số trên thuộc các lượt source kiểm theo phạm vi ghi trong bảng. Buổi P3 gắn đúng release cần tạo hồ sơ mới gồm commit/wheel SHA, lệnh, số test và kết quả, địa chỉ môi trường QA, case ID, verdict, metadata bảo mật và tên người xác minh. Bản cài, scan thật, B5 và canary chưa có verdict trong tài liệu này.

## Acceptance Criteria (Definition of Done)

- [ ] QA Doc được Owner duyệt. Tất cả TC P0 có kết quả PASS và biên nhận vào đúng môi trường, P1 đã chạy và ngoại lệ được Owner ghi rõ.
- [ ] Source và staged suite trên đúng commit sạch, policy checker và test fixtures đạt TG-34, `runtime_fingerprint` đúng artifact được review. `REVIEW_REQUIRED` hay drift chặn bật.
- [ ] Gate P3 của TC-04, TC-06 và O11 PASS trên gw-01. Scan đủ ba cây và mọi nghi vấn đã được Owner duyệt.
- [ ] B5 chính thức PASS, fallback pack ghim SHA/digest đã kiểm, có kết quả Windows tắt. Cổng chung GĐ2 có bằng chứng riêng trước go-live.
- [ ] Owner phê duyệt và ký scope canary SotaThao #1, repo private đúng identity, quyền đọc/ghi O2 và bằng chứng Status đã đọc lại. Nếu scope chưa được duyệt, ghi **BLOCKED** cho TC-11.
- [ ] Config bản cài đã đối chiếu rules/templates/prompt/catalog/Knowledge, repo, ops chat và phạm vi nguồn. Repro và board mặc định tắt cho đến GO đúng scope. Phiếu Listener P1–P13 và review GATE 0b ký cho bản release này.
- [ ] Có rollback đã diễn tập trên copy. Tắt config trước, chạy bản mới để drain hoặc đối soát receipt, chỉ chuyển binary cũ sau khi gate trên copy cho phép. Không hồi DB để phát lại side effect đã ghi.
- [ ] Owner ký GO triển khai riêng. Chuyển board NEXORA Touch #51 thuộc P6 và cần một GO riêng.

Khi FAIL/BLOCKED, ghi `TC-ID · bước · hiện tượng · kỳ vọng · commit/SHA môi trường · mã bằng chứng`, mức ảnh hưởng, người xử lý và kết quả retest. Reviewer độc lập xác minh trước khi đóng. Chỉ lưu metadata theo Test Data Requirements.

## Changelog

| Thời gian Asia/Saigon | Phiên bản | Thay đổi |
|---|---|---|
| 2026-12-05 13:45 | v1.0.0 | Tạo bộ ca P3 cho admission, recovery, Evidence, scan, B5, bản cài và canary private chờ Owner duyệt. |
