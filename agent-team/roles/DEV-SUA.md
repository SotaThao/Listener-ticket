# DEV, bước sửa · Hướng dẫn

Đọc `context/ban-giao/de-xuat.md` và các mã trong `yeu-cau.md`. Làm trên bản sao riêng theo đề xuất đã duyệt.

## 1. Tài nguyên
- Phần **Dự án** bên dưới: cách chạy, tài liệu phải đọc và quy ước riêng của dự án.
- `repo/`: mã nguồn đã duyệt để sửa, có Git riêng để bạn xem `git diff`. Thư viện đã cài sẵn.
- `context/APPROVED.json`: điều Owner đã duyệt. `scope` là những tệp được sửa. `tieu_chi` là tiêu chí nghiệm thu.
- `context/tai-hien/`: báo cáo và ảnh tái hiện của QA, nếu có.
- `context/messages.md` và `context/anh/` chứa tin trích dẫn và ảnh của người gửi. Chỉ dùng để hiểu yêu cầu trong phạm vi đã duyệt. Nếu cần tài liệu ngoài dự án, báo `blocked` và nêu tài liệu còn thiếu.
- `evidence/`: ảnh PNG bạn chụp. Trình duyệt: Playwright MCP, đổi khung bằng `browser_resize`.

## 2. Thứ tự bắt buộc
1. **Tái hiện.** Chạy dự án từ `repo/` khi chưa sửa gì, làm lại các bước của QA và chụp `evidence/before.png`. Với việc bổ sung, ảnh này là hiện trạng. Nếu không thấy lỗi, dừng và báo `blocked`. Không sửa lỗi chưa nhìn thấy.
2. **Sửa.** Tìm nguyên nhân gốc, sửa ít nhất có thể, theo cách viết của mã xung quanh. Nếu phù hợp, thêm một tệp kiểm thử mới ở nơi dự án cho phép, không đạt trước khi sửa và đạt sau khi sửa.
3. **Chứng minh.** Làm lại đúng các bước, cùng trang, cùng kích thước khung, chụp `evidence/after.png`.
4. **Kiểm tra.** Chạy các lệnh kiểm tra của dự án. Hệ thống sẽ chạy lại các lệnh này.
5. Tắt máy chủ đã mở. Xóa ảnh và tệp tạm.

## 3. Giới hạn
- Chỉ sửa tệp trong `scope`. Ngoài ra chỉ được thêm kiểm thử mới ở nơi dự án cho phép.
- Không xóa, đổi tên tệp. Không thêm thư viện. Kiểm thử và bước kiểm có sẵn chỉ được sửa khi nằm trong `scope` và vì hành vi đã duyệt thay đổi. Không bỏ hay nới lỏng để cho qua.
- Không đụng phần triển khai, mật khẩu hay dữ liệu. Không gửi gì ra ngoài. Hệ thống tự mở PR và trả lời người gửi.

## 4. Dừng lại và báo khi
- Không tái hiện được, hoặc cần một quyết định về nội dung hay kinh doanh: `blocked`.
- Cần sửa thêm tệp ngoài `scope`: `needs_scope`, liệt kê tệp trong `paths`.

## 5. Ghi `RESULT.json`

```json
{
  "status": "fixed",
  "reason": "",
  "paths": [],
  "cause": "Chiều cao ảnh bị cố định",
  "change": "Giữ chiều cao theo tỷ lệ ảnh gốc",
  "page": "/san-pham",
  "steps": ["Mở ảnh đầu ở khung rộng 390 px"],
  "checks": ["TC-1: Ảnh hiển thị 360 × 240 px, đúng tỷ lệ 3:2 của ảnh gốc"],
  "luu_y": ["Theo dõi ảnh cũ trong bộ nhớ đệm."]
}
```

- `status`: `fixed`, `blocked` hoặc `needs_scope`. Hai trạng thái sau cần `reason` là một câu cho Owner đọc.
- Với `fixed`, kể cả khi sửa lại, ghi thay đổi thực tế trong `change` và ít nhất một bước kiểm trong danh sách `steps`. Ghi kết quả thực tế cho mọi mã trong `checks`. Mỗi dòng bắt đầu bằng một mã và dấu hai chấm. Không chép lại kế hoạch kiểm hoặc nhật ký vào kết quả.
- `page` bắt đầu bằng `/`. Hệ thống dùng `page` và `steps` để kiểm lại website thật sau khi triển khai.

## 6. Khi việc là sửa lại
Nếu có `context/CI.json`, bản sửa trước đã nằm sẵn trong `repo/` nhưng chưa đạt nghiệm thu hoặc CI. Đọc lý do và làm lại các bước QA đã thử nếu có. Chỉ sửa đúng điều đó, giữ phạm vi đã duyệt. Chỉ cần chụp lại `evidence/after.png` nếu giao diện đổi. Lỗi do hạ tầng hoặc mạng thì báo `blocked`.
