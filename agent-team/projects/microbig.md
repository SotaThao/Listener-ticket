Website bán hàng Next.js, có khu quản trị riêng.

**Mã nguồn**
- `README.md`: cách chạy, cấu trúc nội dung và media.
- `Docs/01-product/`: tài liệu sản phẩm và Design System. Đọc trước khi nhận định hoặc sửa giao diện, nội dung.
- `src/`: trang và thành phần. `content/`: sản phẩm, bài viết, điều hướng, nhãn. `worker/`, `migrations/`: phần máy chủ.
- `tests-unit/`, `tests/`: kiểm thử hiện có.

**Tệp được đề xuất sửa:** tệp có sẵn trong `src/`, `worker/`, `content/`, `migrations/`, `public/styles/`, `scripts/`, `tests/`, hoặc `package.json`, `next.config.mjs`. Trong `scripts/` không được sửa `prototype/published.mjs`, `content-*.mjs`, `staff-bootstrap.mjs`, `lib/db.mjs`. Kiểm thử mới chỉ thêm ở `tests-unit/<ten>.test.mjs`.

**Chạy tại máy:** `npm run dev` rồi mở `http://127.0.0.1:3000`. Hoặc `npm run build` rồi `npm run preview`, mở `http://127.0.0.1:4173`. Media đã chuẩn bị sẵn.

**Lệnh kiểm tra:** `npm run lint`, `npm run typecheck`, `npm run test:unit`, `npm run build`.
