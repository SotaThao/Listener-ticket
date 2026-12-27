---
type: doc
title: "Engineering GĐ3 Nexora · Từ đề xuất sửa đến phản hồi Telegram"
status: current
area: platform
created: 2026-12-26
owner: AlexChu
---

# Engineering GĐ3 Nexora · Từ đề xuất sửa đến phản hồi Telegram

## Thông tin tài liệu

- Mã tính năng `noissue` · phiên bản `v1.0.1` · ngày 27/12/2026.
- Nhánh Listener `feat/noissue_nexora-gd3` · mã nền `c8d6bebca6277164aecaf259c47da2f00a4f3c29`.
- Thiết kế theo quyết định ngày 26/12. Chưa cài hay cấp quyền.

## 1. Luồng và căn cứ

**Đã chốt.** Giai đoạn 1 (GĐ1) lập phiếu GitHub trong kho máy chủ (BE) `vlink-group/vlink-nexora`, kể cả lỗi giao diện (FE) ở `vlink-group/vlink-nexora-fe`. GĐ2 phân tích. Chủ dự án duyệt tệp trên trang quản trị (Admin). GĐ3 giao trợ lý tự động (Agent) sửa bản sao riêng của một hoặc cả hai kho. Cấm thay đổi cấu trúc dữ liệu bằng Entity Framework (EF).

Mỗi kho sửa có **một nhánh từ `master`, hai yêu cầu gộp mã (PR) dạng nháp**. Không chép riêng từng lần ghi mã sang nhánh khác. Sau khi kiểm tại máy và mở PR, làm theo thứ tự sau.

1. Duyệt gộp BE vào `staging` (môi trường thử). Đợi BE chạy đúng bản rồi mới duyệt gộp FE. Agent kiểm cả tình huống.
2. Thử đạt mới duyệt từng PR vào `master` (môi trường thật). Cũng đợi BE chạy trước FE. Agent kiểm lại trang thật.
3. Trả lời tin gốc một lần. Bỏ qua kho không sửa. Thiếu bằng chứng ở đâu thì dừng ở đó.

**Đã đối chiếu trong mã.** Với Microbig, `review.py` lập báo cáo, `delivery_intake.py` nhận dữ kiện, `delivery_worker.py` ghi GitHub và `delivery_send.py` gửi Telegram. Dự án này dùng một nhóm, một kho, nhánh `main`, kiểm tự động trên PR (CI) và tệp phiên bản web.

**Dữ kiện bàn giao 26/12.** Hai kho giới hạn cập nhật `dev`, `staging`, `master`, bắt buộc PR, cần 0 lượt duyệt GitHub. Tài khoản Listener có `current_user_can_bypass=never`, chưa gộp PR nào trong 60 PR gần nhất được kiểm. PR không chạy CI. Chỉ đẩy lên đích mới dựng và triển khai. Không có tệp phiên bản. Lượt soạn chỉ đọc bản lưu cục bộ. Quyền tạo nhánh và PR là giả định. Các thay đổi và ngưỡng dưới đây là đề xuất.

**PR #121.** Bản lưu `origin/feature/119_ticket-queue` có `agent-team/core/flow.mjs`, `bots/release.mjs` và `projects/microbig.json`. Hệ thống đó cũng duyệt tệp, sửa, kiểm, mở PR và nghiệm thu trang thật nhưng có hàng đợi và nhật ký riêng. Không dùng mã, nối dữ liệu hay sửa PR #121. Chỉ giao mỗi phiếu cho một hệ thống.

## 2. Mỗi dự án một phiên xử lý

`listener/src/tg_triage/delivery_profiles.py` đã có trong nhánh nền, chỉ chứa hằng số. Mã công khai Microbig là `1498903305`, Nexora là `legacy` (khác mã kho GitHub). Gói Node ghi lại đúng các giá trị này trong một tệp của Nexora và có kiểm thử so hai bên.

**Không đổi bộ giao hàng Microbig.** `delivery_worker.py` và `delivery_flow.py` gắn với một kho, một PR và CI trên PR, đang chạy thật. Nexora có tệp riêng: `nexora_flow.py` (trạng thái, điều kiện), `nexora_store.py` (cơ sở dữ liệu), `nexora_worker.py` (điều phối), `nexora_intake.py` (tiếp nhận). Dùng lại nguyên `delivery_gate`, `delivery_files`, `delivery_github.GitHub(token, api=...)`, phần khóa và sổ của `delivery_send`. Khi cần dùng chung thì thêm tham số có mặc định là giá trị Microbig hiện nay. Không chép lại mã khóa, quyền hay gửi tin.

```text
nexora_worker.run(paths, github: {"be": GitHub, "fe": GitHub}, *, gates, clock, monotonic)
nexora_intake.run(paths, *, review_state, source_db, now)
delivery_send.start(client, config, *, profile=MICROBIG) -> (sender, task) | None
```

`delivery-worker`, `delivery-intake`, `delivery-preflight` (kiểm trước cài) nhận `--project legacy`, mặc định vẫn là Microbig. Từ chối mã lạ, đường dẫn chồng nhau hay địa chỉ do Agent cung cấp. Tệp chỉ đọc `/etc/tg-delivery-nexora/profile.json {actor,groups,ops_group}` giữ các giá trị phải xác nhận trên máy: tài khoản tạo phiếu, nhóm được trả lời, nhóm vận hành. Thiếu hoặc sai thì khóa.

### 2.1 Các giá trị cần tách

- **Nguồn** — mã, tên, kho phiếu, mã kho `RID`, tài khoản tạo `ACTOR`, nhãn, loại phiếu, dấu tin gốc, nhóm nguồn và vận hành, chế độ, định tuyến, phiên dữ liệu `generation`, mốc `floor`, nguồn GĐ1 và GĐ2. Thay `GROUP,GEN,SOURCE,FOLDERS,_REPORT_REPO*,_REPORT_GENERATION` và mốc 33 trong nhánh mới.
- **Kho mã** — `be|fe`, tên, mã số, địa chỉ Git, trang và giao diện lập trình (API), nguồn, nhánh gốc, thứ tự đích, mẫu nhánh, tiêu đề, nội dung PR, cách gộp, giữ nhánh. Một `GitHub(token, api=...)` mỗi kho. Đọc phiếu qua BE.
- **Triển khai** — loại CI, mã, tên, đường dẫn và mã băm quy trình GitHub Actions theo đích (`workflow_blob`), công việc, bước, địa chỉ web, API, ứng dụng ArgoCD và cách kiểm bản chạy. Giữ `WORKFLOW_ID/PATH,JOB_NAME,STEP_DEPLOY,STEP_SMOKE,VERSION_URL,PROOFS` cho Microbig.
- **Agent** — hướng dẫn, thư mục, công cụ, lệnh cài và kiểm, tệp cho phép, cấm và sinh tự động, giới hạn, thời gian, số lượt sửa, trình duyệt, vai và phiên theo môi trường. Giữ lựa chọn mô hình chung của `stage-settings.mjs`.
- **Vận hành** — các gốc dưới đây, mẫu trả lời và cảnh báo, cờ cài, cổng, thông tin xác thực, quyền thư mục, tên dịch vụ, lịch chạy và cấu hình bổ sung.

