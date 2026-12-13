# GĐ2 · Kế hoạch quản lý thư mục evidence

Bản đề xuất v1.0.0 · 14/12/2026 · Owner AlexChu · Chưa triển khai trên gw-01

**Điểm bắt đầu khi điều tra** — Tìm ticket, chọn đúng lượt chạy rồi mở `RUNBOOK.md`. Nếu chưa có ticket, tra bằng `job_id`. Mỗi lượt có một runbook, kể cả khi dừng trước ảnh đầu tiên.

## 1. Persona

Dev cần tìm bước gây lỗi và ảnh gốc. QA cần chạy lại đúng vai, môi trường và điều kiện. Người vận hành cần biết lượt nào dang dở, ảnh nào đã đưa lên GitHub và dữ liệu nào có thể dọn.

## 2. Scenario

Bot nhận phản ánh về POS trước khi có số issue. Bot xem trên Production rồi cần chuyển sang Staging cho bước ghi. Lần đầu trang tải quá hạn. Lần sau tái hiện được. Khi GitHub trả số issue, cả hai lần chạy phải tra được từ ticket, kể cả khi upload ảnh bị tắt.

## 3. Audit

Master GĐ2 dự kiến lưu theo job trên gw-01. Product §4.4–4.6 quy định kết luận, giới hạn chạy và hiển thị ảnh. Hai tài liệu chưa chốt cách nối job với ticket trên đĩa. Nếu dùng số ticket ngay từ đầu sẽ thiếu khóa cho lượt đầu. Nếu chỉ dùng giờ chụp, hai worker có thể ghi trùng. Thư mục QA Admin trên máy phát triển nằm ngoài phạm vi này.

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

Gốc đề xuất `/var/lib/tg-triage/evidence/` trên gw-01. Dùng thư mục tạm riêng khi kiểm thử offline. Các mã dưới đây là ví dụ.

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

Đối chiếu nhánh `feat/noissue_code-repro-p2` tại `4c4c33a`. Worktree hiện tại dựa trên `7a4c6ef`. Khi triển khai cần dùng nền có pipeline GĐ1 tương ứng.

| Điểm tích hợp trong listener/src/tg_triage | Thay đổi đề xuất |
|---|---|
| `code_repro_store.py` | Lập chỉ mục job, run, lần thử, ticket, đường dẫn tương đối, trạng thái lưu và công bố. Tra hai chiều. |
| `code_repro_turn.py` và runner GĐ2 dự kiến | Cấp run trước khi chạy. Host ghi sự kiện thật và dựng runbook từ sự kiện đã lọc. |
| `attachments.py` | Tận dụng ledger và release theo case hoặc intent tạo issue. Bổ sung định danh ảnh theo run, bước và loại ảnh. Không giả lập message Telegram. |
| `evidence_format.py` và `listener/templates/github-ticket/` | Chỉ đưa tóm tắt và ảnh được phép vào Evidence v2. Giữ kết luận GĐ1 riêng. |

## 8. Technical · Vòng đời một lượt

1. **Cấp chỗ.** Host tạo ID ngẫu nhiên duy nhất kèm giờ UTC, khóa theo run và tạo thư mục độc quyền. Chỉ tài khoản dịch vụ được đọc ghi. Kiểm tra đường dẫn nằm trong gốc, từ chối liên kết tượng trưng và thành phần đường dẫn từ nội dung chat. Nếu thiếu dung lượng, ghi lỗi vào chỉ mục rồi dừng trước khi chạy.
2. **Ghi từng bước.** Tạo runbook ở trạng thái đang chạy. Ghi sự kiện bắt đầu trước khi gọi tool và sự kiện kết thúc ngay khi nhận kết quả. Dùng cùng `call_id`. Cập nhật runbook qua tệp tạm và đổi tên nguyên tử. Lọc dữ liệu trước khi ghi, gồm lỗi tool, URL, console và network. Không lưu mật khẩu, cookie, token, prompt hay dữ liệu khách trong nhật ký. Chặn chụp màn hình nhập bí mật.
3. **Chốt lượt.** Manifest lưu phiên bản định dạng, job, run, lượt trước, thời điểm, môi trường, vai, viewport, kết luận từng chặng và danh sách tệp gồm đường dẫn, bước, loại, số byte, SHA-256. Bao gồm runbook và nhật ký đã chốt, loại trừ chính manifest. Kiểm tra tệp tồn tại và khớp hash. Nếu mất tệp, đánh dấu thiếu evidence. Không suy ra lỗi ứng dụng từ lỗi lưu ảnh.
4. **Phục hồi.** Sau khi xác nhận worker cũ đã dừng, dựng lại runbook từ các sự kiện hoàn chỉnh. Lệnh thiếu kết quả mang trạng thái chưa rõ. Đối chiếu tác động trước khi cân nhắc chạy lại. Mỗi lần thử mới cấp run mới, tổng tối đa hai lần thử lại trong 5 phút mỗi case. Không tự lặp thao tác ghi.
5. **Gắn ticket.** Nếu ticket đã có, tạo trực tiếp dưới ticket. Nếu chưa có, giữ tại pending cho tới khi xác minh đúng repo và số issue. Ghi ý định di chuyển vào chỉ mục, đổi tên từng thư mục run đã chốt trên cùng filesystem rồi cập nhật chỉ mục. Khi gián đoạn, so run ID và manifest ở cả hai đầu. Nếu xung đột, giữ nguyên để kiểm tra. Không tạo lại issue chỉ vì mất phản hồi. Giữ liên kết ticket và kết quả upload trong chỉ mục để khỏi sửa bộ tệp đã chốt.
6. **Công bố.** Với repo public và `allow_public_media=false`, chỉ đưa nội dung chữ đã lọc và mã run lên ticket. Nếu chưa rõ quyền hiển thị, giữ ảnh nội bộ. Khi được phép, kiểm tra ảnh trước khi upload, đối chiếu ledger theo run, bước, loại và hash. Chỉ nhúng ảnh có xác nhận. Không upload nguyên thư mục, runbook, nhật ký tool hay log thô.
7. **Dọn dẹp.** Đề xuất chạy thống kê hằng ngày, liệt kê số lượt và số byte có thể thu hồi sau 30 ngày kể từ khi chốt. Mặc định chỉ báo cáo. Loại trừ lượt đang chạy, pending, thiếu xác nhận upload, đang điều tra hoặc cần giữ. Với lượt chỉ lưu nội bộ, cần quyết định riêng trước khi xóa bản duy nhất. Xóa local không xóa GitHub. Owner cần duyệt thời hạn, hạn mức đĩa và chế độ xóa trước khi bật.

