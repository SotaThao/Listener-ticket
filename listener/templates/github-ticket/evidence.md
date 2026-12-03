{{#block body}}
## 🔎 Evidence từ source code (bot)

**Kết luận:** {{conclusion}} · **Độ tin cậy:** {{confidence}}
**Nền tảng:** {{platform}}
{{#if platform_reason}}
{{platform_reason}}
{{/if}}
**Phạm vi đã tìm:** {{scope}}
{{#if commits}}

**Commit đã pin:**
- {{@commits}}
{{/if}}
{{#if modules}}

**Module:**
- {{@modules}}
{{/if}}
{{#if flow}}

### Luồng liên quan
{{@index}}. {{@flow}}
{{/if}}
{{#if cause}}

### Nguyên nhân khả dĩ
{{cause}}
{{/if}}
{{#if change_points}}

### Vùng code cần sửa
- {{@change_points}}
{{/if}}
{{#if impact}}

### Ảnh hưởng
{{impact}}
{{/if}}
{{#if excerpts}}

### Trích dẫn
{{excerpts}}
{{/if}}
{{#if questions runtime}}

### Còn thiếu / cần kiểm
- {{@questions}}
{{#if runtime}}
{{runtime}}
{{/if}}
{{/if}}

> Kết luận dựa trên đọc code, chưa chạy app.{{metrics}}
{{/block}}

{{#block technical_failure}}
## 🔎 Evidence từ source code (bot)

Chưa tái hiện được trên code
{{/block}}