### 2.2 Ranh giới lưu trữ

| Thành phần | Microbig giữ nguyên | Nexora |
|---|---|---|
| GĐ1 | `projects/<generation>/triage.sqlite3` | `storage.db_path` chính |
| GĐ2 | `gd2/projects/<RID>/<generation>` | `/data/agentfleet/gd2/<kind>/ticket-N` |
| Báo cáo dưới `/var/lib` | `microbig-review` | `nexora-review` |
| Giao hàng dưới `/var/lib` | `microbig-delivery` | `nexora-delivery` |
| Bản làm việc dưới `/data/agentfleet` | `microbig` | `nexora` |
| Nhật ký cạnh dữ liệu chính | `delivery-send.sqlite3` | `nexora-delivery-send.sqlite3` |
| Cấu hình dưới `/etc` | `tg-delivery` | `tg-delivery-nexora` |
| Tài khoản và nhóm giao hàng | `tgdelivery`, `mbdelivery` | `nxdelivery`, `nxdelivery-rw` |

Tách toàn bộ `Paths`, gồm `db/delivery.sqlite3`, `gate.lock`, sổ thu hồi, lệnh, yêu cầu kiểm, hàng gửi và biên nhận. Tách khóa bộ nhớ `delivery_gate._local` theo đường dẫn. Không dùng chung quyết định, thứ tự, ảnh, bản vá, bộ nhớ đệm, quyền ghi. Giữ nguyên định dạng, dữ liệu, thư mục và dịch vụ Microbig. Gốc báo cáo tách cả `start.json`, `jobs`, `progress` và `gd3-usage.jsonl`.

Theo `tg-delivery-tmpfiles.conf`, chỉ tài khoản giao hàng nhận `LoadCredential=github-token` riêng hai kho và ghi `db,policy,view,claims,fixes,outbox`. `tglistener` ghi báo cáo riêng (0700), Admin ghi `decisions,commands,revoke`, tiếp nhận ghi `inbox`, bên gửi ghi `receipts` và nhật ký. Giới hạn đường dẫn từng dịch vụ, che dự án khác. Báo cáo chỉ đọc GitHub. Không cấp quyền quản trị, sửa quy trình hay đọc bí mật. Cấp quyền đọc riêng cho chương trình lấy mã nguồn và xem phiếu, không chuyển khóa vào Agent.

`telegram_io.run` mở từng bên gửi theo cờ riêng. Chung kết nối Telethon và giới hạn tốc độ. Tách hàng, lỗi và đóng từng tác vụ, không để lỗi bên gửi dừng Listener.

## 3. Từ báo cáo GĐ2 tới danh sách đã duyệt

**Nguồn chính.** Không thêm Nexora vào `project-routes.json`. Chỉ đọc cơ sở dữ liệu chính. Lấy danh sách nhóm nguồn đã xác nhận, trừ nhóm vận hành và nhóm đã chuyển dự án theo `admin_sources.owner`. Nghe mọi nhóm không cấp quyền trả lời mọi nhóm. Khi khởi tạo, chương trình báo cáo chụp số mới nhất và sinh mã phiên 32 chữ số hệ 16. Lưu `start.json {project_id,repo,generation,groups,floor,enabled_at}` với `repo` là mã kho phiếu. Đổi nguồn thì thu hồi, bật lại. Khi bật giao hàng, `Worker._enable` đọc lại số mới nhất và lưu lần kích hoạt. Dùng mốc số và giờ muộn hơn ở cả hai bước.

Báo cáo và tiếp nhận dùng `source_rows(profile,database,floor)`. Nối `followup_roots → messages → cases → groups` theo nhóm và tin. Cần đúng một gốc trên mọi nhóm, không còn bổ sung dở, số trên mốc, tin và phiếu đều tạo sau lúc bật. Đối chiếu mã phiếu, liên kết, tác giả, kho, nhãn và dấu `<!-- tg:chat_id:message_id -->`. Kiểm quy ước Nexora trước khi cài. Nguồn lỗi, cũ quá 180 giây, phiếu đóng, có `needs-human` hoặc không khớp thì giữ.

**GĐ2.** Giữ `tg-gd2-native.service`, `RESULT.md`, tiến trình và cách đăng của `publish.mjs`. Chỉ khi bật, bổ sung hướng dẫn `AGENT.md` và dùng `beforeTicket,checkResult,revise,cancelled,order` trong `gd2-runner.mjs`. Ghi thêm `PLAN.json` nội bộ, xóa kết quả tạm trước mỗi lượt hoặc chuyển mô hình. Kế hoạch sai chỉ khóa duyệt, không cản đăng báo cáo hợp lệ. Chặn bí mật ở cả hai tệp.

```json
{
  "status": "ready",
  "summary": "Bộ lọc mất lựa chọn sau khi tải lại",
  "findings": [{"repo":"fe","path":"src/example.ts","observation":"Thiếu bước đọc lại bộ lọc"}],
  "proposed": ["Khôi phục lựa chọn khi mở trang"],
  "checks": ["Chọn bộ lọc, tải lại và đối chiếu lựa chọn"],
  "questions": [],
  "options": []
}
```

Ví dụ trên dùng đường dẫn minh họa. Mở rộng `readPlan(ticketDir,profile)` của `microbig-gd2.mjs`. Tối đa 64 KiB, 6 cặp kho và tệp tổng cộng, 12 câu mỗi mục, 1.200 ký tự mỗi câu, 4 lựa chọn. `ready` cần nguyên nhân, tệp thật, cách sửa, cách kiểm và hết câu hỏi. Thiếu, sai, rỗng hoặc `unclear` thành **Cần làm rõ**. Không suy tệp từ văn bản.

Sau khi kiểm, chương trình ngoài hộp cát ghi `plan-meta.json {rev_sha,result_sha,plan_sha,bases}` từ lượt hợp lệ. `bases` là mã phiên bản Git (SHA) đầy đủ của `master` từng kho, chụp trước và kiểm lại sau phân tích. `review.py` kiểm lại gốc qua GitHub, `TASK.md`, `logs/progress.json`, số câu trả lời và dấu `gd2-native-rev` cùng nội dung đã đăng. Không tin riêng `done` hoặc `already_published`. Thiếu biên nhận thì giữ.

**Phiếu cũ** chỉ xem, không chạy bù hay xóa `native-state.json`. Phiếu sau mốc thiếu kế hoạch được **Phân tích lại**. `revise` gộp mã yêu cầu và câu trả lời vào `revSha` để vượt đúng khóa `state.done` của phiếu đó.

**Duyệt và thực thi.** Hiện nhóm, phiếu, kết luận, gốc và tệp từng kho kèm lý do, cách sửa, cách kiểm, mô hình, hai đích và điều kiện trả lời. `_save_decision` ghi bất biến `decisions/N-<revision>.json`. `revision` là mã băm SHA-256 của báo cáo gồm kế hoạch, gốc, mã nội dung phiếu và mã băm biên nhận. `DeliveryAdmin.permit` phát `execute {report_revision}`. Thiếu quyền tương ứng thì hiện **Chưa giao việc**, đối soát rồi mới cấp lại. Đổi nội dung, tệp, kho hay gốc trước sửa thì duyệt lại. Quyết định này không cho gộp.

