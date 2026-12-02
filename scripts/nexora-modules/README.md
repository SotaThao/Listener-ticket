# Sinh lại danh mục module Nexora

Các script này sinh lại [danh mục module](../../Docs/02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md) từ ba nhánh gốc. Script chỉ đọc source và không mở file `.env*`.

| Phần | Repo | Nhánh gốc | Nền tảng |
|---|---|---|---|
| BE | `vlink-group/vlink-nexora` | `master` | API |
| FE | `vlink-group/vlink-nexora-fe` | `master` | Webapp (trình duyệt) |
| FE | `vlink-group/vlink-nexora-fe` | `app-master` | App iOS/Android (Capacitor) |

Phần nội dung chính do người viết tay:
- `be/modules.js` cho BE.
- `fe/modules-spec.mjs` cho FE. Spec FE dùng chung cho Webapp và App; trường `platforms` của mỗi module (mặc định `['webapp','app']`) đánh dấu module chỉ có trên một nền tảng.

Các script còn lại làm phần máy làm:
- Mở rộng glob và trích route, endpoint từ code.
- Kiểm mọi đường dẫn có tồn tại trên đúng nhánh. Đường dẫn không tồn tại thì bị bỏ khỏi module kèm cảnh báo, và module không còn đường dẫn nào thì bị loại.
- Ghép BE với hai phía FE qua API.

Chạy với Node 20+ và Python 3. Mỗi `<root>` là bản checkout của đúng nhánh ghi ở bảng trên:

```sh
node be/gen.js <be-master-root> be.json --commit <sha> --branch master
node fe/extract-api.mjs <fe-master-root> api-web.json
node fe/build.mjs <fe-master-root> api-web.json fe-webapp.json --branch master --commit <sha> --platform webapp
node fe/extract-api.mjs <fe-app-master-root> api-app.json
node fe/build.mjs <fe-app-master-root> api-app.json fe-app.json --branch app-master --commit <sha> --platform app
python merge_modules.py be.json fe-webapp.json fe-app.json code-repro-noissue_module-catalog_<yymmdd>_v1.0.0.json
python render_catalog_md.py code-repro-noissue_module-catalog_<yymmdd>_v1.0.0.json code-repro-noissue_module-catalog_<yymmdd>_v1.0.0.md
```

Sau khi chạy:
- `gen.js` và `build.mjs` phải không in cảnh báo đường dẫn nào.
- Phải xem `unassigned` / `shared_paths` (file chưa thuộc module nào) và `unmatched_endpoints` (endpoint FE không khớp route BE).
- Phải review diff trước khi thay file trong `Docs/02-engineering/`.

Khi Nexora thêm tính năng: sửa `modules.js` hoặc `modules-spec.mjs` để thêm module hay đường dẫn, rồi chạy lại các lệnh trên. Khi App đồng bộ một tính năng từ Webapp, đổi `platforms` của module đó về `['webapp','app']`.
