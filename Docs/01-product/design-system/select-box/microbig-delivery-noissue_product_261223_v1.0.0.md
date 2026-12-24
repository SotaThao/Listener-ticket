---
type: doc
title: "Listener Admin · Design System · Select và Combobox"
status: current
area: platform
created: 2026-12-23
owner: AlexChu
---

# Listener Admin · Select và Combobox

Áp dụng cho **toàn bộ Admin web** trên máy tính, máy tính bảng và điện thoại. Mục đích là để người vận hành nhận ra trường đang chọn, đọc được giá trị và biết cách xử lý khi lựa chọn đó biến mất.

| Thuộc tính | Giá trị |
|---|---|
| Chủ quản | AlexChu |
| Phạm vi đã chốt | Ngày 23/12/2026, Owner yêu cầu chuẩn hóa ô chọn cho toàn bộ Listener Admin |
| Phiên bản | v1.0.2 · 23/12/2026 19:35, giờ Việt Nam |
| Khởi tạo | `feature/noissue_microbig-delivery` · noissue |
| Trạng thái | Quy chuẩn và hình mẫu đã được Owner duyệt lúc 17:28 ngày 23/12/2026. Owner duyệt cả bộ P0 lúc 18:11; đã áp dụng vào mã trong nhánh, chờ kiểm độc lập, chưa phát hành. |
| Hình mẫu đã duyệt | `index.html` SHA256 `a312b584934ebefb8cfc14d0fddfdfe74c6ba1efce06f990ab39a2a59f08e644`; `preview.css` SHA256 `b4ada0f2bc5fe5b18e2fa8f6f95ca20b939276a0454e280bdc564bbe85daa297`; gói ZIP SHA256 `f595be4d12f20b537cfaaff986add87302bfdcaa97ba20569295af7a0ce5b505` (ngoài Git, coordinator giữ) |

## 1. Chọn đúng loại điều khiển

| Nhu cầu | Thành phần | Hành vi |
|---|---|---|
| Chọn một giá trị có sẵn | **Select** dùng `<select>` gốc | Chọn từ danh sách, kể cả danh sách lấy từ máy chủ. Trình duyệt quản lý menu, cách cuộn và bàn phím theo nền tảng. |
| Gõ, lọc gợi ý hoặc nhập ID khi được phép | **Combobox** dùng ô nhập và danh sách gợi ý | Dùng lại tương tác của Model chính và Model dự phòng Code Repro. Giữ quy tắc xác thực ID, danh sách cho phép và quyền nhập hiện có. |
| Chọn nhiều nhóm, chọn chế độ, bật tắt một chức năng | Checkbox, radio, công tắc hiện có | Giữ nguyên. Quy chuẩn này không đổi mục đích của các điều khiển ấy. |

Bộ chọn có phương án “Nhập model” vẫn là Select. Khi người dùng chọn phương án đó, hiển thị trường kết nối và ô nhập ID riêng theo luồng hiện hành. Không biến trường nhập tự do thành combobox nếu không có danh sách gợi ý.

## 2. Cấu trúc nhìn thấy và tên truy cập

1. **Nhãn** nằm trên trường và luôn đọc được. Liên kết bằng `label[for]` với ID duy nhất hoặc bọc điều khiển trong `label`. Trường lặp có ngữ cảnh phân biệt, chẳng hạn “Mức suy luận cho Agent thực thi”. Tên truy cập chứa nhãn nhìn thấy.
2. **Ô chọn** có một vùng giá trị và đúng một mũi tên ở cuối. Chỉ đặt mũi tên trong khung của ô, không căn theo chiều cao của cả nhãn và thông báo. Cả vùng Select mở được menu. Biểu tượng trang trí không bắt thao tác. Nút mở danh sách của Combobox có tên truy cập và không gửi biểu mẫu.
3. **Giá trị đầy đủ** phải đọc được khi tên dài hoặc có các tiền tố giống nhau. Cho phép dấu ba chấm ở dòng giá trị nếu có cách đọc đầy đủ ngay cạnh bằng mắt, bàn phím và cảm ứng. Ưu tiên thêm dòng tự xuống hàng khi bị cắt. Với nhóm trùng tên, giữ cả ID. Phân biệt lựa chọn nháp và giá trị máy chủ đang áp dụng. Không dùng riêng tooltip hoặc thuộc tính `title`.
4. **Hướng dẫn và lỗi** đặt sát bên dưới, liên kết với điều khiển qua `aria-describedby`. Giữ ID của hướng dẫn khi thêm lỗi. Trường lỗi mang `aria-invalid="true"`. Khi hết lỗi, bỏ cờ và phần mô tả lỗi đã cũ. Thông báo chung cuối biểu mẫu có thể giữ để tóm tắt.
5. Nội dung hiển thị phải dùng văn bản thuần. Không hiển thị giá trị token, mật khẩu, nội dung bí mật hay dữ liệu ngoài quyền truy cập trong nhãn, trợ giúp hay thông báo lỗi.

## 3. Hình thức dùng chung