## 4. Bản sao, tái hiện và kiểm mã

1. **Sao riêng.** `treeOf` và `exportTree` trong `microbig-workspace.mjs` xuất đúng SHA từ `refs/remotes/origin/master` của `/data/repos/vlink-nexora{,-fe}` sang `work/<job>/repo/{be,fe}`. Nếu `tg-triage-code-sync` chậm thì chờ. Không sao lịch sử FE 7 GB hay đăng nhập Git. Bản đồng bộ chỉ có `master`. Khi cần, tiến trình tin cậy lấy bản nông `staging` đúng SHA riêng.
2. **Cô lập.** Dựa trên `microbig-sandbox.sh`, chỉ mở thư mục việc, công cụ chỉ đọc và vùng tạm. Xóa môi trường thừa, tách tiến trình. Ẩn khóa GitHub, Telegram, phiên QA, dữ liệu Listener và việc khác. Cả mô hình dự phòng phải chạy cách ly. Cấm Flash chạy ngoài. Lệnh cài và kiểm không thấy đăng nhập mô hình. Hộp cát cũ còn mạng, cần chặn mặc định, chỉ mở qua cổng giới hạn tới dịch vụ cần thiết.
3. **Trước sửa.** Khởi chạy bản gốc chỉ đọc. FE chạy tại máy, nối API thử bằng cấu hình ngoài kho, dùng Playwright điều khiển trình duyệt. BE chạy cục bộ với dữ liệu giả, tắt tác vụ nền, gửi tin, giao dịch và cập nhật cấu trúc dữ liệu. Sửa cả hai thì nối FE vào BE cục bộ. Cần dữ liệu thật, bí mật hay chỉ tái hiện được trên BE từ xa thì ghi **Chưa tái hiện được tại máy** và sửa tiếp theo §5.3 mục 9.
4. **Sau sửa.** Áp bản vá lên bản sạch và lặp cùng bước. FE cần ảnh trước và sau cùng trang, vai, kích thước, khác đúng chỗ. BE cần cùng đầu vào, kết quả trước sai, sau đúng. Lưu riêng bằng chứng đã che dữ liệu, không tự tải lên GitHub.
5. **Phạm vi.** Chỉ sửa tệp UTF-8 có sẵn, tối đa 120.000 byte/tệp và 65.536 byte bản vá/kho. Sau khi kiểm cây thật, cho FE `src/` với `ts,tsx,js,jsx,css,scss`, BE `backend/` với `cs`. Cấm thêm, xóa, đổi tên, quyền, liên kết, đường dẫn thoát thư mục, ký tự ẩn và bí mật. Ưu tiên cấm `Migrations/` mọi cấp, `*ModelSnapshot.cs`, mã tự chạy EF hoặc đổi lược đồ, SQL, `.github/`, CI, `.env*`, `appsettings*`, Docker, triển khai, hạ tầng, khai báo và khóa thư viện. Không tạo kiểm thử BE. Agent, báo cáo và bên ghi đều kiểm. `needs_scope` (cần thêm tệp) buộc duyệt lại.
6. **Kiểm độc lập trên bản sạch.** FE dùng Node 24, pnpm 10, `pnpm install --frozen-lockfile`, `pnpm typecheck`, `CI=true pnpm test` (Vitest chạy một lượt), `pnpm lint:tokens`, `pnpm build:staging`. BE dùng .NET 8, `dotnet restore backend/Nexora.sln`, `dotnet build backend/Nexora.sln --no-restore`. Ghi **Không có bộ kiểm thử BE**. Cần mã thoát 0, mã nguồn không đổi. Một kho lỗi giữ cả phiếu trước PR. Không chạy vòng sửa CI của Microbig.
   - **So với mã gốc.** Ngày 26/12 `master` của FE có 14 lỗi `tsc` và quy trình của nhóm không chạy bước này. Chạy `typecheck` và `test` trên mã gốc trước, bản sửa chỉ bị chặn khi có lỗi mới. Số lỗi có sẵn ghi ở `checks[].known`. Lỗi không đọc được tên thì không tính là có sẵn. Cây gộp thử mang lỗi của cả nhánh đích lẫn `master`, nên so với cả hai cha của lần gộp; BE không cần chạy trước.
   - **`lint:tokens`** cần một lần ghi mã để so. Chương trình ghi thư mục `src` của mã gốc vào một kho Git tạm ngay trong bản sao.
   - **Sửa lại một lần.** Bản sửa gây lỗi mới thì Agent nhận danh sách lỗi và được sửa tiếp đúng một lượt.
7. **Tài nguyên.** Máy có 12 lõi, 14 GB RAM, `/data` trống 326 GB. Chạy tuần tự một việc nặng, tối đa 4 lõi, 6 GB RAM kể cả tiến trình con. Bản làm việc nằm trên đĩa `/data`, khoảng 2 GB mỗi việc, xóa khi xong và khi dịch vụ khởi động. Chờ nếu Microbig đang dựng, RAM trống dưới 6 GB hay đĩa còn dưới 40 GB. Sửa 45 phút, kiểm 30 phút, tổng kể cả dự phòng 90 phút, báo cáo ngắt ở 100 phút. Kiểm trang 10 phút mỗi môi trường. Hết giờ hoặc bộ nhớ thì dọn, ghi lỗi, không chạy lại việc đã có `.started`.
   - **Đã đo trên gw-01 ngày 26/12**, giới hạn 4 lõi và 6 GB: BE dựng 130 giây, riêng trình biên dịch 4,5 GB; FE cài 3 giây, `typecheck` 71 giây, kiểm thử 18 giây, dựng 35 giây. Node cần `--max-old-space-size=4096`, mặc định 2 GB không đủ cho `typecheck` và bước dựng.
8. **Thư viện.** Agent không được sửa khai báo thư viện, nên chúng luôn đến từ nhánh của nhóm. Trước khi kiểm mã gốc, một bước riêng tải thư viện vào `/data/agentfleet/nexora/cache/{pnpm,nuget}` (khoảng 3 GB) qua cổng chỉ mở tới kho gói của npm, NuGet và GitHub Packages. Các bước dựng không có mạng và chỉ thấy kho này ở chế độ chỉ đọc. Kho gói lạ thì dừng và nêu tên máy chủ. `.NET` cần thư mục nhà có thật trong `/etc/passwd`, hộp cách ly tự tạo dòng này.

## 5. Một phiếu, hai hoặc bốn PR

### 5.1 Dùng lại cơ sở dữ liệu và sổ thao tác

`prs.number` là khóa chính nhưng FE và BE có thể cùng PR #42. Riêng SQLite Nexora mới, dùng `prs.number` làm số nội bộ, thêm `repo,github_number,target`, duy nhất `(repo,github_number)`. `ticket_prs(ticket,pr)`, `approvals.pr`, `operations.pr`, `deploy_slot.pr` dùng số nội bộ. Chỉ gửi `github_number` ra GitHub và Admin.

