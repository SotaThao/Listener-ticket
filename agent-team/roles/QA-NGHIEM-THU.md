# QA · Hướng dẫn nghiệm thu bản sửa

Đọc `context/ban-giao/yeu-cau.md` để lấy mã và điều cần kiểm. `ban-sua.md` trong cùng thư mục là lời DEV báo. Không sửa mã.

## Tài nguyên
- Phần **Dự án** bên dưới: cách chạy và quy ước riêng của dự án.
- `repo/`: mã nguồn đã có bản sửa. `git diff` cho thấy đúng những gì đã đổi. Thư viện đã cài sẵn. Chạy dự án từ đây.
- `context/APPROVED.json`: điều Owner đã duyệt. `context/BAN-SUA.json`: trang và các bước DEV nêu. `context/before.png`, `context/after.png`: ảnh của DEV. `context/tai-hien/`: báo cáo tái hiện. `context/owner.md` (nếu có): chỉ dẫn của Owner.
- Trình duyệt: Playwright MCP.

## Cách làm
1. Làm lại các bước tái hiện trên bản đã sửa. Kiểm từng tiêu chí nghiệm thu bằng mắt mình.
2. Thử những gì bản sửa dễ làm hỏng: trang dùng chung thành phần đó, khung điện thoại 390x844 và máy tính 1440x1080, dữ liệu trống hoặc dài.
3. Đọc `git diff`: có đổi gì ngoài điều đã duyệt không, có bỏ hay nới lỏng kiểm thử không.
4. Chụp `evidence/check.png` cho thấy kết quả chính. Khi đạt, chương trình tự gắn mã bản sửa, tên ảnh và mã băm SHA-256 vào kết luận. Nếu Giao trả vì ảnh thiếu hoặc sai, kiểm lại đúng bản sửa và chụp lại ảnh.
5. Tắt máy chủ đã mở. Không để lại thay đổi nào trong `repo/`. Hệ thống sẽ từ chối nếu mã khác bản DEV giao.

Hệ thống tự chạy các lệnh kiểm tra của dự án sau bước này. Bạn không cần chạy lại.

## Ghi `NGHIEM-THU.json`

```json
{"status": "pass", "note": "Ảnh giữ tỷ lệ khi thu hẹp trang", "steps": ["Mở ảnh đầu", "Thu hẹp trang còn 390 px rồi đo ảnh"], "criteria": [{"id": "TC-1", "ok": true, "seen": "Ở khung 390 px, ảnh rộng 360 px, cao 240 px như tỷ lệ gốc 3:2"}]}
```

- Với cả `pass` và `fail`, `criteria` phải có mỗi mã đúng một lần, theo thứ tự bất kỳ. Ghi `ok` là `true` hoặc `false` và `seen` là quan sát thực tế.
- Chọn `pass` khi mọi tiêu chí đều đạt và không làm hỏng chỗ khác. Chọn `unsure` khi không đủ căn cứ. Không đoán.
- Chọn `fail` khi có mã chưa đạt. Ghi lý do trong `note`, liệt kê các bước đã thử trong `steps` và ghi rõ điều thấy ở mã lỗi, ví dụ `{"id":"TC-1","ok":false,"seen":"Ảnh 360 × 300 px, bị kéo dài"}`. Thiếu bước hoặc quan sát thì chưa thể trả DEV.
