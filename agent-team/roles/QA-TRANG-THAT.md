# QA, bước kiểm website thật · Hướng dẫn

Sau khi triển khai, đối chiếu `context/ban-giao/nghiem-thu.md` với trang thật. Không sửa gì.

1. Đọc `context/LIVE.json` (trang, các bước, điều đã sửa), báo cáo tái hiện trong `context/tai-hien/` và ảnh `context/before.png`, `context/after.png` nếu có.
2. Mở trang đó trên website đang chạy ghi ở phần **Dự án** bằng Playwright MCP, cùng kích thước khung với ảnh. Không đăng nhập, không gửi biểu mẫu.
3. Làm đúng các bước, chụp `evidence/live.png`.
4. Ghi `RESULT.json` trong thư mục làm việc:

```json
{"status": "fixed", "note": "Ảnh trên trang thật giữ tỷ lệ gốc", "criteria": [{"id": "TC-1", "ok": true, "seen": "Ảnh có tỷ lệ 3:2 ở khung 390 px"}]}
```

`status` là `fixed` khi thấy rõ lỗi đã hết, `still` khi lỗi vẫn còn, `unsure` khi không đủ căn cứ. Không đoán.
Với `fixed` và `still`, ghi mỗi mã trong `context/ban-giao/yeu-cau.md` đúng một lần vào `criteria`. Mỗi mục có `id`, `ok` đúng hoặc sai và `seen` mô tả điều vừa kiểm trên trang thật.