Giữ `Store.links`, `linked_tickets`, `tickets.revision`, `audit`, `drafts`, `sends`. Một PR hoạt động cho mỗi phiếu, kho và đích. Không ghép phiếu. Lưu liên kết cũ vào lịch sử. Khóa `deployments` theo `(pr,merge_sha)`. `live_checks` thay khóa duy nhất `(ticket,final_sha)` bằng giới hạn một yêu cầu chờ cho `(ticket,env,release_id)`. `release_id` là SHA-256 của danh sách sắp theo kho gồm môi trường, kho, SHA gộp, lần chạy, lần thử và mã ảnh. `releases` giữ bản thật cuối. Riêng Nexora thay `final_sha` của `releases,sends` bằng `release_id`. Không đưa mã 64 ký tự qua bộ kiểm SHA Git 40 ký tự.

Thêm `ready` (bỏ nháp) và `close_issue` (đóng phiếu) vào `operations.kind` Nexora. Khóa `project:generation:ticket:repo:kind:target:binding`, dùng `target=branch` khi tạo nhánh, `target=issue` và mã phiếu khi đóng. `binding` là mã bản vá hoặc số PR kèm SHA nguồn và đích. Dưới `gate.lock` và giao dịch SQLite, kiểm quyền, phiên, nguồn, phiên bản, ghi `reserved` và dấu đang phát. Nhả khóa, kiểm lại cổng rồi gọi một lần. Lưu `done` kèm biên nhận, `not_sent` nếu chắc chưa ghi, `unknown` nếu chưa rõ. Khởi động lại chỉ đọc đối chiếu nhánh, PR cả mở lẫn đóng, lần gộp hay tin đã gửi. Không khớp duy nhất thì giữ. Lệnh cấp quyền hết hạn sau 900 giây. Tắt, dừng hoặc mất sổ thì hủy duyệt đang chờ. Giữ dấu chặn nếu chưa lấy được khóa.

### 5.2 Tạo và chuyển trạng thái

- Báo cáo đi từ `executing` tới `review-ready`. Khi bản vá, tệp và kiểm tra khớp quyền `execute`, giao hàng chuyển `tracking → pr_pending`. Với kho lớn, đọc cây con theo đường dẫn, từ chối dữ liệu bị cắt.
- Dùng `_create_pr` tạo một bản ghi Git có cha là SHA `master` đã kiểm. Nhánh `bugfix/<N>_nexora-<8 ký tự mã bản vá>-master` (dùng `feature` cho tính năng). Hai lần `POST /pulls` cùng `head` (nguồn), khác `base` (đích), `draft:true`. Ghi `Refs vlink-group/vlink-nexora#N` ở cả hai kho. Không ghi `dev`, đẩy thẳng đích, ép ghi đè hay tự đóng phiếu. Phải đủ nháp trước gộp. Thiếu một PR thì đối soát và chỉ tạo phần thiếu.
- Mỗi ô `(repo,target)` đi qua `draft → merge_wait → merging|external_wait → merged → deploy_wait → verified`. Dùng `deploy_slot` giữ một lượt triển khai. `deploy_unverified`, `merge_unknown`, `approval_void` khóa bước sau. Đọc cả PR chưa đến lượt để phát hiện gộp tay.
- BE phải tương thích FE đang chạy, nếu không thì giao nhóm phát hành riêng. Đủ ô một môi trường mới kiểm `live`. Chỉ `fixed` đúng bản thử mở `master`, đúng bản thật mở `reply_wait → reply_queued → replied`. Mất biên nhận giữ `reply_unknown`.

**Trước gộp.** Kiểm yêu cầu sửa và điều kiện GitHub. Đọc cây gộp thử do GitHub tính cho đúng hai SHA khi có. Nếu khác nền đã kiểm, chạy lại §4 trên cây dự kiến và lưu mã cây. Không đợi CI trên PR. Xung đột `staging` hoặc không tính được cây thì giữ nháp cả hai PR.

**Thay đổi đi kèm vào `staging`.** Ngày 26/12 `master` có 12 lần ghi mã ở BE và 9 ở FE chưa nằm trong `staging`, nên PR từ `master` vào `staging` thường mang theo chúng. Đây là cách nhóm Nexora vẫn làm, không phải lỗi. Điều kiện: nhánh nguồn có đúng một lần ghi mã của ta, cha của nó là một bản `master` đã phát hành, và chênh lệch của lần ghi đó đúng bằng bản vá đã duyệt. Admin ghi rõ **Mang theo N thay đổi đã có trên master** trước khi duyệt. PR vào `master` phải có chênh lệch đúng bằng bản vá. Không đưa `staging` vào nhánh nguồn. Nhóm xử lý chênh lệch ở đích qua quy trình riêng rồi kiểm và duyệt lại.

**Quyền.** Khi cài và trước phát lệnh, dùng đúng khóa giao hàng đọc quyền tài khoản, `GET /repos/{owner}/{repo}/rules/branches/{branch}`, các bộ quy tắc áp dụng kể cả kế thừa và bảo vệ nhánh. Cần xác nhận quyền của cả tài khoản lẫn khóa, cập nhật qua PR theo mọi quy tắc và phương thức gộp được phép. Quy tắc `update` với `current_user_can_bypass=never`, thiếu dữ liệu hoặc chỉ có `mergeable=true` đều **khóa gộp bằng Listener**. Không thử ghi, bỏ qua quy tắc hay mượn tài khoản.

1. Duyệt từng ô đến lượt theo §8. Tách **Cho nhóm gộp trên GitHub** và **Gộp bằng Listener**. Khóa lựa chọn sau nếu cổng đóng hay thiếu quyền. Không tự đổi lựa chọn.
2. Ở `external_wait`, nhóm bỏ nháp và gộp đúng PR đã duyệt, giữ nhánh đến hết hai PR. Listener chỉ đọc. Khi được phép gộp bằng Listener, dùng `markPullRequestReadyForReview` qua GraphQL (giao diện truy vấn GitHub), đọc lại PR, kiểm điều kiện, quyền và SHA rồi `PUT /pulls/{pr}/merge` với `sha=head_sha` và phương thức đã xác nhận. Ưu tiên giữ hai cha. Bỏ nháp xong nhưng gộp lỗi thì ghi rõ và dừng.
3. Cả hai đường đọc lại `merged,merged_at,merge_commit_sha`, hai cha (đích và nguồn đã duyệt), cây kết quả và sự hiện diện trên đích. Nếu gộp nén thành một lần ghi, kiểm cha là nền đã duyệt. API khóa SHA nguồn, nền vẫn có thể đổi. Sai nền, sai cây, gộp sớm hoặc thiếu duyệt thì ghi sự thật, giữ đối soát. PR đóng chưa chứng minh đã gộp.

**Khi có thay đổi**
- Nguồn có mã lạ thì hủy quyền cả hai PR và kết quả thử. Đích đổi thì hủy duyệt ô đó, tính lại cây, kiểm và duyệt lại. Nội dung sửa đổi phải qua GĐ2 và thử lại.
- Mất nhánh sau gộp thử thì nhóm khôi phục đúng SHA và đối soát liên kết. Gộp một phần thì giữ lịch sử, kiểm lại ô còn thiếu, chưa gửi tin.
- Trước gộp có thể dừng và để nhóm đóng nháp. Sau gộp dừng phần chưa phát. Nhóm tạo PR đảo thay đổi từng đích, FE trước BE nếu phụ thuộc, kiểm lại triển khai. Không tự đảo mã, xóa nhánh hay đặt lại lịch sử.

