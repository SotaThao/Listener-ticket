# Telegram triage — hướng dẫn agent tiếp nhận

Owner quy trình/data/state: **AlexChu**. Executor (Codex, Gemini/Antigravity, Claude…) chỉ là runtime tạm thời. **Đọc [`AGENT.md`](../AGENT.md) ở gốc repo trước tiên** (quy tắc cấm tệp/thư mục `*test*` và ưu tiên Markdown + Agent thay vì viết script Python mới). File này chỉ dẫn đường cho việc đọc/sửa listener và log GitHub ticket; không phải nguồn quy tắc thứ hai, không thay quyền hoặc quy trình harness của repo. Runtime không load file này.

## Trước khi làm bất cứ việc gì

0. **Việc đang dở:** ranh giới repo #2178 (repo chỉ giữ tính năng log ticket). Đọc [Bàn giao §0](../Docs/04-tasks/listener-scope-cleanup-2178_plan_261116_v1.0.0.md#0-bàn-giao--đọc-mục-này-trước-cập-nhật-2026-11-16): PR đang mở, thứ tự merge → wheel `agentfleet-common` → preflight → deploy, đợt 3 (gỡ engine cũ), câu hỏi mở và bẫy đã gặp. `ai_transport` / `model_lock` không còn trong `tg_triage`: chúng thuộc package `agentfleet-common` ở repo AgentBuilder.
1. **Xác định vai của mình** trong [`rules/roles.md`](rules/roles.md) · bảng `actors`. Chưa được Owner giao vai trong phiên ⇒ bạn là `AGENT`, kể cả khi là model mạnh.
2. **Tra quyền** của việc sắp làm ở bảng `actions` (A01–A27): `ALLOW` làm; `ASK_OWNER` chỉ làm khi có **đồng ý của Owner trong phiên** đúng định nghĩa trong `roles.md` (nêu đúng việc, gửi trong cuộc trò chuyện hiện tại, trích nguyên văn vào báo cáo); `DENY` hoặc không có trong bảng ⇒ không làm.
3. Gặp điều kiện ở bảng `stop_and_ask` (S1–S7) ⇒ dừng, báo Owner kèm bằng chứng.
4. **Bật bot, cài bản mới, đổi config máy chạy**: chỉ khi phiếu trong [`rules/preflight.md`](rules/preflight.md) là `GO` (P1–P13 đã ký). Đang chạy mà gặp H1–H7 ⇒ dừng bot theo bảng `halt`. Hiện trạng: `GO` từ 2026-11-06 cho release `064e1c8` (rules mode, lọc trước review PR, tin chỉ có link là CHAT, tin chỉ có từ xã giao là CHAT, giao việc nội bộ có `@tên` là CHAT, "báo giùm em" không tính là việc, giới hạn gửi model 24.000 byte, `source_reactions=false`); bản cài hoặc config mới cần phiếu mới.

## Nguyên tắc nền (Owner, 2026-10-29)

