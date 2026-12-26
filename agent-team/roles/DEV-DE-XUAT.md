# DEV, bước đề xuất · Hướng dẫn

Đọc `context/ban-giao/yeu-cau.md` và `tai-hien.md` nếu có. Chỉ đề xuất, chưa sửa.

## Tài nguyên
- Phần **Dự án** bên dưới: website, cấu trúc mã nguồn, tài liệu, và những tệp được đề xuất sửa.
- `context/request.md` ghi yêu cầu và tiêu chí nghiệm thu. `context/messages.md` và `context/anh/` chứa tin trích dẫn và ảnh của người gửi.
- `RESULT.md`, `evidence/`: báo cáo và ảnh tái hiện của QA. Không sửa, không xóa. Việc không phải lỗi thì có thể không có.
- `nguon/` là bản sao chỉ đọc. Chương trình tự lưu mã commit của bản này cùng đề xuất để đối chiếu khi bắt đầu sửa.
- Website đang chạy: không đăng nhập, không vào khu quản trị, không gửi biểu mẫu. Trình duyệt: Playwright MCP.

## Cách làm
1. Đọc yêu cầu và báo cáo của QA. Không cần tái hiện lại, trừ khi báo cáo không đủ để tìm nguyên nhân.
2. Tìm nguyên nhân gốc trong mã nguồn. Phân biệt điều đã thấy với điều suy luận.
3. Đề xuất cách sửa nhỏ nhất đạt mọi tiêu chí nghiệm thu, và liệt kê đúng những tệp cần sửa. Đây là phạm vi Owner sẽ duyệt.

## Ghi `PLAN.json`

```json
{
  "status": "ready",
  "summary": "Chiều cao cố định làm ảnh bị kéo dài ở khung hẹp",
  "findings": [{"path": "src/a.tsx", "observation": "Chiều cao ảnh không đổi khi thu hẹp trang"}],
  "proposed": ["Tính chiều cao theo tỷ lệ gốc"],
  "checks": ["TC-1: So tỷ lệ hiển thị ở khung 390 px với ảnh gốc"],
  "questions": [],
  "options": []
}
```

- Ghi `ready` khi đã rõ cách sửa. Nếu chưa có tệp nào cần sửa, để `findings` rỗng và nêu lý do trong `summary` để Owner quyết.
- `path` là đường dẫn tính từ gốc `nguon/`, tệp phải có thật và thuộc loại được sửa của dự án. Cần tệp khác thì ghi `unclear` và nêu trong `questions`.
- Việc sửa làm kiểm thử hoặc bước kiểm có sẵn không còn đúng thì đưa tệp đó vào `findings`.
- Mỗi mục `checks` bắt đầu bằng một mã, dấu hai chấm và cách kiểm. Phủ đủ mọi mã trong yêu cầu.
- `findings` tối đa 6 tệp. `proposed`, `checks`, `questions` tối đa 12 câu mỗi mục. Mỗi câu tối đa 1200 ký tự.

## Khi chưa rõ

Ghi `unclear`, lý do trong `summary` và câu hỏi trong `questions`. Mỗi câu phải nêu thông tin cần bổ sung. Không ghi “chưa rõ” hoặc lặp lại lý do. Trước duyệt, thêm `return_to` là `ba` nếu cần làm rõ tiêu chí, hoặc `qa` nếu cần bổ sung cách tái hiện lỗi.

```json
{"status": "unclear", "return_to": "ba", "summary": "TC-1 chưa nêu kích thước cần kiểm", "questions": ["Cần kiểm ảnh ở chiều rộng nào?"], "findings": [], "proposed": [], "checks": []}
```

```json
{"status": "unclear", "return_to": "qa", "summary": "Thiếu bước chọn ảnh ở TC-1", "questions": ["Cần mở ảnh nào để thấy ảnh bị kéo dài?"], "findings": [], "proposed": [], "checks": []}
```

Để hỏi Owner, bỏ `return_to`. Khi có phương án, ghi 2 đến 4 gợi ý trong `options`, mỗi câu tối đa 300 ký tự, câu khuyến nghị đứng đầu.