### 5.3 Nhánh đích đổi liên tục

Từ 21 đến 26/12, `staging` nhận 40 (BE) và 46 (FE) lần gộp, `master` nhận 15 và 27. Các quy tắc dưới đây thay phần tương ứng ở §3, §5.2 và §6.1.

1. **Bản gốc.** Giữ SHA `master` lúc GĐ2 phân tích. Vẫn dùng được khi nó nằm trong lịch sử `master` và các tệp đã duyệt chưa đổi. Tệp đã đổi thì phân tích lại.
2. **Duyệt cho nhóm gộp** gắn với kho, đích, số PR, SHA nguồn và bản thử đã đạt. Đích có thêm thay đổi không làm mất duyệt. Xung đột hoặc nguồn đổi thì mất. Listener tự gộp vẫn cần khớp đúng SHA nguồn, SHA đích, cây đã kiểm, trong 15 phút.
3. **Lượt triển khai** chỉ dành cho Listener tự gộp. Phiếu chờ nhóm gộp không chặn phiếu khác.
4. **Đọc lại lần gộp.** Nhận khi có đúng SHA nguồn, nằm trong lịch sử nhánh đích và các tệp đã duyệt còn đúng. Chưa khớp thì đọc lại ở lượt sau.
5. **Bằng chứng.** Mọi lần dựng đạt có chứa lần gộp đều chứng minh được, nên lần dựng bị thiếu hoặc bị hủy sẽ được lần dựng kế tiếp bù. Không ghim mã băm quy trình. Tên quy trình, công việc và bước đọc trực tiếp từ lần chạy.
6. **Kết quả đã đạt** vẫn đứng khi có bản mới, miễn các tệp đã duyệt chưa đổi. Nếu đổi thì chứng minh và kiểm trang lại trên bản mới.
7. **Không có ngõ cụt.** Mỗi trạng thái là kết thúc, chờ một việc có thật, hoặc có nút cho chủ dự án.
8. **Nhóm gộp khi chưa duyệt.** Giữ lại và hỏi chủ dự án. Xác nhận xong thì chạy tiếp từ bước triển khai.
9. **Tái hiện tại máy là nên có, không bắt buộc.** GĐ2 đã tái hiện trên trang. Không dựng lại được thì vẫn sửa, phải qua đủ các lệnh kiểm và ghi rõ **Chưa tái hiện được tại máy**. Trang thử là nơi chứng minh. Lỗi không hiện trên trang nào (chỉ ở máy chủ) hoặc không xem được bản đã sửa cũng đi tiếp như vậy, khi đó chủ dự án tự kiểm. Lỗi vẫn còn sau khi sửa thì dừng.
10. **Chủ dự án tự xác nhận.** Khi Agent không kiểm được trang hoặc báo còn lỗi, chủ dự án có thể tự kiểm rồi xác nhận hết lỗi cho đúng bản đó. Lịch sử ghi rõ ai xác nhận. Hộp xác nhận nêu rõ trang thật và bản đang chạy.
11. **Đọc GitHub.** `base.sha` của PR không đi theo nhánh đích và `mergeable` thường trống trong lúc GitHub đang tính, nên lấy nền từ cha của lần gộp thử. Mỗi lượt chỉ tính lại PR khi nhánh đích đổi, để không chạm hạn mức 5.000 lượt đọc mỗi giờ.
12. **Gián đoạn ngắn không hủy việc.** GitHub lỗi, khóa đang bận hoặc bản đồng bộ `master` chậm thì giữ nguyên và đọc lại lượt sau. Chỉ thay đổi thật (phiếu, tệp đã duyệt, quyền) mới dừng Agent.
13. **Agent không sửa được.** Lần giao việc được thu lại, phiếu về bước theo dõi với nút **Phân tích lại** và **Trả lời**. Mỗi lần phân tích lại cho một báo cáo mới, kể cả khi vẫn chưa rõ, nên luôn yêu cầu lại được.
14. **Trang không đọc được dữ liệu** (hết phiên, bị từ chối, máy chủ lỗi) không bao giờ được tính là đã hết lỗi.

## 6. Chứng minh bản chạy và kiểm trang

### 6.1 Bằng chứng cho từng ô

**Đã dựng và cập nhật cấu hình.** Lấy lần GitHub Actions `push` đúng kho, đích, SHA gộp, quy trình đã ghim và lần thử mới nhất. FE dùng `Frontend CI/CD - Nexora`, BE dùng `Backend CI/CD - Nexora`. Cả `build-and-push` và `deploy` phải chạy thành công. Lưu mã, lần thử, giờ và liên kết. Không thấy sau 5 phút hoặc quá 35 phút thì cảnh báo, tiếp tục đọc.

**Đã chạy đúng bản.** Không cần biên nhận từ nhóm vận hành. Đã kiểm trên GitHub và trang thật ngày 26/12:

- **BE** — công việc `Deploy to ArgoCD` gắn ảnh `<môi trường>-<SHA gộp>`, áp vào cụm máy rồi chạy bước `Wait for rollout` (`kubectl rollout status`, tối đa 600 giây). Bước này đạt trong đúng lần dựng của SHA gộp là đạt. Thiếu bước hoặc bước bị bỏ qua là chưa đạt. Đọc thêm `/health` phải trả 200 `text/plain`.
- **FE** — quy trình không chờ bản mới. Trang `/` gửi `Last-Modified` bằng giờ dựng ảnh. Đạt khi hai công việc đạt và giờ này nằm giữa lúc bắt đầu và kết thúc công việc dựng của SHA gộp, đọc ba lần cách nhau 10 giây đều như vậy. Ví dụ đã đo: dựng 13:50:52–13:54:01, trang báo 13:52:55. Không có hai lần dựng cùng đích chồng giờ nhau, nếu có thì chưa đạt.

Lưu `deployments.proofs` gồm `run`, `build_job`, `deploy_job`, `served` (`rollout` hoặc `page_time`) và số đo gốc. Ngày 26/12 lần gộp mới nhất vào `staging` của FE không có lần dựng nào trên GitHub dù trang đã đổi: trường hợp này hiện **Đã gộp · Chưa thấy lần dựng**, giữ lại và nêu kho, đích, mắt xích thiếu. Không có nút ép đạt.

Địa chỉ theo đích nằm trong `delivery_profiles.py`. API thật là `api.nexoratouch.com` (đã đọc `/health`). Đường lạ trên trang web cũng trả trang giới thiệu với 200, nên mã 200 không chứng minh được gì.

**Bản mới chen ngang.** Đọc lại đầu đích, lần chạy và số đo trước kiểm, khi nhận kết quả và trước gửi. Bản mới, dựng lại hoặc đảo mã thì hủy kết quả và quyền gửi đang chờ. Chỉ nhận bản kế tiếp sau khi chứng minh còn nguyên bản sửa, có bằng chứng triển khai mới và Agent kiểm lại.

### 6.2 Agent kiểm hành vi

Dùng `fixes/live-N.json`. Máy chủ chọn địa chỉ theo môi trường. Mở hồ sơ trình duyệt mới, kiểm vai, lặp bước GĐ2 tại trang đã duyệt. Lưu giờ, đối chiếu mong đợi, ảnh `live.png` hoặc phản hồi API đã lọc. `fixed` là hết lỗi, `still` là còn lỗi, `unsure` là chưa rõ. Hết phiên, sai vai, trả muộn hoặc thiếu bằng chứng thì giữ.

