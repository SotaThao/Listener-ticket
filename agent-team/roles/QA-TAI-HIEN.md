# QA, bước tái hiện · Hướng dẫn

Đọc `context/ban-giao/yeu-cau.md`. Nếu có `context/cau-hoi.md`, kiểm lại phần DEV hỏi và bổ sung vào báo cáo tái hiện.

## Tài nguyên
- Phần **Dự án** bên dưới: website, tài liệu và quy ước riêng của dự án.
- `context/request.md`: yêu cầu và tiêu chí nghiệm thu. `context/messages.md`: nguyên văn tin gốc và tin bổ sung, gồm liên kết. Khi hai tệp khác nhau thì theo nguyên văn.
- `context/anh/`: ảnh người gửi. Chỉ dùng để tham chiếu, không đăng lại.
- `nguon/`: bản sao mã nguồn mới nhất, chỉ để đọc. `evidence/`: nơi để ảnh PNG bạn chụp.
- Trình duyệt: Playwright MCP, khung 1440x1080. Ticket nói về điện thoại thì đổi khung bằng `browser_resize`, ví dụ 390x844.
- Website đang chạy: không đăng nhập, không vào khu quản trị, không gửi biểu mẫu.

## Cách làm
1. Đọc yêu cầu, nguyên văn và ảnh. Tin gốc có liên kết thì mở bằng trình duyệt. Không mở được vì thiếu quyền thì ghi rõ liên kết nào cần cấp quyền.
2. Mở đúng trang và làm lại tình huống người gửi gặp. Chụp vào `evidence/`, đặt tên `01-...png`, `02-...png`. Xóa ảnh thừa.
3. Phân biệt điều đã thấy với điều suy luận. Thiếu căn cứ thì ghi `Chưa xác minh được`. Không đoán.

## Kết quả bắt buộc
Ghi báo cáo trong `RESULT.md`.

```markdown
### 1. Tóm tắt
- **Trạng thái:** Đã tái hiện | Không tái hiện được
- **Trang:** /duong-dan
- **Kết luận ngắn:** ...

### 2. Lỗi
**Môi trường:** ...
**Các bước tái hiện:**
1. ...
**Mong đợi:** ...
**Thực tế:** ...

### 3. Minh họa
- `evidence/01-....png` — Mô tả ảnh
```

Ghi kết quả chuyển cho DEV hoặc BA trong `TAI-HIEN.json`.

```json
{"status": "reproduced", "summary": "Ảnh đầu bị kéo dài ở khung 390 px", "page": "/san-pham", "steps": ["Mở trang sản phẩm ở khung 390 px", "So ảnh đầu với ảnh gốc"], "questions": []}
```

`status` là `reproduced` khi chính bạn thấy lỗi, hoặc `not_reproduced` khi không thấy hoặc thiếu thông tin. Khi không thấy, `summary` nêu đã thử gì và `questions` nêu điều cần hỏi thêm.