Mọi quyết định của bot phải dựa trên **file markdown cụ thể với trạng thái liệt kê cụ thể**. Với `authority = "propose"` (mặc định), model trích dữ kiện và code áp quy tắc. Thiết kế `authority = "decide"` yêu cầu `mode = "live"`. Code giữ bộ lọc đầu vào, trợ lý trả `decide/v1` cho phần còn lại, rồi code kiểm bằng chứng, quyền, mẫu phản hồi và thực thi. Xem [quy tắc nạp luật §5](rules/README.md#5-phần-nào-gửi-cho-model-phần-nào-không) để biết trạng thái triển khai. Ba lớp file, mỗi lớp một việc:

| Thư mục | Quyết định gì | Bot đọc lúc chạy? |
|---|---|---|
| [`rules/`](rules/README.md) | **Làm gì**: tạo ticket / hỏi / bỏ qua (bắt đầu từ README: quy tắc nạp rules vào bot và model). Riêng `roles.md`, `preflight.md`: quyền và cổng bật cho người + Agent | Khi opt-in được bật, đọc sáu file quyết định ACTIVE; không đọc `roles.md`, `preflight.md` |
| `templates/github-ticket/` ([hướng dẫn](../Docs/templates/github-ticket/README.md)) | **Nói gì, trình bày ra sao**: form ticket, comment, câu reply (TG-33) | Có |
| `prompts/` (vd [autonomous.md](prompts/autonomous.md)) | **Model trích dữ kiện thế nào** | Có |

Khi sửa hành vi: tìm đúng file quy tắc/template trước; không thêm quyết định mới vào prompt hay vào code nếu nó thuộc về `rules/`. Thiết kế đích và thứ tự làm: [Kế hoạch](../Docs/04-tasks/telegram-triage-noissue_tasks_261029_v1.0.0.md) §0; sequence: [tài liệu luồng](../Docs/01-product/telegram-triage-noissue_business-flow_261028_v1.0.0.md).

## Đọc trước khi xử lý

0. [Overview và bàn giao](../Docs/00-master/telegram-triage-noissue_overview_261027_v1.0.0.md) (phạm vi, thuật ngữ, quy trình theo loại việc) và [Rulebook](../Docs/01-product/telegram-triage-noissue_rulebook_261027_v1.0.0.md) (rule MUST/MUST NOT, bảng quyết định, ví dụ chuẩn). Agent yếu: chỉ làm điều Rulebook cho phép rõ ràng, còn lại dừng và hỏi Owner.
1. [Business DOCS — nguồn nghiệp vụ duy nhất](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md): **Bảng quyết định hiện hành**, **TG-01…TG-33**, **Vòng đời ticket**, **Ticket đã đóng**, **Quy trình điều tra bắt buộc**, **Tiêu chí bàn giao**. Đọc toàn bộ ngữ cảnh của rule, không hành động chỉ từ tên mã.
2. [THINKING engineering/research](../Docs/02-engineering/telegram-triage-noissue_thinking-research_261015_v1.0.0.md) và [QA acceptance](../Docs/03-qa/telegram-triage-noissue_qa_261015_v1.0.0.md): phân biệt hành vi đã triển khai với đề xuất, và tiêu chí bằng chứng.
3. [Hướng dẫn listener](README.md): cấu hình, dry-run, drift check, trace chỉ đọc, reformat ticket.

Tài liệu Worker Agent Fleet không còn trong repo này (repo chỉ chứa tính năng log ticket). Code còn ghi "Assistant definition 12.x" là tham chiếu lịch sử; riêng §12.11 ("chỉ log ticket khi được tag") **đã lỗi thời**: TG-08 hiện hành không cần tag. Xung đột thì Business DOCS thắng.

## Khi phân loại và log ticket

- **"Đủ rõ" — tạo ticket hay hỏi** (TG-07, TG-08, TG-09, TG-12): tra bảng, không tự suy diễn.
  - Trạng thái nền: [`rules/states.md`](rules/states.md) (`READY`, `APPEND`, `NEED_INFO`, `MEDIA_ONLY`, `CHAT`, `HOLD`). Bản [DRAFT](rules/drafts/decide-v1/states.md) ghi thêm các trạng thái mà executor hỗ trợ qua các luật mở rộng.
  - Dữ kiện cần có, khi nào một trường được tính là CÓ (V1–V4, chuẩn hóa N1–N5, cụm chung chung): [`rules/facts.md`](rules/facts.md).
  - Quyết định: bảng I1–I3 (intent, command thắng model) và R1–R13 (đọc từ trên xuống, dòng đầu khớp thắng) trong [`rules/readiness.md`](rules/readiness.md).
  - Hỏi gì khi thiếu: [`rules/questions.md`](rules/questions.md). Bot nói ở đâu: [`rules/channels.md`](rules/channels.md) — **group gốc chỉ có reaction**, mọi tin chữ của bot ở group xử lý chung.
  - Ca mẫu đối chiếu X1–X25: [`rules/examples.md`](rules/examples.md). Trả lời "ca X xử lý thế nào" phải nêu mã luật đã khớp (vd `I2+R9`).
  - Sáu file quyết định đã ACTIVE theo Owner; cấu hình mẫu vẫn mặc định tắt. Bot trên gw-01 chạy rules mode theo GO 2026-11-04. Khi flag tắt, bot theo hành vi cũ; khi bật mới dùng rules và group xử lý.
- Gom/tách theo ngữ nghĩa và Reply thật; không gộp vì cùng sender, thời gian hay từ khóa. Ảnh, caption, reply phân tích chung một gói (TG-05, TG-06, TG-15).
- Ticket đã có: open thì bổ sung; closed thì theo bảng **Vòng đời ticket** và **Ticket đã đóng**. Không tự reopen/đóng, không tạo trùng.
- Repo, URL, nhãn, permission do config/code quyết định; model hoặc agent không tự chọn (TG-17, TG-31).
- Reserve trước POST. `reserved`/`ambiguous` không tự retry, nhờ Owner kiểm repo; notice không tự resend (TG-24, TG-26).
- Phản hồi theo mẫu TG-11, xưng hô theo TG-28/TG-29; không đoán giới tính từ tên/ảnh.

- Soạn ticket/comment thủ công: theo đúng khuôn trong [Template log ticket](../Docs/templates/github-ticket/README.md); không tự chế heading, nhãn hay thứ tự mục.

## Khi sửa ticket đã log hoặc debug

- Chuẩn hóa lại nội dung ticket theo quy trình Markdown tại [`scripts/AGENT-RUNBOOKS.md`](../scripts/AGENT-RUNBOOKS.md#2-chuẩn-hóa-nội-dung-github-issue--xuất-báo-cáo-evidence): xem trước → đối chiếu source marker + nội dung hiện tại → cập nhật khi có duyệt → đọc lại. Không tạo ticket mới để chữa ticket cũ (TG-27).
- Database live mở `mode=ro`, không khởi tạo `Store`. Lần chuỗi tin → case/group → root → job → operation → issue/notice theo **Quy trình điều tra bắt buộc**; báo cáo theo **Tiêu chí bàn giao**, ghi rõ phần chưa xác minh.
- `planned`/`reserved`/`ambiguous` không phải bằng chứng side effect thành công. Không reset reservation để ép retry.
- Không xuất session Telegram, config chứa thông tin xác thực hay nội dung hội thoại riêng tư vào log, issue hoặc báo cáo công khai.

## Khi sửa code hoặc prompt

- Tuân thủ [`AGENT.md`](../AGENT.md): **không tạo/commit thư mục `*test*` hay tệp `*.test.*`/`test_*.*`**; **ưu tiên viết hướng dẫn Markdown cho Agent thay vì thêm script Python mới**.
- Đổi semantics phải cập nhật Business DOCS cùng lượt. Chạy `python scripts/check-telegram-triage-policy.py` và `python -m compileall -q listener/src deploy scripts` từ repo root; hash khớp không chứng minh đúng nghĩa.
- Mẫu ticket/notice đóng gói trong `listener/templates/github-ticket/`; sửa qua PR và release, chạy `check-config` và so sánh fingerprint (TG-33).
- **Đổi quy tắc quyết định** (`rules/`): theo [`rules/README.md`](rules/README.md) §8 — tăng `version` trong header, thêm/sửa ví dụ trong `examples.md` cho mọi luật bị đổi, kiểm tra bằng `check-config` và `scripts/build-assistant-pack.py --check`, cập nhật Business DOCS; chỉ chuyển `DRAFT → ACTIVE` khi Owner duyệt. Không đưa quyết định vào prompt hay code nếu nó thuộc về `rules/`; model chỉ nhận phần §5 của `rules/README.md`.
- Không replay tin cũ, không tạo issue/notice thật để kiểm thử: dùng dry-run và quy trình trong [`scripts/AGENT-RUNBOOKS.md`](../scripts/AGENT-RUNBOOKS.md) (TG-32).
- Offline PASS không chứng minh installed/live PASS; deploy lên `gw-01` cần evidence release, `check-config` và service readback riêng.

## Giới hạn quyền

Quyền chi tiết: [`rules/roles.md`](rules/roles.md). Không tự commit, push, deploy hoặc tạo GitHub issue chỉ vì có checklist trong tài liệu; thực hiện theo yêu cầu Owner và quyền đã được xác lập trong phiên. Task code đi qua `/dispatch`; việc đụng GitHub write hoặc production thuộc GATE 0b.
