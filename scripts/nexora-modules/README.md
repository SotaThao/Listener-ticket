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

## Đối chiếu Webapp ngày 14/12/2026 trên gw-01

Chế độ `--review-webapp` sinh bản đề xuất riêng cho Webapp tại ba SHA của đợt rà T3.M1. Đặt kết quả trong thư mục trống của lượt thử. Giữ nguyên tệp đóng gói của Listener. Dùng ba cây Git chỉ đọc được kiểm với kết quả đồng bộ. Bộ sinh đọc tham số commit do người gọi cấp nên phải kiểm SHA và nội dung blob trước khi chạy. Không chạy mã bên trong repo được khảo sát.

| Cây nguồn | Nhánh | SHA |
|---|---|---|
| Webapp | master | `00496d2b36d362b6129697ec5411871a7d2db070` |
| BE | master | `d2f4102d72ef3e0ad88172ef20f4407fd78cf57a` |
| App | app-master | `0c9581ad5a0dd943680f3bc99e61d6c3d5d7af44` |

Từ thư mục script, dùng kết quả sinh thường của ba cây cùng SHA với các tên dưới đây. Giữ hai tệp `fe_webapp.json` và `fe_app.json` tách biệt. Trỏ `PYTHONPATH` đến `listener/src` và sử dụng môi trường Python đã cài của Listener. Biến `OUT` trỏ tới thư mục QA riêng. Biến `BE_ROOT` và `FE_ROOT` trỏ tới cây BE và Webapp đã ghim. Dùng cùng phiên bản Node, bộ lọc và locale với lượt dựng gốc vì chương trình kiểm cả SHA-256 của đầu ra App.

```sh
python merge_modules.py "$OUT/be.json" "$OUT/fe_webapp.json" "$OUT/fe_app.json" "$OUT/review-only.json"
node be/gen.js "$BE_ROOT" "$OUT/be-review.json" --branch master --commit d2f4102d72ef3e0ad88172ef20f4407fd78cf57a --review-webapp
node fe/build.mjs "$FE_ROOT" "$OUT/api-webapp.json" "$OUT/fe-review.json" --branch master --commit 00496d2b36d362b6129697ec5411871a7d2db070 --platform webapp --review-webapp
python merge_modules.py "$OUT/be-review.json" "$OUT/fe-review.json" "$OUT/fe_app.json" "$OUT/draft.json" --review-webapp
node --test review-bindings.test.mjs
python -m unittest discover -s . -p 'test_*.py'
python verify_review.py "$OUT"
```

- Tệp `draft.json` bao ngoài danh mục bằng `kind=nexora-webapp-review/v1`, `approved=false`. Trình nạp thông thường từ chối gói này. Không trích ra để bật dịch vụ.
- Bộ ghép chỉ thêm nhóm BE cho Webapp. Khi hai nhóm có cùng số endpoint, bản đề xuất sắp xếp ổn định theo thứ tự xử lý rồi theo mã với các kết quả hòa trên cùng endpoint. Thử cả hai thứ tự bằng `expand_links`. Đầu ra mặc định vẫn có thể đổi thứ tự các liên kết cùng điểm giữa các tiến trình.
- Vai và tuyến chỉ phục vụ tra cứu. Chưa xét đủ quyền trạm, loại cửa hàng, cờ, liên kết hồ sơ, độ rộng màn hình hay dữ liệu kiểm thử. Affiliate đang ẩn ở Production. Không dùng query phiên, mã khách hay mã bàn thật làm dữ liệu thử. Không tự chuyển ca chưa rõ sang POS.
- `compare_codegraph.py` tính cả `controllers` và `be_paths` khi đối chiếu cạnh BE. Tệp router chung không xác lập sở hữu. Kết quả không chứng minh đường gọi HTTP, tính đúng của nghiệp vụ, quyền truy cập hay đủ điều kiện phát hành.
- Khi một SHA thay đổi, rà lại nguồn, ký hiệu và tập mã, tạo biên bản rồi mới xem xét thay bản đã duyệt. Không bỏ kiểm SHA hoặc tự hạ số module cần nghiệm thu.

### Lượt đồng bộ 16:01 ngày 14/12

Bản đề xuất bổ sung 9 tab tại quầy nhân viên và 2 dạng đường dẫn ưu đãi công khai. Giữ liên kết cũ để đối chiếu trường hợp chuyển hướng. Chỉ cộng điểm cho tab nhân viên khi đường dẫn có đúng một tham số `tab` khớp. Tên và từ khóa vẫn được xét độc lập. Quyền thao tác tại cửa hàng và quyền xem báo cáo cần kiểm riêng. Cả danh mục nháp lẫn kết quả gợi ý không cấp quyền chạy.

Bộ sinh bản nháp ghi nhận trình chỉnh sửa Story và nguồn Reel trong bảng tin, cùng hook hiển thị trong phòng Live. Trạng thái màn hình phát trực tiếp được cả Live và trợ lý AI sử dụng. Các liên kết này chỉ mô tả mã nguồn. Bộ kiểm so khớp từng đường dẫn với tập module đã xác định và kiểm riêng các liên kết API.