- **Thử** — phiên và dữ liệu riêng. Chỉ ghi dữ liệu thử đã cho phép, cô lập và dọn được. Thiếu phiên thì chỉ kiểm phần công khai. Không dùng phiên thật ở máy cục bộ hay môi trường thử.
- **Thật** — `/run/tg-gd2/native-owner.json` và `native-staff.json` chỉ dùng cho vai tương ứng trên trang thật. Trình duyệt tin cậy ngoài hộp cát giữ phiên, chỉ trả hình đã lọc. Cho mở trang đã duyệt, cuộn, xem, lọc cục bộ. Chặn chuyển miền, mã tùy ý, gửi biểu mẫu, tải lên, đổi dữ liệu, gửi tin, giao dịch và đường đọc có tác dụng phụ. Không kế thừa quyền rộng trong `AGENT.md`. Không chặn được hoặc cần ghi để kiểm thì `unsure`.

### 6.3 Một tin cuối

Trước bật, mở rộng ngoại lệ TG-35 hiện chỉ dành cho Microbig. Dùng câu `completion` trong `listener/templates/delivery/replies.md`. Agent soạn mô tả, chủ dự án xem và sửa trước gộp. Thiếu mô tả hợp lệ thì chờ duyệt tin. Không nêu tên, mã, đường dẫn hay lỗi nội bộ. Tắt cảnh báo nhóm vận hành cho Nexora.

Giữ `verify,source_facts,_claim`. Đọc lại `chat_id,message_id,topic_id,source_sha`, quyền sở hữu nhóm, bổ sung và bản nháp. Thay `read_version` của Nexora bằng đối chiếu `release_id` đủ kho thật, biên nhận mới, `fixed` và quyền chưa thu hồi. Giấy phép 60 giây. Gửi tay qua Admin và tự gửi cùng điều kiện. Khóa chống trùng theo mã kho phiếu và `issue_id` xuyên lần bật. Mất phản hồi chỉ đối soát. Đổi bản sát lúc gửi thì cảnh báo sau gửi, không phát tin thứ hai. Với quyền `execute`, tự gửi khi đủ điều kiện và đã mở cổng. Nếu cổng đang đóng thì giữ, khi mở cần duyệt gửi lại.

## 7. Admin và các cổng

### 7.1 Máy chủ

Đổi `_REPORTS`, `_report_project()`, `server.delivery` thành `project_id → {profile,reports,delivery}`. Giữ `Source.project=None` và số lượt `legacy`. `admin_sources.sources` gắn báo cáo chính nếu khớp kho. `catalogue_entry()` trả `stages,owner_decisions` mỗi dự án. `_agent_logs` giữ `GD2_USAGE_PATH`, thêm `nexora-review/gd3-usage.jsonl`. Giữ `GD2_PROGRESS_DIR`.

- Đọc (`GET`) thêm `?project=legacy|1498903305` cho `/api/agent-reports`, `/api/agent-reports/N` và đuôi `/progress`, `/preview.png`, `/before.png`, `/after.png`, `/live.png`, `/changes.patch`, cùng `/api/delivery`, `/api/delivery/history`, `/api/delivery/tickets/N`. Bản vá cần `repo`, ảnh kiểm cần `env`. `/api/projects` và `/api/gd2/progress?board=1` trả chung, `/api/gd2/progress/N?project=...` lọc như cũ.
- Ghi (`POST`) thêm `project` trong JSON cho `/api/agent-reports/N/decision`, `/api/agent-reports/order`, `/api/delivery/commands`. Tách trước khi kiểm bộ khóa cũ. `/api/agent-reports/stages` đã nhận `project,stage,on`. `models,vendors` dùng chung. Gọi cũ thiếu dự án chỉ tới Microbig. Cấm `all`, mã lạ, tham số lặp hay khác dự án.
- Kiểm phiên đăng nhập, nguồn cùng máy, mã chống giả `X-CSRF-Token`, quyền, phiên bản và giới hạn thử. Mọi lệnh từng phiếu, kể cả hủy, duyệt, gộp vào `master` và `confirm_live`, cùng với dừng khẩn cấp chỉ dùng phiên đăng nhập. Hộp xác nhận nêu rõ dự án, phiếu, kho, nhánh và ảnh hưởng tới trang khách hàng dùng. Máy chủ tự tra đích. Cài đặt, công tắc, mở lại dự án, khóa và mô hình cần mật khẩu mỗi lần. `401` thiếu xác thực, `409` dữ liệu đổi hoặc cổng đóng, `503` nguồn lỗi, `202` mới nhận lệnh.
- Hủy qua `stop_for_cancel`, khóa khi có thao tác chưa rõ hoặc đã gộp bất kỳ ô nào. Thu hồi bền trước. Bên giao hàng đóng đúng phiếu BE qua sổ và cổng ghi nếu có quyền, thiếu quyền thì nhóm đóng. Đọc lại đã đóng mới ghi **Đã hủy**. Không tự đóng PR.

### 7.2 Bảng và công tắc

Theo [quy chuẩn Admin §8 và §10](../../design-system/listener-admin/MASTER.md), giữ sáu cột, bộ chọn, một nút chính mỗi vùng, nhãn chữ và xác nhận nguy hiểm. `app.js` thay `reportProjectId()` đơn lẻ bằng khóa `(project_id,number)` cho gộp thẻ, kéo, xếp hàng, ảnh, đếm và phản hồi chậm. `#agent-reports/legacy/N` mở Nexora, chỉ số mở Microbig. Tách lỗi từng nguồn, giữ cuộn và điểm chọn. Tải bảng 15 giây, số menu 60 giây, dừng khi ẩn.

**Cần bạn** chỉ đếm việc xử lý được ngay. Chờ sửa ở **Đã xác nhận**, Agent chạy ở **Đang phân tích và sửa**, bốn ô ở **PR và triển khai**. Lỗi chỉ xem vào **Cần kiểm tra**. Trang phiếu hiện bước, bản vá, kết quả tại máy, **PR không chạy CI**, hai hàng môi trường, liên kết PR, SHA, quyền, lần dựng, bằng chứng, lý do khóa. Ghi **Đã gộp một phần** kèm ô thiếu. **Đã trả lời** cần biên nhận.

`microbig_models.py` thêm `legacy.gd3` khi cài. `stageOn` mặc định bật khi mất tệp. Riêng Nexora GĐ3 dùng `nexora-review/decisions/gd3-enabled.json {on,actor,at}`, thiếu hoặc hỏng là tắt. Công tắc giai đoạn chỉ ngừng nhận việc sửa mới. **Tắt giao hàng** hoặc **Dừng khẩn cấp** thu hồi quyền, hủy việc đang chạy và chặn lệnh chưa phát.

## 8. Giao diện giữa các gói

Dùng JSON UTF-8, ghi tạm rồi đổi tên nguyên tử. Kiểm chủ, quyền, kích thước, bộ trường và từ chối liên kết. `N` là số phiếu, `repo` là `be|fe`, `target,env` là `staging|master`, `at` là giây UTC, `?` là tùy chọn. Giữ bộ đọc Microbig riêng. A là báo cáo và Agent, B là giao hàng, C là Admin. Đường dẫn tính từ gốc tương ứng (§2).

