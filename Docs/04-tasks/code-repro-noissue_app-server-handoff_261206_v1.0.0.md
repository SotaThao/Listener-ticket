# Bàn giao Code Repro qua Codex App Server

**Cập nhật 06/12/2026 · v1.0.0 · Owner AlexChu**

Nhánh `feat/noissue_code-repro-p2` bàn giao các thay đổi Evidence tóm tắt, chặn đường dẫn nhạy cảm và adapter thử nghiệm cho Codex App Server. Adapter nhận socket Unix do người vận hành cấu hình. Nó trả kết quả qua giao diện `RouterReply` để Code Repro áp cùng bộ kiểm quyền đọc và xác minh bằng chứng đang có.

## Trạng thái đã xác minh

| Hạng mục | Kết quả |
| --- | --- |
| Listener bản `d3b5406` | Cài và kiểm tra trên máy thử nghiệm. Tuyến của daemon đã khôi phục về cấu hình vận hành sau các ca thử. |
| Knowledge MCP | Gọi trực tiếp với tri thức và danh mục đúng phiên bản đã duyệt. Git đọc theo các ref đã ghim. |
| Lượt 1 thật | Chạm giới hạn gói dữ liệu của adapter thử nghiệm. Ca chuyển xử lý nội bộ trước GitHub POST. |
| Lượt 2 thật | Đã vượt giới hạn gói cũ. Mô hình dùng hết lượt phân tích trước khi trả kết luận. Ca chuyển xử lý nội bộ. |
| Lượt 3 thật | Mô hình trả kết luận nhưng Listener từ chối với `invalid_contract`. Ca chuyển xử lý nội bộ. Cả ba lượt không tạo issue. |
| Kết luận JSON có kiểu | Qua phép thử OAuth riêng với hai biến thể `matched` và `need_info`. Cả hai qua `validate_result` và render Evidence tóm tắt. Smoke của adapter bàn giao trả `need_info` hợp lệ ở cả hai đầu vào kiểm thử. Còn cần thử lại trong luồng Telegram thật. |

## Điểm tích hợp

1. Chuẩn bị App Server trong tiến trình cô lập, với thư mục làm việc chỉ đọc và socket Unix riêng. Phép thử dùng giao thức stdio của App Server 0.169.1 được chuyển tiếp qua socket. Dịch vụ xác thực và quyền ghi GitHub nằm ở các tiến trình do môi trường vận hành quản lý.
2. Gọi `connect_app_server_chat(socket_path, workspace=..., model=..., cancel=...)` trong phạm vi đúng một ca QA. Truyền callback nhận được vào `run_turn(..., chat=chat, models=(model,))`. Dùng mã model gốc của App Server ở cả hai lời gọi. Adapter chỉ đề xuất các công cụ đọc trong hợp đồng hiện có. Worker Listener thực thi công cụ và giữ chức năng kiểm chứng kết quả.
3. Khi gần hết ngân sách lượt, adapter yêu cầu mô hình chốt kết luận theo schema JSON đúng kiểu. Kết luận có thể là cần thêm thông tin hoặc không tìm thấy, tùy bằng chứng đã chứng minh. Giữ kiểm tra `validate_result` và cổng tạo issue của Listener.
4. Nghiệm thu bằng một tin Telegram mới trong nguồn QA được duyệt. Trước khi ghi, xác nhận nguồn, lượt App Server, `mode=mcp`, hợp đồng Evidence, đích repo và mẫu Bug. Đọc lại issue đã tạo, đối chiếu body/comment không có trích đoạn mã, rồi lưu biên nhận. Các ca đã kết thúc giữ nguyên kết quả xử lý nội bộ.

Mô-đun bàn giao dùng được như một transport riêng. Việc gắn vào tiến trình live cần cấu hình và phê duyệt của môi trường tiếp nhận. Các thông tin xác thực được cấp qua cơ chế của môi trường.

## Tài liệu liên quan

- [Adapter Codex App Server](../../listener/src/tg_triage/codex_app_server.py) · [Vòng lặp Code Repro](../../listener/src/tg_triage/code_repro_turn.py)
- [Master Doc](../00-master/code-repro-noissue_master_261202_v1.0.0.md) · [Engineering Doc](../02-engineering/code-repro-noissue_engineering_261202_v1.0.0.md) · [QA Doc](../03-qa/code-repro-noissue_qa_261205_v1.0.0.md)
- [Kế hoạch P2 và các cổng kiểm thử](code-repro-noissue_tasks_261203_v1.0.0.md) · [Mẫu GitHub ticket](../templates/github-ticket/README.md)

## Changelog

| Phiên bản | Thời điểm UTC+7 | Thay đổi |
| --- | --- | --- |
| v1.0.0 | 06/12/2026 14:24 | Bàn giao adapter, kết quả QA và tiêu chí nghiệm thu ca thật. |