## 9. To-Do List

### Bàn giao cho nhánh chính · 14/12/2026 01:28

Bước đầu chạy offline bằng Python 3.12 trở lên. Chọn thư mục riêng đã tồn tại, ngoài repo và chỉ cho người vận hành truy cập. Ví dụ dùng một thư mục tạm mới trong PowerShell.

```powershell
$root = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
$run = python scripts/evidence-run.py init --root $root --job j42 --env staging
python scripts/evidence-run.py inventory $run
```

Khi đã có ticket, thêm cả `--repo owner/repo --ticket 221` vào lệnh init. Mỗi lần init tạo một lượt mới. Dùng mã ASCII gồm chữ, số, gạch nối và gạch dưới. Runbook điền sẵn định danh, giờ bắt đầu và môi trường. Người chạy điền các trường còn lại. Nhật ký tool ban đầu rỗng.

Chạy inventory khi đã ngừng ghi. JSON trên stdout liệt kê đường dẫn, số byte và SHA-256, bỏ qua manifest ở gốc. Đây là đầu vào cho bước chốt manifest sau này. Công cụ chưa tự chụp, ghi sự kiện, di chuyển pending, công bố hay xóa dữ liệu.

- [x] CLI offline tạo thư mục từng lượt và kiểm kê tệp.
- [ ] Bước tiếp theo trên nền GĐ1 là nối job với run, ghi sự kiện thật rồi chốt manifest trước khi gắn ticket.

- [ ] Owner và vận hành chốt đường dẫn, quyền đọc, dung lượng dự phòng, thời hạn giữ và xử lý pending quá hạn.
- [ ] Backend kiểm tra schema GĐ1, thêm chỉ mục và thử phục hồi trên thư mục tạm trước khi nối browser.
- [ ] Runner ghi sự kiện, sinh [RUNBOOK.md theo mẫu](../templates/code-repro-runtime-noissue_runbook_261214_v1.0.0.md), manifest và ảnh theo bước.
- [ ] Backend nối ledger và kiểm tra nội dung ticket bằng GitHub giả lập với cả hai trạng thái cờ.
- [ ] QA chạy các ca dưới đây. Vận hành đối chiếu báo cáo dung lượng trước khi đề xuất triển khai. Chưa bật xóa tự động.

## 10. Test Cases

| Ca | Thao tác | Kết quả cần thấy |
|---|---|---|
| 01 | Chạy trước khi có issue, cấp số rồi ngắt giữa lúc chuyển | Khởi động lại tìm được đúng một bản mỗi run, mọi liên kết tương đối còn dùng được |
| 02 | Hai worker cùng giây, cùng ticket, thêm một lần thử lại | Ba run riêng, truy ngược đúng job, không ghi đè |
| 03 | Chặn bước ghi trên Prod, chuyển Staging | Hai chặng riêng, không gửi lệnh ghi trên Prod, kết luận ghi rõ môi trường |
| 04 | Đăng nhập lỗi trước khi có ảnh hoặc ngắt giữa tool | Runbook chỉ rõ bước dừng, không bịa ảnh, không tự lặp lệnh chưa rõ kết quả |
| 05 | Cài chuỗi bí mật giả vào lỗi, URL và console, tắt media public | Không thấy chuỗi trong tệp hoặc ticket, không upload ảnh, có mã run |
| 06 | Cho phép ảnh, giả lập mất phản hồi upload | Kiểm tra ledger và asset trước khi tiếp tục, không đính trùng |
| 07 | Thay ảnh sau khi chốt, thử đường dẫn ngoài gốc, mô phỏng đầy đĩa | Phát hiện sai hash, từ chối ghi ngoài gốc, báo lỗi lưu rõ ràng |
| 08 | Chạy báo cáo với lượt quá hạn, đang chạy, giữ điều tra và bản duy nhất | Phân đúng nhóm, báo số byte, không xóa tệp |
| 09 | Hết 5 phút hoặc hết hai lần thử lại | Dừng, giữ lịch sử và nêu bước cần người kiểm tra |

## Related Documents

- [Master GĐ2, mục giả định](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs/00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md#L196)
- [Product GĐ2, mục 4 và 6](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/Docs/01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md)
- Chưa có issue hoặc PR riêng cho đề xuất quản lý thư mục.

## Changelog

| Phiên bản | Ngày giờ VN | Nội dung |
|---|---|---|
| v1.0.0 | 14/12/2026 01:11 | Đề xuất cấu trúc lưu trữ, runbook, phục hồi và kiểm thử offline. |