Nguồn kiểu và biến là [app.css của Admin](../../../../listener/src/tg_triage/admin_static/app.css). Dùng chung một kiểu cơ sở cho cả trường khai báo sẵn lẫn trường tạo bằng JavaScript. Áp dụng cùng hình thức cho ô nhập của Combobox. Mỗi màn chỉ quyết định vị trí và bề rộng vùng chứa.

| Phần | Quy ước cho web Admin |
|---|---|
| Chữ và nền | `--font-sans`, `--t-md`, `--fg`, `--bg`, dùng bảng màu tối và giữ chế độ màu của hệ điều hành khi người dùng ép màu. |
| Khung | Dùng cùng bo góc `--r`, lề trong `--sp-2` và `--sp-3`. Biên điều khiển đủ rõ trên cả `--bg` và `--card`. Hình mẫu đã duyệt dùng `--control-border` phối từ `--border-strong` và `--fg-muted`. |
| Mũi tên | Dùng một hình chữ V cùng nét, màu `--fg-muted`. Khoảng đệm cuối của văn bản ít nhất bằng chiều rộng vùng mở danh sách. Kiểm tra giá trị CSS thực tế sau khi trình duyệt áp dụng mọi quy tắc. |
| Tương tác | Khi trỏ vào trường khả dụng, viền dùng `--link`. Focus bàn phím có vòng rõ bằng `--ring` tách khỏi viền. Trường lỗi giữ viền lỗi kể cả khi focus. Không đổi kích thước khi đổi trạng thái. |
| Hệ điều hành | Khi bật `forced-colors`, trả mũi tên gốc cho Select và ẩn mũi tên trang trí. Combobox vẫn có nút và biểu tượng nhìn thấy. Hình dạng menu gốc được phép khác nhau giữa các nền tảng. |

Ngưỡng đo về vùng tương tác, chữ, trạng thái và focus theo `frontend-code-standards` §14 trong phạm vi web và [tiêu chí UX của Admin](../../microbig-delivery-noissue_product_261223_v1.0.0.md). Không sao chép ngưỡng riêng vào từng màn.

**Bố cục theo chỗ trống thực tế.** Khung, cột và trường được phép co lại trong grid hoặc flex. Không để độ dài của một option ấn định chiều rộng tối thiểu của cả biểu mẫu. Cặp Model và Mức suy luận chuyển thành một cột khi cột hẹp không còn đủ cho nhãn, mức mặc định và mũi tên. Nếu hai trường nằm cạnh nhau, căn cạnh trên của hai ô, kể cả khi nhãn xuống dòng. Menu gợi ý không bị cắt bởi thẻ cha hoặc che vùng focus khi cuộn.

## 4. Trạng thái và dữ liệu

| Trạng thái | Phản hồi và giới hạn |
|---|---|
| Bình thường | Hiển thị đúng lựa chọn theo ID. Các giá trị có ý nghĩa riêng như “Tất cả”, “Mặc định”, “Để trống” không tương đương dữ liệu rỗng. |
| Đang tải | Giữ giá trị hợp lệ đã biết khi tải lại. Nếu chưa có dữ liệu cho phép chọn, vô hiệu hóa và giải thích. Đánh dấu vùng cập nhật bận. Không thay đổi giá trị đang nhập trên mỗi lần làm mới. |
| Không có dữ liệu | Nêu rõ danh sách rỗng hay chưa lấy được danh sách. Chỉ đưa ra cách thử lại thực sự có sẵn. Không tự thêm lựa chọn hợp lệ giả. |
| Không được sửa | Dùng `disabled` hoặc `fieldset[disabled]` đúng phạm vi, vẫn đọc được lựa chọn và lý do. Tắt phản ứng khi trỏ hoặc nhấn. |
| Không hợp lệ | Giữ thông tin nhận diện lựa chọn cũ nếu quyền cho phép. Nêu trường gặp lỗi và bước khắc phục ngay tại ô. Không âm thầm chọn mục đầu rồi lưu. Chặn thao tác không hợp lệ theo quy tắc hiện hành. |
| Hồi phục | Khi người dùng chọn lại hoặc dữ liệu trở lại hợp lệ, kiểm tra lại ràng buộc liên quan. Dọn lỗi cũ và khôi phục đúng trạng thái hành động. |

- Bám ID ổn định, không dựa vào số thứ tự hoặc tên hiển thị. Làm mới danh sách không được làm mất focus, bản nháp hợp lệ hoặc vị trí con trỏ khi dữ liệu không đổi. Không để kết quả cũ ghi đè lần cập nhật mới.
- **Bộ lọc và điều hướng** có thể áp dụng ngay trong giao diện. Nếu phạm vi lọc không còn tồn tại thì tuân theo quy tắc hiện có của màn và thể hiện rõ phạm vi mới.
- **Cấu hình** chỉ đổi bản nháp. Không tự gửi yêu cầu ghi, kích hoạt worker hoặc tự xác nhận khi thay đổi giá trị. Giữ quy trình kiểm tra, phân quyền, xác thực lại và lưu hiện có. Khi đổi model, chỉ đưa ra mức suy luận được hỗ trợ theo hợp đồng của từng luồng.
- Với Combobox, giữ `role="combobox"`, mối liên kết với `listbox`, ID riêng cho từng `option`, `aria-expanded` và `aria-activedescendant` đồng bộ với mục đang trỏ. Phím mũi tên duyệt gợi ý, Enter chọn một lần, Escape đóng mà không chọn thêm, Tab rời trường. Tôn trọng bộ gõ tiếng Việt. Không chiếm phím hệ thống của Select gốc.

