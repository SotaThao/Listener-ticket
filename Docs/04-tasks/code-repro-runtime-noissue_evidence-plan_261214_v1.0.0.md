# GĐ2 · Kế hoạch quản lý thư mục evidence

v1.0.3 · 17/12/2026 · Owner AlexChu · Hồ sơ chụp của worker và công cụ offline

**Tra ảnh của worker trên `gw-01`** theo [bàn giao §2](code-repro-runtime-noissue_handoff_261216_v1.0.0.md). Worker ghi hai ảnh vào `pairs/<run>/`. Muốn tìm ảnh, bắt đầu từ repo và số issue đã có, rồi đối chiếu lượt lưu trong SQLite với biên nhận.

**Đọc hồ sơ chụp tự động** theo §7. Bản worker có [mô-đun nhật ký](../../listener/src/tg_triage/gd2_runbook.py) sinh `RUNBOOK.md` và `tool-calls.jsonl` cho mỗi lượt chụp mới. Kiểm phiên bản đã cài trước khi tra trên gateway. Mục 2–6 và 8 mô tả phương án mở rộng, gồm `manifest.json`, hồ sơ trước khi có ticket và chuyển môi trường. CLI ở §9 vẫn dùng riêng cho thử nghiệm offline.

## 1. Persona

Dev cần tìm bước gây lỗi và ảnh gốc. QA cần chạy lại đúng vai, môi trường và điều kiện. Người vận hành cần biết lượt nào dang dở, ảnh nào đã đưa lên GitHub và dữ liệu nào có thể dọn.

## 2. Scenario

Trong kịch bản mở rộng, bot nhận phản ánh về POS trước khi có số issue. Nếu cần thao tác ghi, dừng trên Production. Chỉ chuyển sang Staging khi có quyền thử riêng. Lần đầu trang tải quá hạn. Lần sau tái hiện được. Khi GitHub trả số issue, cả hai lần chạy phải tra được từ ticket, kể cả khi upload ảnh bị tắt.

## 3. Audit

[Worker GĐ2](../../listener/src/tg_triage/gd2_worker.py) tìm Bug đã có số issue và kết quả Code Repro GĐ1 hợp lệ. Cặp ảnh được lưu theo mã lượt. Hồ sơ đề xuất bổ sung cách tra cứu khi chưa có số issue và ghi lại quá trình ra quyết định. Nếu chỉ dùng giờ chụp, hai worker có thể ghi trùng.

## 4. Solution · Cách tra cứu

- Mỗi job gom các lần thử của một yêu cầu. Mỗi lần thử có mã riêng. Đổi môi trường trong cùng lần thử tạo chặng mới. Tin bổ sung tạo job mới liên kết cùng ticket.
- Mở runbook để đọc mục tiêu, quyết định dựa trên quan sát, thao tác tool, kết quả và việc còn lại. Mở manifest để đối chiếu tệp. Cả hai dùng đường dẫn tương đối.
- Mục tiêu nghiệm thu trên bộ thử gồm 100% lượt đã cấp thư mục có runbook sau phục hồi, không ghi đè ảnh và không đưa nhật ký nội bộ lên ticket. Giữ nguyên chính sách Status v2 và giao diện hiện có.

## 5. User Flow

```mermaid
flowchart TD
  A["Nhận job"] --> B["Cấp run_id và tạo RUNBOOK.md"]
  B --> C["Kiểm tra môi trường, vai và quyền"]
  C -->|Cho phép| D["Gọi tool và ghi kết quả từng bước"]
  C -->|Bị chặn| E["Ghi lý do và bước còn thiếu"]
  D -->|Cần đổi môi trường| C
  D -->|Kết thúc hoặc lỗi| F["Chốt runbook và manifest"]
  E --> F
  F -->|Được thử lại| B
  F -->|Kết thúc job| G["Lọc nội dung Evidence v2 và đối chiếu ticket"]
  G --> H["Gắn các lượt với ticket khi có xác nhận"]
```

## 6. Wireframe · Cấu trúc trên đĩa

Cây minh họa cho hồ sơ mở rộng. Dùng gốc riêng ngoài repo và ngoài `/data/agentfleet/gd2-evidence/`. CLI hiện tạo một môi trường mỗi lần gọi. Các ảnh, log và manifest dưới đây là ví dụ đầu ra dự kiến.

```text
evidence/
├── pending/job-j42/                 # trước khi có ticket
│   └── run-20261214T031000Z-a81f/
│       ├── RUNBOOK.md
│       ├── manifest.json
│       ├── tool-calls.jsonl
│       ├── production/
│       │   ├── screenshots/001-open-pos.png
│       │   ├── network.json
│       │   └── console.log
│       └── staging/
│           ├── screenshots/002-select-service.png
│           ├── annotated/002-select-service-red.png
│           ├── network.json
│           └── console.log
└── tickets/<owner>/<repo>/ticket-<number>/
    ├── run-<utc>-<id>/              # cùng cấu trúc sau khi chuyển
    └── run-<utc>-<id-khác>/
```

