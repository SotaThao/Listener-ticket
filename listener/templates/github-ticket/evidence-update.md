{{#block body}}
## 🔎 Evidence cập nhật (bot)

**Kết luận:** {{conclusion}} · **Độ tin cậy:** {{confidence}}
**Nền tảng:** {{platform}}
**Phạm vi đã tìm:** {{scope}}
{{#if commits}}

**Commit đã pin:**
- {{@commits}}
{{/if}}

### Điểm mới so với lần trước
- {{@delta}}
{{#if excerpts}}

### Trích dẫn mới
{{excerpts}}
{{/if}}
{{#if promoted}}

Đã chuyển sang Todo.
{{/if}}

> Kết luận dựa trên đọc code, chưa chạy app.{{metrics}}
{{/block}}