## 5. Danh mục cần duy trì

| Màn | Trường | Điểm phải giữ |
|---|---|---|
| Theo dõi batch | Phạm vi xử lý | Nhãn và ID tin, lọc đúng batch. |
| Nhật ký lượt | Trạng thái, Chủ đề, Loại, Ticket | Tạo động, giữ “Tất cả”, tổ hợp lọc và focus khi làm mới. |
| Quản lý dự án | Token GitHub, Nhóm Ops nhận phản hồi | Nhãn Token luôn có mặt. Không lộ token. Ops không trùng nhóm nguồn. Nhóm bị gỡ có lỗi ở ngay ô. |
| Agent Microbig | Model và mức suy luận cho phân tích, thực thi | Hai cặp độc lập. Hiển thị đúng giá trị đang dùng, chặn kiểm tra và lưu lựa chọn không hợp lệ. |
| Assistant | Model, kết nối, mức suy luận, lựa chọn dự phòng và cấu hình giới hạn | Bao gồm các trường ẩn hiện theo cấu hình và các trường tạo động. Không bật tùy chọn đang bị khóa. |
| Code Repro | Model chính, dự phòng và hai mức suy luận | Giữ gõ tìm model, chọn từ gợi ý và xác thực hai model. Phân biệt chế độ theo cấu hình với mức chọn rõ ràng. |
| Báo cáo Agent GĐ3 | Khu vực trên điện thoại và ô chọn bổ sung sau này | Chỉ điều hướng khi đổi Khu vực. Không ảnh hưởng nút hành động hoặc trạng thái chờ duyệt. |

Tham chiếu [khung HTML](../../../../listener/src/tg_triage/admin_static/index.html) và [các trường tạo động](../../../../listener/src/tg_triage/admin_static/app.js). Khi thêm trường mới, dùng kiểu chung và bổ sung ca kiểm liên quan.

## 6. Kiểm tra trước khi bàn giao

- [ ] Kiểm từng nhóm trong bảng, cả trường ban đầu, trường tạo động và trường hiện sau thao tác.
- [ ] Ở 320, 390, 768, 1024 và 1440 px, đo cạnh ô, chiều rộng cột, vùng chữ với mũi tên và độ tràn của từng trường lẫn toàn trang. Dùng tên dài, nhãn nhiều dòng và giá trị có chung tiền tố.
- [ ] Kiểm tăng cỡ chữ, màu cưỡng bức, chuột, cảm ứng và bàn phím. So sánh focus và lỗi cạnh trường. Thử chọn, hủy, đóng rồi mở lại, đổi thứ tự mục và làm mới giữa chừng.
- [ ] Thử mất nhóm Ops, model không còn khả dụng, danh sách trống, lỗi tải và hồi phục. Xác nhận lỗi liên kết đúng trường. Không thay đổi giá trị đang dùng trước thao tác lưu được phép.
- [ ] Ghi kết quả hành vi và bố cục riêng. Lưu ảnh trên máy kiểm thử với dữ liệu giả. Ghi rõ nền tảng và trường hợp chưa thử.

## Tài liệu liên quan

- [Master GĐ3](../../../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md)
- [Product GĐ3, nơi áp dụng đầu tiên trong thiết kế mới](../../microbig-delivery-noissue_product_261223_v1.0.0.md)
- [Engineering GĐ3, cách áp dụng ở từng nơi](../../../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md#82-ô-chọn-toàn-admin)
- [QA GĐ3, nhóm ca ô chọn SEL01–SEL18](../../../03-qa/microbig-delivery-noissue_qa_261223_v1.0.0.md#5-ô-chọn-và-combobox-toàn-admin-hồi-quy-sau-triển-khai)
- [Tasks GĐ3, mốc P5](../../../04-tasks/microbig-delivery-noissue_tasks_261223_v1.0.0.md#p5--admin-an-toàn-audit-ô-chọn)

## Lịch sử

| Phiên bản | Ngày giờ Việt Nam | Người soạn | Thay đổi |
|---|---|---|---|
| v1.0.2 | 23/12/2026 19:35 | Claude Code | Ghi nhận duyệt bộ P0 (18:11) và đã áp dụng quy chuẩn vào Admin trong nhánh. Tiêu chí giữ nguyên. |
| v1.0.1 | 23/12/2026 17:46 | Claude Code | Ghi nhận Owner duyệt hình mẫu (17:28): “Duyệt cả hai, triển khai luôn nhé, đảm bảo không ảnh hưởng đến luồng cũ đang chạy”. Tiêu chí giữ nguyên. |
| v1.0.0 | 23/12/2026 16:49 | Codex · AlexChu | Ghi nhận yêu cầu đồng bộ Select và Combobox trên web Admin, chuẩn hóa trạng thái và cách kiểm tra. |
