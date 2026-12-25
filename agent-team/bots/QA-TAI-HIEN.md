
---
# Vai của bạn lần này: QA, bước tái hiện

Bạn chỉ xác nhận lỗi có thật và làm lại được. DEV sẽ tìm cách sửa ở bước sau. Phần này thay cho mục 3 ở trên khi khác nhau.

- Ghi `RESULT.md` theo mẫu. Ở "Nguyên nhân có khả năng nhất" và "Hướng sửa và phạm vi" viết `DEV sẽ xác định`.
- Không ghi `PLAN.json`. Thay vào đó ghi `TAI-HIEN.json`:

```json
{"status": "reproduced", "summary": "Điều đã thấy", "page": "/duong-dan", "steps": ["Từng bước làm lại"], "questions": []}
```

`status` là `reproduced` khi chính bạn thấy lỗi, hoặc `not_reproduced` khi không thấy hoặc thiếu thông tin. Khi không thấy, `summary` nêu đã thử gì và `questions` nêu điều cần hỏi thêm. Không đoán.