Chạy `verify_review.py` trên đầu ra vừa tạo. Kết quả bao gồm kiểm vai, tab không hợp lệ và từ chối các đầu vào ghép sai. Dùng `audit_webapp.py` để so với ma trận độc lập và bản đối chiếu trước. Mã thoát 1 yêu cầu rà soát phát hiện. Mã 2 cho biết không thể xác minh đầy đủ. Không suy ra quyết định go-live từ mã thoát 0.

### Phần chức năng trong màn khác

Trong bản nháp Webapp, trường `embedded` gắn một chức năng với vai, mã màn chứa, mẫu đường dẫn cụ thể và tệp thành phần. Các liên kết được rà gồm đánh giá tại OneQR, danh sách dịch vụ trong báo giá của nhân viên và nút trợ lý trên trang tổng quan của chủ tiệm. Đường dẫn màn chứa giữ nguyên điểm gợi ý GĐ1. Các liên kết ban đầu chỉ nhận một cấp, mỗi tổ hợp vai và màn tại một đường dẫn chỉ có một phần nhúng. Không dùng lại tệp làm chứng cứ cho hai phần nhúng khác nhau.

Ở bước phân tích QA, nếu thiếu thao tác độc lập thì yêu cầu làm rõ. Khi xác định phần nhúng, cần có mã ứng viên, vai, thao tác, mẫu đường dẫn và trích dẫn đúng tệp từ Webapp ở cùng phiên bản nguồn. Tệp chỉ xuất hiện trong mô tả luồng hoặc thuộc backend chưa đủ căn cứ. Kết quả không xác nhận trạng thái đăng nhập, quyền, điều kiện hiển thị hoặc an toàn khi mở màn.

`verify_review.py` kiểm ba liên kết và các trường hợp bị giữ. `audit_webapp.py` ghi nhận khi thay liên kết hoặc thiếu tệp. Danh mục đang phục vụ và quyền chạy giữ nguyên cho đến khi rà xong các mã và nghiệm thu.

### Vòng quay Cộng đồng trong danh mục nháp

Người phụ trách chọn tách `community-spin` thành mã Webapp thứ 95. Phân biệt với `pos-spin-wheel` tại quầy. Khi chỉ có “vòng quay” hoặc “spin”, hai nguồn có thể bằng điểm. Cần đối chiếu ngữ cảnh, màn hình và vai trước khi kết luận. Thứ tự gợi ý không cấp quyền tự điều hướng.

| Vai | Tuyến có thẻ rõ ràng | Sau khi kiểm mã nguồn |
|---|---|---|
| Chủ cửa hàng | `/dashboard/community?tab=spin` | Đối chiếu phiên, trạng thái chương trình và điều kiện hiển thị |
| Nhân viên | `/staff/community?tab=spin` | Kiểm độc lập vai đang hoạt động và điều kiện hiển thị |
| Khách | `/rewards/community?tab=spin` | Giữ `customer_link_review` vì màn liên kết có thể tự gửi yêu cầu ghi |

Thiếu thẻ ở ba tuyến trên thì cần làm rõ thao tác. Liên kết tới giải thưởng có thêm tham số chưa thuộc mẫu. Danh mục dùng ba ví dụ GET cho trạng thái, lịch sử và danh sách quà. Controller còn xử lý thao tác ghi. Không dùng các liên kết mã nguồn làm chính sách truy cập.

Khi sinh bằng `--review-webapp`, bộ ghép đánh dấu các backend riêng của Webapp bằng `webapp_search_only`. Listener loại chúng khỏi gợi ý tìm kiếm khi chỉ tra App. Cờ này ở nội bộ, không thay đổi dữ liệu gửi cho mô hình. Chạy `verify_review.py` để đối chiếu ba vai, các ví dụ API và phạm vi App với đầu ra thường. Giữ nguyên gói 76 mã, chưa bật bản nháp.

### Kiểm tệp còn lại và phần nhúng trong đơn hàng

Trong bản nháp 09, giới hạn một phần nhúng ở trên vẫn áp dụng cho mẫu chỉ có `source`. Mẫu có `host_source` cho phép nhiều phần trên cùng một màn. Mỗi liên kết cần trích dẫn Webapp đúng phiên bản cho cả tệp con và tệp gọi, hai mã ứng viên, vai, thẻ và một thao tác phân biệt. Thiếu căn cứ thì giữ lại để làm rõ. Mẫu này chỉ dùng ở cửa vào của nhân viên cho trạng thái thẻ ở đơn hoàn tất, điểm và máy thanh toán trong đơn hàng. Không suy ra quyền quản lý, xem báo cáo hoặc hoàn tiền. Khi chọn đơn, URL có thể đổi và cần kiểm riêng.

`webapp-inventory.json` phân loại 88 tệp tại bản nguồn đã ghim. Bộ sinh nháp kiểm mã Git của từng tệp. Chỉ 37 tệp gắn trực tiếp với một module. Chạy `audit_webapp.py` với `--review-inventory` để kiểm thêm dấu vân tay của bảng phân loại, danh mục và tệp rồi tách các trường hợp đã phân loại. Giữ kết quả không dùng cờ này và so với danh mục cũ qua `--baseline-catalog` để kiểm biến động. Tệp mới, tệp đổi và đường dẫn dùng chung cần rà lại khi cập nhật nguồn. Không suy ra quyền chạy, độ an toàn của thao tác hoặc việc duyệt ma trận từ kết quả đối chiếu.