Chỉ tạo thư mục môi trường đã dùng. Với Test dùng `test/`. Nếu có nhiều khung hình cho một bước, thêm hậu tố thiết bị và hướng màn hình. Giữ ảnh gốc khi khoanh đỏ. Tên file dùng số thứ tự toàn lượt và slug cố định, không chứa dữ liệu khách.

## 7. Solution vs codebase

[PR #74](https://github.com/SotaThao/Listener-ticket/pull/74) tích hợp nhật ký vào bước chụp Bug. Cả luồng Bug cũ và luồng qua `process_case(case_ref)` đều dùng bước này. Task, Feedback và Bug dừng trước bước chụp không tạo thư mục lượt. Một lần gọi `process_case` có thể không có ảnh.

| Thành phần | Vai trò hiện tại |
|---|---|
| [Worker](../../listener/src/tg_triage/gd2_worker.py) | `gd2_jobs` theo repo và số issue. `gd2_captures` lưu từng lần bắt đầu, gồm job và run. Khi mất phản hồi, worker thử đọc lại ảnh của lượt cũ trước khi chụp tiếp. |
| [Actor](../../listener/src/tg_triage/bug_actor.py) và [kho ảnh](../../listener/src/tg_triage/bug_vault.py) | `gd2store` kiểm cặp ảnh đã che, ghi ảnh và biên nhận riêng. Thêm tệp vào cặp có thể làm lần xác minh sau thất bại. |
| [Công bố](../../listener/src/tg_triage/gd2_publish.py) | Khi được phép, đính cặp ảnh qua editor GitHub và cập nhật phần GĐ2 trên issue đã xác minh. |
| [CLI offline](../../scripts/evidence-run.py) | Tạo thư mục hồ sơ, khởi tạo runbook, tạo nhật ký trống và in bảng kiểm kê. |

### Hồ sơ tự động cho Bug Webapp đã có ticket

Worker lấy thư mục chứa `[gd2].db_path` làm gốc. Với đường dẫn triển khai mẫu, mỗi lượt có hai tệp nội bộ như sau.

```text
/var/lib/tg-gd2/evidence/tickets/<owner>/<repo>/ticket-<number>/run-<run>/
├── RUNBOOK.md
└── tool-calls.jsonl
```

- `<run>` là 32 ký tự hex trong `gd2_captures.run`, trùng với tên thư mục ảnh của `gd2store`. Thư mục hồ sơ trên Linux có quyền `0700`, tệp có quyền `0600`. Không sao chép ảnh sang đây. Worker không gửi hai tệp lên GitHub hoặc Telegram.
- Trước khi gọi trình duyệt, worker lưu mã lượt và khởi tạo trọn bộ hai tệp. Nếu bước này lỗi, worker ghi `RunbookError` khi DB còn ghi được. Lỗi tính vào số lần thử của job, chưa trừ hạn mức chụp. Kiểm quyền và dung lượng trước lần thử tiếp theo.
- Nhật ký bao gồm các lệnh worker thực sự gọi để chụp và kiểm ảnh, `gd2play.capture` và `gd2store.read`. Ghép `started` với `finished` theo `call_id`. Mỗi sự kiện có giờ UTC, bước, job và run. Sự kiện kết thúc ghi thời lượng và trạng thái. Bước đọc kiểm mẫu đo, đối chiếu metadata nếu có, rồi kiểm nội dung và hash hai ảnh. Chỉ cặp hợp lệ mới có kết luận và hash từng ảnh trong runbook.
- Mục quyết định tóm tắt căn cứ và thao tác. Phạm vi ghi bắt đầu sau khi lập kế hoạch, kết thúc ở khâu xác minh cặp ảnh. Không suy diễn thao tác nội bộ của Playwright, lần gọi model hay kết quả công bố. Không ghi prompt, tin nhắn, khóa phê duyệt, ảnh thô, URL hoặc nội dung lỗi gốc.
- Khi mất phản hồi, worker ghi lần đọc lại với `recovery=true` vào cùng lượt. Lệnh dang dở hiện `unknown`. Chụp lại tạo mã lượt mới. Lượt cũ từ bản chưa có nhật ký chỉ ghi những lần gọi mới quan sát được.
- Bảng tạm `gd2_runbooks` trong DB riêng của worker giữ sự kiện đã lọc cho lượt đang mở hoặc chờ ghi. Mỗi vòng quét thử ghi lại hồ sơ còn thiếu, kể cả khi cặp ảnh đã lưu. Việc ghi lại tệp không gọi trình duyệt. Nếu nội dung JSONL xung đột, giữ nguyên tệp để vận hành đối soát theo [bàn giao §2](code-repro-runtime-noissue_handoff_261216_v1.0.0.md). DB và biên nhận quyết định trạng thái lưu và công bố.

## 8. Technical · Đề xuất cho hồ sơ riêng của một lượt

1. **Cấp chỗ.** Host tạo ID ngẫu nhiên duy nhất kèm giờ UTC, khóa theo run và tạo thư mục độc quyền. Chỉ tài khoản dịch vụ được đọc ghi. Kiểm tra đường dẫn nằm trong gốc, từ chối liên kết tượng trưng và thành phần đường dẫn từ nội dung chat. Nếu thiếu dung lượng, ghi lỗi vào chỉ mục rồi dừng trước khi chạy.
2. **Ghi từng bước.** Tạo runbook ở trạng thái đang chạy. Ghi sự kiện bắt đầu trước khi gọi tool và sự kiện kết thúc ngay khi nhận kết quả. Dùng cùng `call_id`. Cập nhật runbook qua tệp tạm và đổi tên nguyên tử. Lọc dữ liệu trước khi ghi, gồm lỗi tool, URL, console và network. Không lưu mật khẩu, cookie, token, prompt hay dữ liệu khách trong nhật ký. Chặn chụp màn hình nhập bí mật.
3. **Chốt lượt.** Manifest lưu phiên bản định dạng, job, run, lượt trước, thời điểm, môi trường, vai, viewport, kết luận từng chặng và danh sách tệp gồm đường dẫn, bước, loại, số byte, SHA-256. Bao gồm runbook và nhật ký đã chốt, loại trừ chính manifest. Kiểm tra tệp tồn tại và khớp hash. Nếu mất tệp, đánh dấu thiếu evidence. Không suy ra lỗi ứng dụng từ lỗi lưu ảnh.
4. **Phục hồi.** Sau khi xác nhận worker cũ đã dừng, dựng lại runbook từ các sự kiện hoàn chỉnh. Lệnh thiếu kết quả mang trạng thái chưa rõ. Đối chiếu tác động trước khi cân nhắc chạy lại. Khi đã xác minh cần chụp lại và còn trong hạn mức được duyệt, cấp run mới. Chỉ chuyển hồ sơ riêng, giữ nguyên cặp ảnh của worker. Không tự lặp thao tác ghi.
5. **Gắn ticket.** Nếu ticket đã có, tạo trực tiếp dưới ticket. Nếu chưa có, giữ tại pending cho tới khi xác minh đúng repo và số issue. Ghi ý định di chuyển vào chỉ mục, đổi tên từng thư mục run đã chốt trên cùng filesystem rồi cập nhật chỉ mục. Khi gián đoạn, so run ID và manifest ở cả hai đầu. Nếu xung đột, giữ nguyên để kiểm tra. Không tạo lại issue chỉ vì mất phản hồi. Giữ liên kết ticket và kết quả upload trong chỉ mục để khỏi sửa bộ tệp đã chốt.
6. **Công bố.** Nghiệm thu chụp với `[gd2].publish = false`. Khi có phê duyệt riêng, đối chiếu actor, repo, issue, quyền chọn tệp, hash và biên nhận trước khi gửi. Giữ nguyên trạng thái chưa rõ để đối soát. Không tải qua GitHub Release hoặc đưa hồ sơ, runbook, nhật ký tool và log thô lên ticket.
7. **Dọn dẹp.** [Chính sách GĐ2 §8.2](../02-engineering/code-repro-runtime/plan.md) giữ ảnh hợp lệ **7 ngày sau đối soát cuối**. Tách lượt chưa rõ và khóa dọn khi đang điều tra. Cần xác minh hạn mức đĩa, quyền và cơ chế dọn trước khi vận hành. CLI hiện chỉ kiểm kê, không xóa tệp.

## 9. To-Do List

### Kiểm tra offline từ checkout Codegraph hoặc main

Trước khi tạo PR hoặc chuẩn bị triển khai, đọc [checklist và cách đối chiếu hai nhánh](code-repro-runtime-noissue_handoff_261216_v1.0.0.md).

Bước đầu chạy offline bằng Python 3.12 trở lên. Chọn thư mục riêng đã tồn tại, ngoài repo và chỉ cho người vận hành truy cập. Ví dụ dùng một thư mục tạm mới trong PowerShell.

```powershell
$root = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
$run = python scripts/evidence-run.py init --root $root --job j42 --env staging
python scripts/evidence-run.py inventory $run
```

Khi đã có ticket, thêm cả `--repo owner/repo --ticket 221` vào lệnh init. Mỗi lần init tạo một lượt mới. Dùng mã ASCII gồm chữ, số, gạch nối và gạch dưới. Runbook điền sẵn định danh, giờ bắt đầu và môi trường. Người chạy điền các trường còn lại. Nhật ký tool ban đầu rỗng.

Chạy inventory khi đã ngừng ghi. JSON trên stdout liệt kê đường dẫn, số byte và SHA-256, bỏ qua manifest ở gốc. Đây là đầu vào cho bước chốt manifest sau này. Công cụ chưa tự chụp, ghi sự kiện, di chuyển pending, công bố hay xóa dữ liệu.

- [x] CLI offline tạo thư mục từng lượt và kiểm kê tệp.
- [x] Worker tách hồ sơ khỏi kho ảnh, đối chiếu mã job và run, giữ liên kết sau phục hồi.
- [x] Worker ghi sự kiện đã lọc và sinh [runbook theo sáu mục của mẫu](../templates/code-repro-runtime-noissue_runbook_261214_v1.0.0.md). Xem [cách kiểm tra và phạm vi thử riêng](code-repro-runtime-noissue_handoff_261216_v1.0.0.md#3-checklist-trước-khi-tạo-pr).
- [ ] Chốt manifest cho hồ sơ mở rộng.
- [ ] Kiểm phục hồi khi chuyển hồ sơ từ pending, mất phản hồi và thiếu dung lượng. Xác minh chính sách 7 ngày bằng dữ liệu giả trước khi xét dọn tự động.
- [ ] QA và vận hành ghi kết quả trên đúng bản ứng viên. Dùng [runbook worker](../02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md) cho các bước trên gateway.

## 10. Test Cases

Các ca dưới đây dùng để nghiệm thu phương án mở rộng. Chưa có kết quả chỉ từ việc chạy CLI.

| Ca | Thao tác | Kết quả cần thấy |
|---|---|---|
| 01 | Chạy trước khi có issue, cấp số rồi ngắt giữa lúc chuyển | Khởi động lại tìm được đúng một bản mỗi run, mọi liên kết tương đối còn dùng được |
| 02 | Hai worker cùng giây, cùng ticket, thêm một lần thử lại | Ba run riêng, truy ngược đúng job, không ghi đè |
| 03 | Chặn bước ghi trên Prod, chuyển Staging nếu được duyệt | Hai chặng riêng, không gửi lệnh ghi trên Prod, kết luận ghi rõ môi trường |
| 04 | Đăng nhập lỗi trước khi có ảnh hoặc ngắt giữa tool | Runbook chỉ rõ bước dừng, không bịa ảnh, không tự lặp lệnh chưa rõ kết quả |
| 05 | Cài chuỗi bí mật giả vào lỗi, URL và console, đặt `publish = false` | Không thấy chuỗi trong hồ sơ, issue giữ nguyên, có mã run |
| 06 | Cho phép ảnh, giả lập mất phản hồi upload | Đối soát biên nhận và URL trước khi tiếp tục, không đính trùng |
| 07 | Thay ảnh sau khi chốt, thử đường dẫn ngoài gốc, mô phỏng đầy đĩa | Phát hiện sai hash, từ chối ghi ngoài gốc, báo lỗi lưu rõ ràng |
| 08 | Chạy báo cáo với lượt quá hạn, đang chạy, giữ điều tra và bản duy nhất | Phân đúng nhóm, báo số byte, không xóa tệp |
| 09 | Hết 5 phút hoặc hết hai lần thử lại | Dừng, giữ lịch sử và nêu bước cần người kiểm tra |

## Related Documents

- [Master GĐ2](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product GĐ2](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md)
- [Bàn giao cho PR và triển khai](code-repro-runtime-noissue_handoff_261216_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md)

## Changelog

| Phiên bản | Ngày giờ VN | Nội dung |
|---|---|---|
| v1.0.3 | 17/12/2026 11:22 | Xác định bước tạo hồ sơ trong kho công cụ của PR #74 và các trường hợp chỉ xử lý chữ. |
| v1.0.2 | 16/12/2026 20:32 | Tách hồ sơ tự động của worker khỏi CLI, hướng dẫn tra cứu và phục hồi nhật ký. |
| v1.0.1 | 16/12/2026 18:20 | Tách phương án offline khỏi worker, cập nhật thời hạn lưu, cách đính ảnh và điểm bàn giao. |
| v1.0.0 | 14/12/2026 01:11 | Đề xuất cấu trúc lưu trữ, runbook, phục hồi và kiểm thử offline. |