```text
A → B,C  issue-N.json
{project_id,number,issue_id,chat_id,message,state,title,ticket_digest,rev_sha,plan_meta_sha,
 plan,models,bases:{be?,fe?},decision?:{action,revision},job?,reply?,agent?,patches?}
patches[repo] = {base_sha,patch_sha,changed:[path],checks:[{name,ok,seconds}]}
agent = {cause,change,page,steps,evidence}
A → B    issue-N-<repo>.patch
B → B    inbox/issue-N-<repo>-<patch_sha>.patch
B → B    inbox/issue-N.json
{schema:1,project_id,number,generation,issue_id,ticket_digest,gd1_created_at,
 source:{chat_id,message_id,text,received_at},followups_open,report,at}
report = {state,revision,decision,scope,bases,patches,title,reply,agent}
scope = {be?:[path],fe?:[path]}
```

`revision` băm cả tệp nguồn, `decision` trong hộp nhận là mã bản đã duyệt. Trường thiếu trong `report` để `null`. B kiểm từng bản vá trước khi công bố mô tả. `inbox/route.json {schema:1,project_id,live,groups,ops_group,generation,agent_floor,at}` thay nhóm đơn cho Nexora.

```text
B → A    fixes/execute-N.json
{schema:1,number,report_revision,store_id,vector,at}
A → A    jobs/N-<fix|live>-<16 hex>.json
{schema:1,id,kind,number,at,model,effort,report_revision,bases,scope,plan,live?}
A → A    jobs/<id>.result
{schema:1,id,kind,number,state,code,reason,result,files?,checks?,evidence?}
B → A    fixes/live-N.json
{schema:1,number,request_id,report_revision,env,release_id,versions,store_id,vector,at}
A → B    live-N.json → inbox/live-N.json
{schema:1,number,request_id,env,release_id,state,verdict,note,evidence,at}
```

B ghi `fixes/execute-N.json` khi nhận `execute` sau giao dịch cấp quyền. `vector` là bộ đếm quyền của `delivery_gate`, `store_id` nhận diện cơ sở dữ liệu. A kiểm quyền trước nhận và trả việc, theo dõi `.cancel`. `result` của việc sửa chứa `{status,reason,paths,cause,change,page,steps,reply}`, việc kiểm chứa `{status,note}`. `files` ánh xạ kho → đường dẫn → nội dung, `checks` theo kho. `live` mang yêu cầu kiểm, `versions` ánh xạ kho → SHA triển khai. B loại kết quả sai yêu cầu hoặc bản.

Kiểm lại cây đích dùng `fixes/check-N.json {schema:1,number,request_id,repo,target,head_sha,base_sha,tree_sha,vector,store_id,at}`. A lấy cây gộp dự kiến bằng quyền chỉ đọc, chạy lệnh cố định, không gọi mô hình. Trả `check-N.json` qua tiếp nhận với cùng định danh và `{state,checks,reason}`. B chỉ nhận đúng ba SHA và mọi lệnh đạt.

Bên gửi Nexora thay `final_sha` trong giấy phép bằng `{issue_id,release_id,versions}` ở cấp ngoài cùng. B công bố `view/releases/N.json {issue_id,release_id,versions,verdict,vector,at}` sau kiểm lại. Bên gửi đối chiếu bản xem mới tối đa 60 giây, bằng chứng §6 và bộ đếm trước giữ chỗ. Thu hồi hoặc thiếu bản xem thì không gửi.

```text
C → B    DeliveryAdmin.command(body, actor) -> (http_status, result)
body = {action,ticket,revision,payload}
action = merge | approve_external
payload = {repo,target,pr,head_sha,base_sha,tree_sha,staging_release_id}
B → C    view/tickets/N.json, bổ sung
{project_id,number,revision,state,reason,actions,gates,prs,live,reply}
prs[] = {repo,target,pr,url,head_sha,base_sha,tree_sha,state,can_merge,reason,
         merge_sha,run_id,attempt,proofs,actions}
live[env] = {release_id,verdict,note,at}
```

`pr` trên giao diện là số GitHub. `staging_release_id` để `null` khi duyệt thử. B kiểm lại đích, phiên bản, quyền và thứ tự, chỉ cấp thao tác trên đúng ô. C bỏ qua mật khẩu do trình khách cũ gửi cho từng phiếu. Dùng lại các lệnh còn phù hợp, không cho `auto_merge` của Microbig chạy với Nexora. `approve_external` chỉ ghi duyệt cho nhóm, không xếp lệnh gộp. `merge` cần đủ quyền §5. B giữ bộ kiểm lệnh Nexora trong `nexora_flow.py`, C dùng lại qua `validate_command(profile,action,ticket,payload) -> bool`.

## 9. Chia việc và cài trên gw-01

### 9.1 Ba gói làm song song

Ước lượng dòng thêm và sửa gồm kiểm thử. Hai người thì ghép A và C. Chốt §2 và §8 trước, dùng dữ liệu giả riêng khi làm song song.

- [ ] **A · GĐ2, báo cáo, Agent, 1.100–1.500 dòng.** `listener/gd2-native/` gồm kiểm thử Node, `listener/tools/microbig_review/`, `listener/tests/test_nexora_agent.py`, `systemd/nexora-{review,gd3,agent}*` và `tg-gd2-native.service.d/nexora.conf`. Kiểm kế hoạch thiếu, cũ, sai kho, câu trả lời mới, đăng trùng, EF, tệp cấm, bản sao sạch, thiếu dữ liệu, lệnh lỗi, hết giờ, hủy, cách ly phiên và chặn ghi thật.
- [ ] **B · Điều phối và gửi, 1.600–2.200 dòng.** `listener/src/tg_triage/nexora_*.py`, `delivery_*.py` trừ `delivery_admin.py` và `delivery_profiles.py` (chỉ thêm tham số có mặc định), `telegram_io.py`, `config.py`, `listener/tests/test_nexora_delivery*.py`, `systemd/tg-triage-delivery-nexora*`, `systemd/tg-delivery-nexora-tmpfiles.conf`, `tg-triage.service.d/nexora.conf`, cấu hình dự án và TG-35. Giả lập một và hai kho, trùng số PR, sai thứ tự, xung đột, đổi SHA, không quyền không gọi gộp, có quyền gọi một lần, gộp tay, mất biên nhận, thu hồi, đảo mã, bước chờ bản mới bị bỏ qua, giờ dựng lệch, gộp mà không có lần dựng, trang giả 200, đổi nhóm, gửi trùng.
- [ ] **C · Admin, 700–1.000 dòng.** `admin.py`, `admin_sources.py`, `microbig_models.py`, `delivery_admin.py`, `admin_static/` trong `listener/src/tg_triage/`, `listener/tests/test_nexora_admin*.py` và `systemd/tg-triage-admin.service.d/nexora.conf`. Kiểm trùng số, địa chỉ cũ, đổi dự án giữa lúc tải, nguồn cũ, xác nhận đúng đích mỗi PR thật, giả đích, kéo thẻ và bàn phím, chi phí, hiển thị cổng khóa và bằng chứng thiếu.

B ghép và chạy `node --test` tại `listener/gd2-native`, `python -m unittest discover -s tests` tại `listener` với `PYTHONPATH=src`, `python -X utf8 scripts/check-telegram-triage-policy.py` và `python -X utf8 scripts/test_telegram_triage_policy.py` tại gốc. So đầu ra, yêu cầu GitHub, mẫu Telegram và SQLite Microbig với bản nền cùng đồng hồ và dữ kiện. Kiểm màn hẹp và rộng. Khi chưa cài, GĐ3 Nexora không đọc, ghi hay gọi mạng.

### 9.2 Thứ tự bật một phiếu

1. **Chuẩn bị.** Sao lưu gói, cấu hình, dữ liệu. Tạo tài khoản, nhóm và thư mục trước. Quản trị máy cài riêng Node 24, pnpm 10 và .NET SDK 8 từ nguồn tin cậy, ghim bản, chỉ cho đọc. Kiểm `node --version`, `pnpm --version`, `dotnet --list-sdks` trong hộp cát. Kho thư viện tự đầy ở việc đầu tiên (§4 mục 8).
2. **Cài A → B → C.** Chép GĐ2 vào `/opt/agentfleet/gd2/native` khi rảnh, GĐ3 vào `/opt/agentfleet/gd2/nexora`. Cài nhưng chưa bật `nexora-review.{service,timer}`, `nexora-gd3.service`, `tg-triage-delivery-nexora-intake.{service,timer}`, `tg-triage-delivery-nexora.{service,timer,path}`. Cài Listener rồi Admin, nạp lại systemd (trình quản lý dịch vụ), kiểm quyền hiệu lực. Chưa tạo `jobs`.
3. **Mặc định tắt.** `[delivery_nexora]` có `enabled=false`, `telegram_send=false` cho Listener và Admin. Giữ `[delivery]` cũ. `github_write`, `merge_staging`, `merge_master` trong `/etc/tg-delivery-nexora/gates.toml` đều tắt. Gộp bằng Listener cần cổng ghi và đúng cổng đích. Đóng gộp vẫn đọc gộp tay. Telegram cần cờ gửi và quyền phiếu. Đọc lại cổng và danh sách phiếu trước từng lần ghi. Khi đóng cổng, thu hồi quyền tương ứng và vô hiệu lệnh chưa phát. Thiếu cấu hình thì khóa. Mở lại không hồi sinh quyền cũ.
4. **Kiểm chỉ đọc.** Chạy `delivery-preflight --project legacy` bằng đúng tài khoản. Đối chiếu nhóm, nhãn, dấu tin, mã kho, tài khoản, quyền, phương thức gộp, quy trình mỗi đích, bằng chứng, phiên và trang. Thử dữ liệu giả tới bước gửi, rút quyền và khởi động lại giữa chừng. Kiểm Microbig và hoàn tất phiếu cho phép vận hành.
5. **Thử một phiếu.** Bật cờ cài, nạp lại Listener và Admin, khởi tạo mốc, tạo `jobs`, chạy báo cáo, tiếp nhận và giao hàng ở chế độ chỉ đọc rồi bật chính sách giao hàng. `allowed_issues=[]` trong `gates.toml` chặn mọi phiếu đến khi điền đúng một số phiếu mới của kho BE về lỗi FE sau mốc. Chọn lỗi công khai, thêm số trước lượt GĐ2 hoặc phân tích lại theo §3. Bật Agent và công tắc GĐ3. Duyệt, xem bản vá rồi mới mở ghi. Giữ hai cổng gộp đóng, duyệt từng PR, nhóm gộp tay. Chỉ mở Telegram khi bản thật đã đạt, cấp quyền gửi mới, kiểm một biên nhận rồi đóng.
6. **Lùi.** Dừng khẩn Nexora, đóng bốn cổng, dừng lịch, đối soát việc đã phát. Tắt cờ cài, gỡ cấu hình bổ sung, phục hồi gói và cấu hình tương thích. Kiểm GĐ1, GĐ2 và Microbig. Giữ sổ, quyền đã thu hồi và biên nhận mới. Việc đã gộp theo §5. Bật lại tạo mốc và quyền mới.

## 10. Việc cần chủ dự án hoặc nhóm Nexora xác nhận

1. **Tài khoản nào tạo phiếu Nexora?** Chưa đọc được từ GitHub. Lệnh kiểm trước cài đọc trên máy rồi quản trị máy ghi vào `profile.json`.
2. **Nhóm có giữ nhánh và xác nhận được quyền gộp không?** Giữ nhánh đến hết hai PR. Tiếp tục gộp tay khi GitHub chưa xác nhận quyền. Không nới bảo vệ.
3. **Dùng nhóm Telegram, phiếu, vai và dữ liệu nào?** Chọn một nhóm được phép nhận phản hồi và một lỗi FE công khai. Cấp phiên thử riêng và dữ liệu BE giả trước ca cần đăng nhập hoặc sửa hai kho. Máy hiện chỉ có phiên Owner và Staff của trang thật; chưa có phiên trang thử thì các lỗi cần đăng nhập phải do chủ dự án tự xác nhận.
4. **Mật khẩu GitHub Packages đang nằm trong `backend/nuget.config`** của kho BE. Bước tải thư viện cần nó. Nên đổi khóa và chuyển sang bí mật của GitHub Actions; khi đó máy này cần khóa chỉ đọc gói riêng.

## Tài liệu liên quan

- [Phạm vi Microbig](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md), [thiết kế sản phẩm](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md), [kỹ thuật](microbig-delivery-noissue_engineering_261223_v1.0.0.md) và [kiểm thử](../03-qa/microbig-delivery-noissue_qa_261223_v1.0.0.md).
- [Nghiệp vụ Listener, TG-17 và TG-35](../01-product/telegram-triage-noissue_business_261015_v1.0.0.md), [quy tắc kênh](../../listener/rules/channels.md) và [kiểm trước khi bật](../../listener/rules/preflight.md).
- Chưa có bộ tài liệu riêng hoặc PR triển khai Nexora GĐ3 trong phạm vi lần soạn này.

## Lịch sử

27/12/2026 02:14 (giờ Việt Nam) · v1.0.1 · Dùng phiên đăng nhập cho từng phiếu, kể cả gộp nhánh thật và xác nhận trang đang chạy. Giữ mật khẩu khi mở lại dự án hoặc đổi thiết lập.

26/12/2026 17:10 (giờ Việt Nam) · v1.0.0 · Bản thiết kế đầu tiên, chia ba gói triển khai. Sau khi đối chiếu GitHub và trang thật: đổi cách chứng minh bản chạy, chấp nhận thay đổi có sẵn của `master` đi kèm vào `staging`, tách bộ điều phối Nexora khỏi Microbig.

26/12/2026 18:40 · v1.0.0 · Dựng thử thật cả hai kho trên gw-01: thêm bước tải thư viện, so lỗi với mã gốc, đổi giới hạn bộ nhớ và nơi làm việc.

26/12/2026 21:00 · v1.0.0 · Sau hai lượt rà soát: thêm §5.3 mục 12 đến 14, so cây gộp với cả hai cha, phiếu không kiểm được trên trang vẫn đi tiếp.
