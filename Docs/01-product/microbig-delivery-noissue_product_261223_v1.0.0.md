---
type: doc
title: "Product GĐ3 Microbig · Bố cục Admin cho duyệt bản vá, PR, triển khai và phản hồi"
status: current
area: platform
created: 2026-12-23
owner: AlexChu
---

# Product GĐ3 Microbig · Bố cục Admin cho duyệt bản vá, PR, triển khai và phản hồi

## Metadata

- **Feature ID**: noissue
- **Branch Name**: `feature/noissue_microbig-delivery`
- **File Naming Convention**: `microbig-delivery-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-23 15:45
- **Last Updated**: 2026-12-27 07:09 (giờ Việt Nam)
- **Current Version**: v1.0.16
- **Author**: Claude Code (executor, harness AlexChu)
- **Status**: Đã duyệt. Owner AlexChu duyệt bộ P0, TG-35, khung câu và mặc định giữ đối soát lúc 18:11 ngày 23/12/2026 (giờ Việt Nam); mã đã viết trong nhánh, chưa phát hành, GĐ3 chưa bật
- **Approved By**: @AlexChu (2026-12-23 16:36) cho wireframe Stage 1, Q1–Q6 và bấm cả hàng; (17:28) cho giao diện màu Stage 2 và hình mẫu ô chọn toàn Admin

> Đã duyệt: bố cục và cách thao tác trên wireframe Stage 1, Q1–Q6, bấm cả hàng, giao diện màu Stage 2 và hình mẫu ô chọn (mục 12, 14). Đây là phê duyệt giao diện, không phải nghiệm thu sản phẩm hay cho bật GĐ3. Phạm vi và quy tắc vận hành đã chốt ở [Master Doc GĐ3](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md); tài liệu này không đổi các quyết định đó.

## 1. Người dùng

| Người dùng | Bối cảnh | Cần thấy ngay |
|---|---|---|
| **Owner** (người vận hành, người dùng chính của Admin) | Xử lý xen kẽ công việc khác, có lúc trên điện thoại. Mỗi lần vào chỉ có vài phút. | Việc nào đang chờ mình, vì sao một việc bị chặn, bước tiếp theo là gì |
| **Người phản ánh** trong nhóm nguồn | Không dùng Admin | Một phản hồi đúng lúc, ngay dưới tin mình đã gửi |
| **Người review mã** | Không dùng Admin, làm trên GitHub | PR gọn, không lộ nội dung riêng tư |

## 2. Tình huống

**Hiện tại.** Owner vào **Báo cáo Agent**, duyệt đề xuất, chờ Agent tạo bản vá ở trạng thái `review-ready`. Luồng trên Admin dừng ở đó. Việc tạo PR, chờ CI, merge, kiểm trang thật và báo lại người phản ánh phải theo dõi ở nơi khác, bằng tay.

**Mong muốn.** Cùng một màn **Báo cáo Agent**, Owner thấy mỗi ticket đang ở bước nào trong 7 bước, bằng chứng đã có và còn thiếu, rồi làm đúng một việc kế tiếp. Ticket chưa đủ điều kiện nêu rõ lý do và không có nút để đi vòng.

**Tác động nếu làm sai.** Báo "đã xong" khi website chưa đổi, merge một phiên bản khác bản đã xem, hoặc gửi hai lần vào nhóm. Ba lỗi này ảnh hưởng trực tiếp tới người ngoài và khó thu hồi, nên bố cục ưu tiên bằng chứng và điều kiện chặn hơn tốc độ bấm.

## 3. Đánh giá hiện trạng

Đọc từ `index.html`, `app.js`, `app.css` trong [`admin_static`](../../listener/src/tg_triage/admin_static/) tại mã nền của Master. Không kiểm dịch vụ đang chạy.

**Đang có và giữ lại**

- Bốn chế độ xem ở đầu trang; **Báo cáo Agent** là một trong số đó.
- Màn hai cột: danh sách bên trái, chi tiết bên phải. Điện thoại (≤767px) hiển thị một trong hai, có nút "Danh sách ticket" để quay lại.
- Dải bước GĐ1, GĐ2, Agent trong chi tiết báo cáo.
- Xem bản vá `review-ready`, **Tải bản vá**, mở ticket GitHub.
- Trong thẻ đầu trang, trả lời GĐ2, duyệt, từ chối hoặc phân tích lại bằng phiên đăng nhập. Chặn nhấn đúp, báo rõ khi hết phiên, sai CSRF, máy chủ bận và “Chưa rõ kết quả”.
- Tự làm mới mỗi 15 giây khi trang đang mở; có trạng thái đang tải, chưa có ticket, chưa bật, lỗi tải.

**Khoảng trống**

| Vấn đề | Nguyên nhân | Hệ quả với Owner |
|---|---|---|
| Không theo dõi được sau `review-ready` | Chưa có khu PR, triển khai, phản hồi | Phải tự ghép trạng thái từ GitHub, website, Telegram |
| Khó phân biệt "job xanh" với "đã lên trang thật" | Chưa có nơi trình bày từng bằng chứng | Dễ báo xong quá sớm |
| Một nút duyệt chưa đủ cho hai lần duyệt khác nhau | Chỉ có duyệt đề xuất | Dễ hiểu nhầm đã duyệt cả bản vá |
| Chưa có công tắc và dừng chung | Chính sách GĐ3 chưa tồn tại | Không chặn nhanh được khi có sự cố |
| Danh sách chưa tách việc cần làm | Sắp theo báo cáo, không theo người cần hành động | Phải mở từng ticket để biết |

## 4. Phạm vi Product

**Trong phạm vi**: 5 khu vực trong Báo cáo Agent, giữ nguyên luồng Agent hiện có, trạng thái ticket và thao tác theo trạng thái, hộp xác nhận, trạng thái dữ liệu và quyền, bố cục desktop, tablet, điện thoại, giao diện màu Stage 2 (bản dựng tương tác ngoài Git, không phải mã sản phẩm), và từ 16:47 ngày 23/12/2026 là quy chuẩn ô chọn, combobox cho toàn Admin theo [Design System](design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md).

**Ngoài phạm vi**: đổi ba chế độ xem còn lại (trừ kiểu ô chọn và combobox sau khi hình mẫu được duyệt); đổi CSS hay token thật trước khi được duyệt; API, mô hình dữ liệu, quyền GitHub (thuộc Engineering Doc); câu mẫu phản hồi chính thức (phải ghi vào Business DOCS trước khi bật).

## 5. Giải pháp

### 5.1 Nguyên tắc bố cục

1. **Một ticket, một việc tiếp theo.** Thẻ "Việc tiếp theo" đứng đầu chi tiết, có tối đa một nút chính. Nút phụ đặt cạnh, thao tác ít dùng nằm trong "Thao tác khác".
2. **Chặn thì nói lý do.** Thẻ ghi "Đang bị chặn vì" kèm từng điểm. Thao tác bị cấm về nghiệp vụ (merge PR đang chặn, gửi khi thiếu bằng chứng, gửi lại khi chưa rõ kết quả) **không hiển thị nút**. Thao tác tạm thời không dùng được (GĐ3 tắt, đang dừng, dữ liệu cũ, thiếu quyền) hiển thị nút mờ kèm một dòng giải thích.
3. **Bằng chứng tách khỏi kết luận.** Triển khai hiển thị đủ 5 dòng, mỗi dòng Đạt, Không đạt hoặc Chờ, có ký hiệu và chữ, không dựa vào màu.
4. **Không thêm tầng điều hướng.** 5 khu vực là một hàng tab dưới thanh chế độ hiện có; điện thoại dùng một hộp chọn "Khu vực".
5. **GĐ3 cộng thêm, không khóa luồng cũ.** Duyệt đề xuất, xem và tải bản vá luôn dùng được như hiện nay, dù GĐ3 tắt, đang dừng hay chưa có ticket mới.

### 5.2 Năm khu vực

| Khu vực | Trả lời câu hỏi | Nội dung | Thao tác chính |
|---|---|---|---|
| **Bảng ticket** (trước 25/12/2026 là Tổng quan) | Ai đang giữ từng ticket, việc nào chờ bạn | Sáu cột theo thứ tự **Cần bạn · Đã xác nhận · Đang phân tích và sửa · PR và triển khai · Xong · Đã hủy**. Có cả ticket GĐ3 và báo cáo ngoài GĐ3. Dải **Cần kiểm tra** dẫn tới ticket gặp lỗi | Mở đúng khu và đúng ticket |
| **Xử lý ticket** | Agent định sửa gì, đã sửa gì | **Toàn bộ báo cáo Agent**, gồm ticket GĐ3 và báo cáo ngoài GĐ3: đề xuất, bản vá, nhật ký công cụ | Thao tác sẵn có; duyệt bản vá, yêu cầu làm lại, từ chối (GĐ3) |
| **PR & triển khai** | PR có merge được không, đã lên trang thật chưa | PR, đích `main`, head, điều kiện merge, 5 bằng chứng triển khai | Tạo hoặc liên kết PR, merge, duyệt lại head mới, đọc lại, ghi đối soát |
| **Phản hồi Telegram** | Sẽ trả lời ai, bằng câu nào, đã gửi chưa | Tin gốc, nháp, điều kiện gửi, biên nhận của riêng ticket | Duyệt và gửi, sửa nháp, bỏ qua, đánh dấu đã tự trả lời, đối soát |
| **Cấu hình & lịch sử** | Cái gì đang được tự làm, ai đã làm gì | 4 công tắc (Bật GĐ3, tự merge, tự gửi, cảnh báo Ops), bảng lịch sử | Bật hoặc tắt có xác thực |

PR & triển khai và Phản hồi Telegram **chỉ** có ticket GĐ3. Báo cáo tạo trước khi bật không được nhập vào GĐ3 và không có nút tạo PR hay gửi. Khi xem Microbig hoặc tất cả dự án, thanh trên cùng có nhãn trạng thái GĐ3 và nút **Dừng khẩn cấp**.

**Chọn dự án.** Ô **Dự án** ở ngay trên bảng đồng bộ với thanh bên. **Tất cả** hiển thị chung và ghi tên dự án trên thẻ khi có nhiều nguồn. Chọn riêng một dự án sẽ lọc cả thẻ lẫn số đếm. Mở **Quản lý dự án** để xem hoặc chỉnh cấu hình. Nếu đổi dự án khi đang xem một ticket Microbig, trang trở về bảng của dự án vừa chọn.

Trên trang **Dự án**, mỗi dòng có **Theo dõi**, **Chi tiết** và các giai đoạn của dự án. Bấm **Chi tiết** để xem kho mã, các nhóm Telegram và ID, nhóm Ops, chế độ GĐ1 rồi đến **Chế độ cho ticket mới** và **Cảnh báo Admin** nếu dự án có GĐ3. Bấm số cảnh báo trên dòng để đi thẳng đến phần cảnh báo. Với Microbig, xem chế độ merge, phản hồi và số ticket đang xếp hàng tự làm. Với Nexora, xem cách duyệt từng PR và điều kiện trả lời. Bấm cảnh báo để mở đúng ticket của dự án. Trang báo riêng khi dữ liệu đã cũ hoặc chưa đọc được.

**Ảnh hưởng tới ticket khác.** Bảng đối chiếu các ticket đang mở trong cùng dự án theo kho mã và đường dẫn tệp. Bấm dòng **Trùng tệp** hoặc **Có thể trùng** để tới thẻ liên quan, kể cả trên điện thoại. Chọn **Có ảnh hưởng** để lọc các thẻ này. Đổi dự án sẽ bỏ lọc.

Trên máy tính, mũi tên đi từ ticket nên hoàn tất trước tới ticket có thể cần phân tích lại. Nếu hai ticket ngang nhau, đường nối không có mũi tên. Đưa chuột hoặc chuyển tiêu điểm tới thẻ để thấy rõ đường nối và viền nét đứt quanh thẻ liên quan. Khi thẻ nằm ngoài phần đang xem, ký hiệu như **#92 ↑** cho biết cần cuộn lên trong cột. Nếu có hơn 6 cặp, bảng chỉ vẽ đường nối của thẻ đang xem hoặc đang chọn. Bật **Có ảnh hưởng** để xem tất cả.

Trong **Xử lý ticket**, mỗi cặp cho biết tên tệp, trạng thái, liên kết và nguồn đối chiếu. Dữ liệu mới thay thế dữ liệu ở bước trước. Mỗi cặp dùng mức chắc chắn thấp hơn giữa hai ticket.

| Nguồn | Khi nào dùng |
|---|---|
| **Dự kiến** | Nexora đã xác định vị trí cần sửa ở GĐ1. Thẻ ghi **Có thể trùng**, đường nối nét đứt. |
| **Theo đề xuất** | GĐ2 đã nêu tệp cần sửa. Đường nối nét liền. |
| **Theo bản vá** | Đã có danh sách tệp của bản vá hoặc PR. Đường nối nét liền. |

Ticket mới chưa biết vị trí sửa sẽ ghi **Chưa xác định. Có sau khi GĐ2 phân tích xong.** Nếu vẫn thiếu tên tệp, trang ghi **Chưa đủ dữ liệu**. **Cùng thư mục** chỉ hiện ở chi tiết khi hai ticket sửa các tệp khác nhau.

Ưu tiên hoàn tất ticket đã tới bước PR và triển khai, sau đó là ticket đang sửa, đã duyệt theo thứ tự hàng chờ của Agent, rồi tới ticket chờ duyệt. Nếu ngang nhau, Owner chọn thứ tự. Sau khi gộp ticket đầu tiên, ticket còn lại có thể cần phân tích lại vì tệp đã đổi. Hộp duyệt đề xuất, bản vá hoặc PR cũng nhắc khi trùng tệp, kể cả giữa các thẻ cùng chọn. Nếu mới có kết quả GĐ1, hộp chỉ ghi **Có thể trùng**. Bạn vẫn duyệt như thường.

**Thao tác sẵn có và thao tác GĐ3** phải nhìn ra ngay:

| | Thao tác sẵn có của Agent | Bước GĐ3 |
|---|---|---|
| Gồm | Duyệt và thực thi, Phân tích lại, Từ chối đề xuất; xem và tải bản vá | Duyệt bản vá, PR, merge, đối soát, phản hồi |
| Cách xác nhận | Duyệt, từ chối hoặc hủy qua một hộp xác nhận. Trả lời GĐ2 và phân tích lại gửi thẳng | Xác nhận đúng thao tác, ticket và đích trong một hộp |
| Vị trí | Thẻ quyết định cạnh nội dung, chung dải 7 bước | Cùng thẻ và dải bước ở mọi khu vực |
| Khi GĐ3 tắt hoặc dừng | Vẫn dùng được | Chỉ xem, đọc lại và đối soát |

### 5.3 GĐ3 tắt, đang dừng, chưa có ticket

| Tình huống | Vào đâu | Thấy gì | Ghi GĐ3 |
|---|---|---|---|
| Chưa bật (mặc định khi cài) | Thẳng **Xử lý ticket** | Báo cáo Agent hiện có, nhãn "GĐ3: đang tắt", lối vào cấu hình. Khu khác nêu GĐ3 đang tắt | Không |
| Tắt sau khi đã bật | Giữ khu đang xem | Ticket GĐ3 và lịch sử còn nguyên, chỉ xem | Không; chỉ đối soát yêu cầu đã rời máy |
| Đang dừng khẩn cấp | Giữ khu đang xem | Như trên, có dải "Đã dừng khẩn cấp" | Không; chỉ đối soát |
| Đã bật, chưa có ticket mới | Giữ khu đang xem | Xử lý ticket vẫn liệt kê báo cáo cũ; khu khác ghi "Chưa có ticket GĐ3 mới" | Chưa có gì để ghi |
| Không có báo cáo nào | Xử lý ticket | "Chưa có báo cáo Agent nào" | Không |

Điều kiện khóa được kiểm khi vẽ nút, khi mở hộp và lại một lần lúc xác nhận. Nếu GĐ3 bị tắt từ phiên khác trong lúc hộp đang mở, hệ thống từ chối, không ghi gì. Máy chủ phải tự kiểm; giao diện không phải cổng duy nhất.

### 5.4 Trạng thái ticket và thao tác

Bảy bước: GĐ1 → GĐ2 → Đề xuất → Bản vá → PR & CI → Triển khai → Phản hồi.

| Trạng thái hiển thị | Nút chính | Nút phụ và khác | Ghi chú |
|---|---|---|---|
| Chờ duyệt đề xuất | Duyệt và thực thi | Phân tích lại, Từ chối | **Lần cho phép duy nhất** của luồng chính (mục 5.8) |
| GĐ2 cần thêm thông tin | (không có) | Mở ticket GitHub | Nêu câu GĐ2 cần hỏi. Có thông tin mới thì GĐ2 chạy lại |
| Agent đã dừng, Đề xuất đã cũ | Phân tích lại (trong báo cáo) | Dừng ticket này | Nằm ở nhóm **Cần bạn làm**, nêu lý do Agent dừng |
| Agent đang kiểm website thật | (không có) | Sửa nháp; Duyệt và gửi, Bỏ qua | Sau triển khai. Hết lỗi thì tự trả lời |
| Website thật chưa hết lỗi | Sửa nháp | Duyệt và gửi, Bỏ qua | Nêu điều Agent thấy. Không tự gửi |
| Agent đang sửa lỗi CI | (không có) | Đọc lại PR; Dừng ticket này | Nêu lượt n/2. Owner chưa cần làm gì |
| Chờ duyệt bản vá | Duyệt bản vá | Yêu cầu làm lại, Từ chối | Chỉ khi ticket không có lần cho phép, hoặc bước tự động đã dừng (nêu lý do) |
| Chưa có PR | Tạo PR | Liên kết PR có sẵn | Đích bắt buộc `main` |
| Chờ merge thủ công | Merge vào main | Mở PR trên GitHub; Dừng ticket này | Merge trên GitHub cũng được kiểm lại |
| Xếp hàng tự merge | (không có) | Dừng ticket này | Yêu cầu chưa rời máy, thu hồi được |
| Đã gọi merge, chưa có biên nhận | Đọc lại bằng chứng | Ghi đối soát | Đã rời máy; không gọi lại |
| Phê duyệt đã hủy | Duyệt lại head mới | Yêu cầu làm lại | Nêu head cũ và head mới |
| PR bị chặn | Đọc lại PR | Yêu cầu làm lại; Dừng ticket này | Không có nút merge |
| Chưa xác minh triển khai | Đọc lại bằng chứng | Ghi đối soát | Đối soát **không** chuyển thành đã triển khai |
| Cảnh báo chưa thấy run (quá 5 phút) | Đọc lại bằng chứng | Ghi đối soát | Vẫn kiểm mỗi 60 giây |
| Cảnh báo chạy quá lâu (quá 35 phút) | Đọc lại bằng chứng | Dừng ticket này | Owner chọn chờ hay dừng |
| Chờ đủ nội dung | (không có) | Dừng ticket này | Nêu PR còn thiếu |
| Chờ duyệt phản hồi | Duyệt và gửi | Sửa nháp, Bỏ qua; Đã tự trả lời, Dừng ticket này | Một phản hồi vào tin gốc |
| Xếp hàng tự gửi | (không có) | Sửa nháp, Dừng ticket này | Sửa ở bước này thì chuyển về duyệt tay |
| Giữ: chưa xác minh tin gốc | Kiểm tra lại tin gốc | Đã tự trả lời, Bỏ qua | Không có nút gửi |
| Gửi chưa rõ kết quả | Đối soát | (không có) | Không có nút gửi lại |
| Đã gửi phản hồi | (không có) | (không có) | Hiện biên nhận |
| Đang chờ hệ thống | (không có) | (không có) | Sau khi ghi nhận yêu cầu, chờ biên nhận |
| Đang dừng (theo ticket) | Tiếp tục ticket | (không có) | Kiểm lại phiên bản trước khi làm tiếp |
| Báo cáo ngoài GĐ3, chờ kiểm tra | (không có) | Tải bản vá, Mở ticket GitHub | Khả năng sẵn có |
| Đã xác nhận | Xếp thứ tự chờ sửa mã | Hủy ticket | Khi Agent bắt đầu, thẻ tự sang **Đang phân tích và sửa** |
| Đang hủy | (không có) | (không có) | Đã yêu cầu dừng. Hệ thống chờ GitHub xác nhận đóng issue |
| Đã hủy | (không có) | (không có) | Giữ tin nhắn GĐ1 và lịch sử. Không có Hoàn tác hay Tiếp tục |

Khi việc kế tiếp thuộc khu khác, thẻ chỉ có một nút **Mở khu …** để tránh duyệt ở nơi không thấy đủ thông tin.

**Thả vào Đã xác nhận** để duyệt và làm tiếp. Hộp xác nhận ghi rõ bước đang chờ của ticket, từ duyệt đề xuất, duyệt bản vá, tạo PR, duyệt lại thay đổi của PR đến merge hoặc duyệt gửi phản hồi. Sau khi xác nhận, thẻ về đúng trạng thái hệ thống ghi nhận. Chỉ đề xuất đã duyệt đang chờ GĐ3 sửa mã mới xếp ở đây. Nếu không cần duyệt, cột này không nhận thẻ. **Đang phân tích và sửa** nhận bước phân tích lại, trả lời GĐ2 hoặc yêu cầu làm lại. **PR và triển khai** và **Xong** giữ các bước tương ứng trên từng thẻ.

**Hủy ticket** áp dụng cả khi Agent chờ, đang chạy, tạm dừng hay gặp lỗi. Thả vào **Đã hủy** hoặc chọn lệnh trong **⋯** đều mở cùng hộp xác nhận. Hộp cho biết issue trên GitHub sẽ đóng, tin nhắn GĐ1 và lịch sử vẫn còn, PR đang mở vẫn mở và không được Agent merge. Dùng phiên đăng nhập hiện tại. **Quay lại** hay Esc trả thẻ về chỗ cũ. **Từ chối đề xuất** chỉ kết thúc lượt và giữ issue mở.

Hủy được ưu tiên trước mọi quyết định đang chờ dù báo cáo vừa đổi. Nếu chưa xác nhận thu hồi quyền GĐ3, trang báo chưa hủy được. Khi đã nhận yêu cầu, thẻ ở cột **Đã hủy** mang nhãn **Đang hủy**. Hệ thống kiểm tra đúng issue và thử lại ở lượt sau nếu GitHub gặp lỗi. Chỉ khi xác nhận issue đã đóng mới đổi nhãn thành **Đã hủy**. Tin nhắn mới hoặc kết quả Agent đến muộn không làm ticket chạy lại.

Khóa hủy và ghi lý do ngay trên thẻ khi đang tạo PR, đang merge, đang chờ gửi phản hồi hoặc chưa rõ kết quả các bước này. Cũng khóa khi đã merge dù chỉ một PR hoặc ticket đã kết thúc.

### 5.5 Đối soát lần gửi

Owner chọn **Đã thấy phản hồi** hoặc **Không thấy**. Đã thấy: ghi mã tin làm biên nhận, kết thúc. Không thấy: ticket chuyển sang giữ, chỉ còn **Đã tự trả lời** hoặc **Bỏ qua**. Riêng việc "không thấy" chưa đủ để gửi lại (Q2, đã duyệt).

### 5.6 Công tắc và ủy quyền đang chờ (Q1, đã duyệt)

- Tắt **tự merge** hoặc **tự gửi**: thu hồi ngay ủy quyền tương ứng còn đang chờ, ticket chuyển về thủ công, ghi vào lịch sử.
- Tắt **GĐ3**: tắt luôn tự merge, tự gửi, cảnh báo Ops và thu hồi mọi ủy quyền đang chờ.
- Khi GĐ3 đang tắt, không bật được ba công tắc con. Bật lại GĐ3 thì ba mục vẫn tắt, không thừa hưởng quyền cũ.
- Bật lại **không chạy bù** cho ticket đã bị thu hồi.
- **Dừng khẩn cấp** cũng thu hồi ủy quyền đang xếp hàng, để khi tiếp tục không có việc cũ tự chạy. Công tắc giữ nguyên cho ticket nhận sau đó.
- Yêu cầu đã rời máy không thu hồi được: chỉ đọc kết quả và đối soát.
- Hộp xác nhận tắt nêu số ủy quyền sẽ bị thu hồi. Hủy hộp thì không đổi cài đặt nào.

### 5.7 Tin gốc và nháp theo từng ticket

- Mỗi ticket giữ tin gốc, nháp, phiên bản nháp và lịch sử riêng. Sửa nháp ticket này không đổi ticket khác.
- Hộp **Duyệt và gửi** nêu số ticket, nhóm, topic (hoặc ghi rõ không dùng topic), mã và nội dung tin gốc, nội dung được duyệt kèm phiên bản nháp.
- Duyệt gắn đúng phiên bản nháp đang hiện; nháp đổi thì phải duyệt lại.

### 5.8 Một lần cho phép (Owner duyệt 24/12/2026)

- Khối **Duyệt đề xuất** của ticket GĐ3 nói rõ phạm vi trước khi Owner xác nhận. Agent sửa các tệp đã nêu, commit, tạo PR vào `main`, sửa tiếp khi CI lỗi (tối đa 2 lượt), Owner merge, triển khai xong thì tự trả lời tin gốc. Ticket ngoài GĐ3 giữ câu cũ.
- Trang chưa kịp hiện phạm vi này thì lần bấm chỉ có nghĩa như trước: Agent sửa trên bản sao, ticket đi luồng duyệt từng bước.
- Khu **Phản hồi Telegram** hiện câu Agent soạn ngay khi có PR. Sửa trước khi triển khai xong thì gửi câu đã sửa. Sửa sau đó thì chờ Owner duyệt gửi.
- Bước tự động dừng thì thẻ **Việc tiếp theo** ghi "Bước tự động đã dừng" kèm lý do và mở lại nút của luồng từng bước. Hệ thống không tự thử lại.
- Dừng ticket, dừng khẩn cấp hoặc tắt GĐ3 đều thu hồi lần cho phép. Tiếp tục ticket không khôi phục quyền cũ.
- Công tắc **Tự gửi phản hồi** chỉ dành cho ticket duyệt từng bước và mặc định tắt. Khi đang bật mà tắt đi thì thu hồi mọi phản hồi đang chờ tự gửi, gồm cả ticket đã cho phép.

### 5.9 Tiến trình của Agent (Owner yêu cầu 24/12/2026)

Trang chi tiết dùng một bố cục ở **Xử lý ticket**, **PR & triển khai** và **Phản hồi Telegram**, cho cả Microbig và Nexora. Hàng đầu có nút quay lại, số và tiêu đề ticket, liên kết GitHub ngay sau tên. Bên dưới chỉ có tên dự án. Trạng thái nằm trong thẻ quyết định và được mô tả cho trình đọc màn hình ngay từ tiêu đề.

| Phần | Nội dung |
|---|---|
| Tiến trình | GĐ1 · Tiếp nhận → GĐ2 · Phân tích → Đề xuất → Bản vá → PR và gộp → Triển khai → Phản hồi. Cần bổ sung thông tin vẫn ở GĐ2 |
| Chọn bước | Trỏ chuột hoặc đưa tiêu điểm tới bước có nội dung để xem dữ kiện hiện có về thời gian, người thực hiện và kết quả. Tab và phím mũi tên chuyển bước. Esc đóng ghi chú. Chọn bước để mở nội dung, kể cả phần đang thu gọn. Bước chờ bạn đưa về thẻ quyết định |
| Dấu hiệu | Vạch nối tô đến bước hiện tại. Dấu riêng cho hoàn thành, Agent làm, chờ bạn, chờ hệ thống, lỗi, bỏ qua và chưa tới. Vệt sáng chỉ chạy khi Agent đang làm và dữ liệu còn mới. Chỉ nhấn một lần khi chờ bạn hoặc vừa xong bước. Giảm chuyển động giữ nguyên thông tin |
| Việc tiếp theo | Câu hỏi, gợi ý trả lời, ô nhập, đề xuất cần duyệt hoặc thao tác tương ứng ở ngay trong thẻ, với một nút chính. Khi chờ, nêu ai đang làm gì và việc tiếp theo |
| Nội dung | Yêu cầu gốc và ảnh nếu có, kết luận, đề xuất, ảnh trước và sau, tệp rồi đến lịch sử. Mở để xem đủ phần dài |
| Đã dừng | Lý do bằng lời, không phải mã lỗi |
| Chi tiết kỹ thuật | Đóng mặc định ở cuối. Nhánh, phiên bản, cách merge, model thật của phiên, thời gian, token, chi phí, các vòng và công cụ. Chỉ ghi model dự kiến khi chưa chạy |

- Khi chạy, tự cập nhật mỗi 2 giây. Giữ nguyên câu đang viết, tiêu điểm, phần đang mở, bộ lọc và vị trí cuộn.
- Phiên GĐ2 còn xem lại được sau khi GĐ3 chạy.
- Dịch vụ Agent chết giữa chừng thì hiện **Đã dừng**, không hiện đang chạy mãi. Quá 20 phút không có tin mới thì ghi rõ.
- Ticket có khối này thì ẩn dãy bảy bước ở mục 5.4 để không có hai thanh tiến trình.

## 6. Luồng người dùng

### 6.1 Luồng chính

```mermaid
flowchart TD
    Start["Owner mở Báo cáo Agent"] --> Allow{"Duyệt và thực thi, trang nêu phạm vi GĐ3?"}
    Allow -->|"Có: một lần cho phép"| Auto["Agent tái hiện, sửa, chụp trước và sau; hệ thống tạo PR vào main"]
    Auto --> AutoCi{"CI của PR"}
    AutoCi -->|"Lỗi, còn lượt"| Fix["Agent sửa, commit tiếp vào PR"]
    Fix --> AutoCi
    AutoCi -->|"Lỗi sau 2 lượt"| Held["Giữ, báo Owner"]
    AutoCi -->|"Đạt"| OwnerMerge["Owner merge"]
    OwnerMerge --> AutoProof["Đủ 5 bằng chứng triển khai"]
    AutoProof --> Look{"Agent mở lại website thật"}
    Look -->|"Hết lỗi"| AutoReply["Tự trả lời tin gốc"]
    Look -->|"Còn lỗi, chưa rõ"| Held
    AutoReply --> Receipt
    Allow -->|"Không"| Plan["Agent sửa trên bản sao"]
    Plan --> Patch["Chờ Agent: review-ready"]
    Patch --> Gate{"GĐ3 đang bật và ticket thuộc GĐ3?"}
    Gate -->|"Không"| Legacy["Xem và tải bản vá như hiện nay"]
    Gate -->|"Có"| Review["Xem diff và duyệt bản vá"]
    Review --> Pr["Tạo hoặc liên kết PR vào main"]
    Pr --> Ci["CI đúng head và base"]
    Ci --> Merge["Merge: Owner, hoặc Agent nếu ủy quyền còn hiệu lực"]
    Merge --> Proof["Đủ 5 bằng chứng triển khai"]
    Proof --> Reply["Duyệt đúng nháp, hoặc tự gửi nếu ủy quyền còn hiệu lực"]
    Reply --> Receipt["Biên nhận, ticket hoàn tất"]
```

### 6.2 Luồng lỗi và chặn

```mermaid
flowchart TD
    PrState{"PR đủ điều kiện?"} -->|"Draft, conflict, review chặn, CI lỗi"| Blocked["PR bị chặn, không có nút merge"]
    PrState -->|"Head đổi sau khi duyệt"| Void["Hủy phê duyệt, duyệt lại"]
    PrState -->|"Đạt"| MergeGate{"GĐ3 bật, không dừng, có quyết định merge còn hiệu lực?"}
    MergeGate -->|"Không"| NoMerge["Không gọi merge"]
    MergeGate -->|"Có"| Merged["Giữ chỗ rồi merge"]
    Merged --> Run{"Có run đúng SHA?"}
    Run -->|"Không, quá 5 phút"| Alert["Cảnh báo Admin, Ops nếu bật"]
    Run -->|"Chạy quá 35 phút"| Alert
    Run -->|"Bước deploy hoặc smoke bị bỏ qua, lỗi"| NotDone["Chưa xác minh triển khai"]
    Alert --> Reconcile["Đối soát, không đánh dấu đã triển khai"]
    NotDone --> Reconcile
    Run -->|"Đủ 5 bằng chứng"| Source{"Xác minh được tin gốc?"}
    Source -->|"Không"| Hold["Giữ phản hồi"]
    Source -->|"Có"| SendGate{"GĐ3 bật và không dừng?"}
    SendGate -->|"Không"| Hold
    SendGate -->|"Có"| Approved{"Owner đã duyệt nháp hiện hành, hoặc ủy quyền tự gửi còn hiệu lực?"}
    Approved -->|"Không"| Wait["Chờ Owner duyệt"]
    Approved -->|"Có"| Send["Giữ chỗ rồi gửi"]
    Send --> Result{"Có biên nhận?"}
    Result -->|"Có"| Done["Đã gửi"]
    Result -->|"Chưa rõ"| Check["Đối soát tay, không tự gửi lại"]
```

## 7. Tương tác

### 7.1 Bàn phím và trợ năng

| Thao tác | Hành vi |
|---|---|
| Tab / Shift+Tab | Đi theo thứ tự: chế độ xem, khu vực, Dừng khẩn cấp, danh sách, chi tiết. Viền tiêu điểm luôn thấy được. |
| Mũi tên trái, phải; Home; End trên hàng khu vực | Chuyển khu và giữ tiêu điểm trên tab (desktop, tablet) |
| Enter / Space trên một ticket | Mở chi tiết. Điện thoại đưa tiêu điểm vào tiêu đề ticket |
| Bấm, chạm, Enter hoặc Space trên một thẻ ngoài chế độ chọn nhiều | Nút mở ticket chiếm thân thẻ, tách khỏi nút "⋯". Tên nút nêu mục đích và số ticket nếu có. Mở đúng khu và đúng ticket, mỗi lần kích hoạt đúng một lần. Hàng không kích hoạt duyệt, PR, merge, gửi hay công tắc |
| Nút "‹ Bảng ticket" (ticket mở từ bảng) hoặc nút Back của trình duyệt | Về bảng, tiêu điểm ở đúng thẻ vừa mở |
| Kéo thẻ sang cột khác (chuột: kéo ngay; cảm ứng: giữ 0,3 giây rồi kéo) | Từng cột nói trước thả vào đó là làm gì; bước chưa làm được thì nói lý do; cột không có bước nào thì mờ đi. Thả chỉ **mở hộp xác nhận** của bước đó, có đề xuất hoặc thông tin PR để đọc và đích của thao tác. Thẻ đứng ở cột mới với nhãn "Chờ bạn xác nhận"; Hủy thì về chỗ cũ. Khi có đích khuất, thanh ở đáy chỉ hiện các đích thả được. Kéo chuột sát mép để cuộn ngang |
| **Chọn nhiều** hoặc Ctrl/Cmd + bấm thẻ | Bấm từng thẻ để chọn hoặc bỏ chọn. Kéo một thẻ đã chọn để di chuyển cả nhóm hoặc dùng **Thao tác** kèm số lượng. Thẻ chỉ xem không chọn được. Đổi dự án hoặc ra khỏi bảng sẽ bỏ lựa chọn |
| Chuyển trạng thái cho nhóm | Mỗi thẻ phải có cùng thao tác tới cùng cột. Nếu có nhiều thao tác chung, chọn rõ một thao tác. Đọc từng đề xuất, PR hoặc lời nhắn trong một hộp xác nhận. Đóng hộp trước khi xác nhận sẽ trả tất cả thẻ về chỗ cũ. Sau khi xác nhận, hệ thống ghi từng lệnh theo danh sách. Nếu một lệnh bị từ chối hoặc chưa rõ kết quả, bảng nêu thẻ bị dừng và những thẻ đã ghi nhận. Các thẻ sau chưa được gửi |
| Xếp một nhóm trong cùng hàng chờ | Giữ thứ tự các thẻ trong hàng trước khi kéo, kể cả khi chọn cách quãng hoặc chọn từ dưới lên. Thả tại vạch chỉ vị trí hoặc dùng menu. Lưu thứ tự một lần cho cả nhóm |
| Kéo thẻ lên hoặc xuống trong hàng chờ | Đổi thứ tự Agent nhận việc, lưu ngay, có nút Hoàn tác. Không cần mật khẩu vì không duyệt, không khởi chạy và không gửi gì. Việc đang chạy không bị ngắt. Ticket mới vào cuối hàng |
| Esc, thả ra ngoài, hoặc chạm rồi trượt ngay | Giữ rồi nhả tại chỗ không chuyển bước. Vuốt ngang để đổi cột, vuốt dọc để xem các thẻ của cột |
| Nút "⋯" trên thẻ | **Chuyển trạng thái** liệt kê tên cột và việc sẽ làm, mỗi việc một lần. Lệnh bị khóa kèm lý do. Tiếp theo là **Thứ tự trong hàng chờ** nếu xếp được. Trên điện thoại, menu mở sát đáy, vùng chạm tối thiểu 44px. Esc hoặc chạm ra ngoài đóng và trả tiêu điểm về "⋯" |
| Dải trạng thái trên bảng | Hiện số thẻ từng cột và đánh dấu cột đang xem. Chạm, bấm, dùng mũi tên trái, phải, Home hoặc End để chuyển cột |
| Địa chỉ `#agent-reports/N` | Mở thẳng ticket N ở đúng khu. Không có ticket đó thì về bảng và báo không tìm thấy. Không bao giờ hiện ticket khác thay thế |
| Nút "Danh sách ticket" (điện thoại) | Quay lại, tiêu điểm về đúng ticket vừa mở |
| Hộp xác nhận GĐ3 mở hoặc mở lại | Hộp mở từ đầu nội dung, tiêu điểm ở tiêu đề hộp để đọc ngữ cảnh trước. Không ô nào nhận tiêu điểm nên bàn phím ảo không bật lúc mở |
| Tab / Shift+Tab trong hộp | Từ tiêu đề, Tab tới điều khiển đầu tiên (ô nhập nếu có), rồi Hủy, nút xác nhận và quay vòng; Shift+Tab đi ngược. Tiêu điểm không ra ngoài hộp |
| Hộp dài, màn hẹp hoặc thấp | Cuộn trong hộp đọc được toàn bộ. Ô đang dùng cùng viền tiêu điểm được kéo vào trọn trong hộp; khi sai mật khẩu ở phần cài đặt, lỗi cũng được kéo vào |
| Bị từ chối trong lúc xác nhận | Hộp cuộn tới lý do ở cuối, tiêu điểm vào nút Hủy |
| Esc | Đóng hộp, không ghi gì, tiêu điểm về nút đã mở hộp. Đang gửi xác nhận thì Esc không đóng |
| Thao tác sẵn có | Tab chuyển giữa các thao tác cho phép. Bấm duyệt, từ chối hoặc hủy sẽ mở hộp xác nhận |

Lưu ý khi làm thật: không đặt `scroll-padding` trên hộp cuộn. Ở bản màu, Chromium đã cuộn giữa lúc chạm vào ô, làm chữ gõ không vào ô. Kéo ô vào vùng nhìn thấy sau khi ô đã nhận tiêu điểm.

Trạng thái và thông báo có chữ, không chỉ màu hoặc ký hiệu. Thông báo sau thao tác được trình đọc màn hình đọc (`role="status"`), lỗi dùng `role="alert"`.

### 7.2 Xác thực và phòng nhấn đúp

- Phiên đăng nhập đủ cho mọi bước trên từng ticket, kể cả dừng, tiếp tục riêng, tạo PR, gộp vào `master`, xác nhận trang thật và gửi phản hồi. Dừng khẩn cấp cũng dùng phiên hiện tại vì thao tác này chỉ thu hồi quyền.
- Duyệt, từ chối, hủy, merge và gửi đều có một hộp xác nhận, ghi rõ dự án, ticket và đích. Cảnh báo rõ nếu thay đổi trang khách hàng đang dùng. Trả lời GĐ2 và **Phân tích lại** trên trang ticket gửi thẳng.
- Công tắc dự án, bật tắt giai đoạn, tiếp tục sau dừng khẩn cấp, đổi key, tài khoản, model, hãng AI và dự án luôn hỏi mật khẩu.
- Đang gửi xác nhận thì nút bị khóa. Nhấn đúp chỉ tạo **một** yêu cầu.
- Sau khi ghi nhận, nói rõ hệ thống sẽ làm gì. Nếu còn ticket trong **Cần bạn**, có nút **Ticket tiếp theo cần bạn (n)**. Không tự chuyển. Máy chủ chặn trùng và trang không tự gửi lại khi chưa rõ kết quả.
- Sai mật khẩu ở phần cài đặt thì xóa ô, giữ nguyên màn, báo lỗi. Các lỗi khóa tạm, CSRF, máy chủ bận giữ cách báo hiện có.
- Báo cáo đổi hoặc GĐ3 bị tắt trong lúc xác nhận: không ghi gì, nêu lý do, yêu cầu xem lại.
- Công tắc chỉ đổi vị trí sau khi xác thực thành công; hủy thì giữ nguyên.
- Mất kết nối giữa lúc gửi yêu cầu: báo "Chưa rõ kết quả", không tự gửi lại, chờ trạng thái mới từ máy chủ.

### 7.3 Ô chọn

Áp dụng [Design System Select và Combobox](design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md). Trong GĐ3:

- Ô duy nhất trong luồng chính là **Khu vực** trên điện thoại: `<select>` gốc, nhãn gắn bằng `for`, một mũi tên, giá trị theo ID của khu.
- Đổi Khu vực chỉ điều hướng. Không ghi gì, không đụng nút hành động hay trạng thái chờ duyệt. Trên Windows, phím mũi tên ở hộp đang đóng đổi khu ngay.
- Ô chọn cấu hình nếu có sau này: đổi giá trị chỉ tạo nháp, lưu qua xác thực như hiện nay.
- GĐ3 không có combobox.

## 8. Trạng thái dữ liệu và quyền

GĐ3 tắt, đang dừng và chưa có ticket ở mục 5.3. Các trường hợp còn lại:

| Trường hợp | Hiển thị | Thao tác |
|---|---|---|
| Đang tải | Khung chờ, "Đang tải báo cáo…", nhãn GĐ3 "chưa đọc được trạng thái" | Chưa có thao tác ticket |
| Lỗi tải | "Không tải được báo cáo", nút Thử lại | Chỉ thử lại |
| Dữ liệu cũ | Dải thông báo kèm giờ cập nhật, nút Làm mới | Khóa thao tác GĐ3; **vẫn dừng khẩn cấp được**. Thao tác sẵn có vẫn do máy chủ kiểm phiên bản |
| Đang chờ hệ thống | Thẻ "Đang chờ" nêu đang chờ gì | Ẩn nút của ticket đó |
| Thiếu quyền GitHub | Dải thông báo | Khóa tạo PR và merge; vẫn xem |
| Phiên hết hạn | "Phiên đã hết hạn" | Chỉ đăng nhập lại; yêu cầu đang soạn không được gửi |

Quyền: chỉ Owner đã đăng nhập Admin thao tác được. Không có vai chỉ xem hay nhiều cấp quyền trong đợt này. Nội dung ticket, mã và nhận xét chỉ là dữ liệu hiển thị.

## 9. Wireframe

### 9.1 Bố cục

```mermaid
flowchart TB
    Header["Thanh đầu trang hiện có: 4 chế độ xem"] --> Bar["Thanh Báo cáo Agent: 5 khu vực, trạng thái GĐ3, Dừng khẩn cấp"]
    Bar --> Notice["Dải thông báo khi dừng, dữ liệu cũ, thiếu quyền"]
    Notice --> List["Danh sách ticket (trái)"]
    Notice --> Detail["Chi tiết ticket (phải)"]
    Detail --> D1["Tiêu đề, dự án, 7 bước và thẻ quyết định"]
    D1 --> D2["Việc tiếp theo"]
    D2 --> D3["Nội dung theo khu và bằng chứng"]
    D3 --> D4["Lịch sử của ticket (thu gọn)"]
```

Bảng ticket và Cấu hình & lịch sử không có danh sách ticket ở bên trái.

- **Bảng ticket** dùng phần màn hình còn lại dưới thanh công cụ. Sáu cột đứng cạnh nhau. Nếu thiếu chỗ, dùng thanh cuộn ngang ở đáy bảng hoặc vuốt sang cột kế tiếp. Trên điện thoại, mỗi cột chiếm khoảng 86% để lộ một phần cột sau. Danh sách thẻ cuộn dọc riêng dưới tiêu đề từng cột. Khi cập nhật, giữ vị trí ngang của bảng và vị trí dọc từng cột.
- **Cần bạn** xếp lỗi trước rồi tới việc chờ lâu nhất. Hàng **Chờ sửa mã** nằm trong **Đã xác nhận**. Trong **Đang phân tích và sửa**, việc đang chạy đứng trước hàng **Chờ phân tích**. Các hàng chờ theo thứ tự Agent nhận việc. Bảng tắt, trống, đang tải, gặp lỗi hay hết phiên đều dùng cùng chiều rộng.
- **Cấu hình & lịch sử** giữ một cột tối đa 1120px, canh giữa.

### 9.2 Responsive

| Mức | Chiều rộng | Bố cục |
|---|---|---|
| Desktop | từ 1100px | Nội dung bên trái, thẻ quyết định bên phải giữ trong tầm nhìn khi cuộn |
| Tablet | 768–1099px | Một cột, thẻ quyết định trước nội dung. Thanh khu vực tự xuống dòng |
| Điện thoại | dưới 768px | Một màn mỗi lúc. Bảy bước dùng tên ngắn. Khi thẻ quyết định cuộn khỏi màn hình, một thanh gọn ở đáy đưa trở lại thẻ, chừa chỗ cho nội dung và bàn phím |

Mốc trên trùng 1023px và 767px đang có trong `app.css`. Tên ticket và mã phiên bản được xuống dòng theo từ; diff tự xuống dòng, không tạo cuộn ngang cả trang.

### 9.3 Thành phần

| Dùng lại | Mới, cần cho GĐ3 |
|---|---|
| `.view-nav`, khung `#agent-dashboard` / `.agent-sidebar` / `.agent-detail`, `#agent-back` | Hàng tab 5 khu vực và hộp chọn trên điện thoại |
| `.action-btn`, `.agent-primary`, `.agent-controls`, liên kết "Tải bản vá" | Thẻ quyết định nêu rõ lý do bị chặn |
| `.agent-approval` (giữ nguyên cho thao tác sẵn có), mẫu `<dialog>` của `.filter-dialog`, `.field` | Hộp xác nhận chung cho thao tác GĐ3 |
| `.agent-block`, `.agent-step`, `.agent-line`, `.agent-diff` | Danh sách kiểm Đạt / Không đạt / Chờ |
| `.badge`, `.chip`, `.error`, kiểu dải `.expiry-banner`, ô chọn theo [Design System](design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md) | Công tắc chính sách (dựa trên kiểu checkbox của `#project-panel`), dải thông báo dừng và dữ liệu cũ |

## 10. KPI và điều kiện nghiệm thu

Số đo sản phẩm là **K1–K9** trong [Master](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md#5-số-đo-thành-công). Riêng giao diện, bản triển khai phải đạt:

| Mã | Điều kiện | Ngưỡng |
|---|---|---|
| UX1 | Số lần bấm từ Bảng ticket tới ticket cần làm | 1 |
| UX2 | Nút chính trong thẻ Việc tiếp theo | tối đa 1 |
| UX3 | Cuộn ngang cả trang ở 390×844, 768×1024, 1024×768, 1440×900, 1920×1080 | 0 |
| UX4 | Vùng bấm của nút, hộp chọn, công tắc | cao từ 44px |
| UX5 | Nhấn đúp nút xác nhận | đúng 1 yêu cầu |
| UX6 | Nút merge trên PR bị chặn; nút gửi khi thiếu bằng chứng, chưa rõ kết quả, đã gửi | không xuất hiện |
| UX7 | Tự merge và tự gửi khi mới cài | đều tắt, bật độc lập |
| UX8 | Hoàn thành duyệt bản vá chỉ bằng bàn phím | được |
| UX9 | Thao tác GĐ3 ghi mới khi GĐ3 tắt hoặc đang dừng | 0 |
| UX10 | Báo cáo Agent cũ mở được, duyệt được, tải được bản vá khi GĐ3 tắt, dừng, chưa có ticket | 100% |
| UX11 | Ủy quyền đang chờ còn chạy sau khi tắt công tắc hoặc bật lại | 0 |
| UX12 | Nháp hoặc tin gốc của ticket này hiện ở ticket khác | 0 |
| UX13 | Khung chứa các cột của bảng ticket, đo khoảng cách từ nội dung tới mép trái, mép phải vùng hiển thị (`clientWidth`) ở 390, 768, 1024, 1440, 1920px | 16px (điện thoại 12px), sai số ≤0,5px |
| UX14 | Số cột của Bảng ticket | 6 cột cùng hàng, cách nhau 12px. Ở 320 và 390px, vuốt một lần tới được cột kế và trang không tràn ngang |
| UX15 | Bề rộng khung Cấu hình & lịch sử | không đổi: tối đa 1120px, canh giữa |
| UX16 | Thẻ ticket trên bảng và cảnh báo trong **Dự án** | Cảnh báo và thẻ mở đúng ticket của dự án. Khi chọn nhiều, bấm thân thẻ để chọn hoặc bỏ chọn. Mọi bước kéo đều có trong menu **⋯** của từng thẻ hoặc menu **Thao tác** của nhóm, với điểm Tab riêng (WCAG 2.5.7, G219) |
| UX17 | Một lần bấm, chạm, Enter hoặc Space trên hàng; nhấn đúp | đúng 1 lần điều hướng tới đúng ticket, đúng khu; 0 thao tác ghi, 0 hộp xác nhận |
| UX18 | Hàng khi trỏ, nhấn, focus bàn phím | nhìn khác trạng thái thường |
| UX19 | Ô chọn | một kiểu chung, một mũi tên trong khung, chữ không chồng mũi tên, cao từ 44px, chữ từ 16px |
| UX20 | Giá trị ô chọn bị cắt | đọc đủ được ngay cạnh ô bằng mắt |
| UX21 | Danh sách của ô chọn thay đổi | giữ lựa chọn theo ID; mục bị gỡ thì báo lỗi tại ô, không tự chọn mục khác |
| UX22 | Trường lỗi | giữ viền lỗi cả khi trỏ và focus; hết lỗi thì bỏ `aria-invalid` và mô tả lỗi cũ |
| UX23 | Tương phản chữ; viền ô chọn, ô nhập, nút | từ 4,5:1 (chữ lớn 3:1); viền từ 3:1 |
| UX24 | Ô chọn và combobox ở màn Admin cũ, sau triển khai | kiểm hồi quy đạt ở mọi nơi trong danh mục của quy chuẩn |
| UX25 | Hộp xác nhận GĐ3 khi mở và mở lại | cuộn ở đầu, tiêu đề đủ chữ, tiêu điểm ở tiêu đề, không ô nhập nào nhận tiêu điểm |
| UX26 | Hộp xác nhận ở 320px hoặc màn thấp: đọc, gõ, sai mật khẩu ở phần cài đặt | đọc hết bằng cuộn; ô đang dùng, viền tiêu điểm, lỗi và nút nằm trọn trong hộp; chữ gõ vào đúng ô |
| UX27 | Tab, Shift+Tab, Esc trong hộp | tiêu điểm quay vòng trong hộp; Esc đóng và trả tiêu điểm về nút đã mở, trừ khi đang gửi |

Trên wireframe (2026-12-23 16:27): 223 ảnh luồng ở 4 kích thước, thêm ảnh đo Tổng quan ở 5 kích thước, 343/343 kiểm tra đạt, 0 lỗi bố cục theo phép đo tự động (tràn ngang, chữ rớt từng ký tự, vùng bấm thấp hơn 44px), 0 lỗi console. Đây là kiểm **bản vẽ**, không phải E2E của sản phẩm; UX9–UX12 ở sản phẩm phải được kiểm cả phía máy chủ. Số đo Tổng quan ở 1440px: nội dung rộng 1408px (trước đó 1088px), ở 1920px: 1888px (trước đó 1088px). Độ tương phản và trình đọc màn hình chưa được kiểm.

Trên bản màu Stage 2 (2026-12-23 17:23, sau khi sửa hộp xác nhận): hồi quy luồng 490/490 đạt ở 6 kích thước (1920, 1440, 1024, 768, 390, 320px), 336 ảnh luồng và 72 ảnh bề rộng Tổng quan, 0 lỗi bố cục tự động, 0 lỗi console, 0 yêu cầu mạng. Kiểm riêng hàng bấm được, ô chọn, tương phản, thu phóng, tên dài và màu cưỡng bức: 130/130 đạt. Tương phản chữ thấp nhất đo được 5,76:1 (1318 mẫu), nút bị khóa 6,15:1, viền ô và nút thấp nhất 3,82:1. Thu phóng 200% và 400% được mô phỏng bằng bề rộng 720px và 320px, chưa dùng lệnh zoom của trình duyệt. Chưa thử Safari, Firefox, thiết bị cảm ứng thật, menu của iOS và Android, trình đọc màn hình. UX24 chỉ kiểm được sau khi triển khai.

Kiểm độc lập do coordinator báo lại (17:28): 21/21 tương tác hộp gửi #905, 546 mã băm khớp; hình mẫu ô chọn toàn Admin trên Chromium 110/110, focus và hover ở trường lỗi 12/12, luồng 4/4; bộ test Admin nền 17/17. Chưa thử thiết bị thật.

UX25–UX27 trên bản màu: 1690/1690 đạt với 11 hộp xác nhận ở 320×640, 390×844, 320×360, 320×256, 844×390, 768×1024, 720×450 và 1440×900, thêm lượt thu chiều cao còn 330px lúc đang gõ. Khi mở và mở lại, cuộn ở 0 và phía trên tiêu đề còn 16px; điều khiển đang dùng cách mép hộp ít nhất 11px. Trước khi sửa, ở 320×640, hộp gửi #905 mở ra đã cuộn 42px, tiêu đề khuất 26px, và tiêu điểm rơi vào ô nhập. Bàn phím ảo chỉ được mô phỏng bằng chiều cao màn hình, chưa thử trên máy thật.

## 11. Design System Audit

### Design System Audit
- **Audit Date**: 2026-12-23 15:45
- **Status**: ⚠️ Có giá trị cứng sẵn trong `app.css`, không chặn wireframe
- **Token Compliance**: khối kiểu `.agent-*` dùng token. Wireframe dùng lại tên token (`--bg`, `--card`, `--muted`, `--border`, `--border-strong`, `--fg`, `--fg-muted`, `--font-*`, `--t-*`, `--sp-*`, `--r`) với giá trị xám riêng cho bản vẽ, không sửa token thật.
- **Hardcoded Values** (giá trị màu ngoài `:root` trong [`app.css`](../../listener/src/tg_triage/admin_static/app.css), theo số dòng ở mã nền): 30 (`.live .dot`), 39 (`.chip[aria-pressed]`), 48 (`.row[aria-current]`), 81 (`pre`), 121 (hiệu ứng pulse), 162 và 164 (viền trạng thái), 183, 188, 192 (bảng profile), 437 (`.filter-dialog::backdrop`), 468, 479, 482, 483, 484 (khu batch), 582 (`.journey-wait`), 685 (`#mb-catalog`).
- **Recommendations**: thành phần GĐ3 chỉ dùng token sẵn có; trạng thái dùng `--s-*` và `--surface-*` kèm chữ. Không dọn giá trị cứng ở khu khác trong đợt này. Kiểu nền cảnh báo và viền trạng thái nếu cần token mới thì nêu ở Stage 2 để Owner duyệt.
- **Auditor**: Claude Code (executor)

### Select và Combobox: rà mã nền `0a379aa`

- **Trước ngày 23/12/2026**: chưa tìm thấy quy định dự án nào về ô chọn trong tài liệu repo, quy tắc kênh hay quy tắc frontend của harness. Chỉ có quy tắc chung về nhãn, focus, vùng bấm 44px và tương phản (`frontend-code-standards` §14, viết cho một dự án React nên chỉ lấy ngưỡng web).
- **Đang có**: 9 `<select>` khai báo sẵn trong `index.html`, thêm các ô do `app.js` tạo (4 bộ lọc nhật ký, các ô của Assistant), và 2 combobox gõ tìm model ở Code Repro.
- **Không đồng bộ**, ít nhất 5 cách tạo kiểu: Phạm vi batch (mũi tên tự vẽ, nền `--card`); Code Repro và Assistant (mũi tên SVG, viền `--border`, nền `--bg`); Agent Microbig (mũi tên của trình duyệt); bộ lọc nhật ký (kiểu riêng, lề 6px); Quản lý dự án (chỉ `.field`, ô Token GitHub không có nhãn nhìn thấy).
- **Viền hiện tại**: `--border-strong` đạt 2,36:1 trên `--bg` và 2,07:1 trên `--card`, dưới mức 3:1.
- **Đo trên trình duyệt** (bản rà riêng của coordinator, phần Key & cấu hình): tên model chạm mũi tên, mức suy luận thiếu chỗ ở điện thoại, ô Token tràn vùng chứa, lỗi nhóm Ops và model mất không nằm cạnh ô.
- **Đã chốt** (Owner, 16:47): “bổ sung quy chuẩn select box vào Design System và đồng bộ toàn bộ Admin luôn nhé”. Quy chuẩn nằm ở [Design System](design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md); tài liệu này không chép lại.

### Stage 2: bản màu

- **Token**: khối `:root` của bản màu chép nguyên giá trị từ `app.css`; không đổi token thật, không thêm mã màu mới.
- **Đã duyệt (17:28)**: `--control-border` = `color-mix(in srgb, var(--border-strong) 55%, var(--fg-muted))` cho viền ô chọn, ô nhập và nút. Nút chính dùng `--link` như nút Agent hiện có.
- **Phân cấp**: viền đầu thẻ và chữ cho biết ai đang giữ việc (cần bạn, hệ thống đang chờ, đã xong, đã dừng); thao tác sẵn có của Agent dùng viền đứt `--s-hold`; mọi trạng thái đều có chữ.
- **Kết luận**: ✅ Owner đã duyệt token viền và hình mẫu lúc 17:28 ngày 23/12/2026. `app.css` chỉ sửa khi vào mốc viết mã (Master mục 6).

## 12. Design Links

### Stage 1: Wireframe
- **Công cụ**: HTML chỉnh sửa được và ảnh PNG. Pencil không khả dụng; Owner đã đồng ý dùng hai định dạng này.
- **Bản sửa được**: `wireframe/index.html` trong bộ bằng chứng wireframe (ngoài Git, coordinator giữ). SHA256 `df524af96bb6a35f33551433d757961a3f0e335cab329218bb5da3d1bc8677d0`.
- **Bản xem trước**: thư mục `desktop/`, `tablet/portrait/`, `tablet/landscape/`, `mobile/` của cùng bộ; `overview-width/` cho bề rộng Tổng quan, gồm cả 1920×1080.
- **Thời điểm tạo**: 2026-12-23 15:40; cập nhật 16:27
- **Thư viện thành phần thiết kế** (lúc làm Stage 1): chưa có; tham chiếu thành phần Admin ở mục 9.3.
- **Dữ liệu**: giả lập có nhãn "minh họa". Không gửi, không ghi gì thật. Dải "Công cụ xem" chỉ để đổi bộ dữ liệu và trạng thái bản vẽ, không thuộc sản phẩm. Thêm `#off`, `#empty`, `#none` hoặc `#auto` sau đường dẫn để mở thẳng trạng thái đó.
- **Decision**: ✅ Đã duyệt bản `df524af9…` (Tổng quan trải hết chiều rộng) bởi @AlexChu lúc 16:36 ngày 23/12/2026, kèm Q1–Q6 và bấm cả hàng

Ảnh nên xem trước:

| Ảnh (có ở cả desktop và mobile) | Nội dung |
|---|---|
| `01-tong-quan` | Việc cần làm và cảnh báo |
| `04-ticket-duyet-ban-va`, `05-xac-thuc-duyet-ban-va` | Duyệt bản vá và xác thực |
| `10-pr-cho-merge-thu-cong` | Merge thủ công |
| `14-deploy-bi-bo-qua` | Job xanh nhưng deploy bị bỏ qua |
| `18-phan-hoi-cho-duyet`, `24-phan-hoi-ket-qua-chua-ro` | Duyệt gửi và chưa rõ kết quả |
| `28-cau-hinh-lich-su`, `31-dung-khan-cap-khoa-gui` | Công tắc, lịch sử, dừng khẩn cấp |
| `42-tat-gd3-khoa-gui`, `43-tat-gd3-khoa-merge` | Tắt từ công tắc thì không gửi, không merge |
| `44-mac-dinh-tat-danh-sach`, `45-mac-dinh-tat-ban-va-cu`, `46-mac-dinh-tat-duyet-de-xuat` | Mặc định tắt vẫn dùng luồng cũ |
| `48-bat-chua-co-ticket-xu-ly` | Đã bật, chưa có ticket: báo cáo cũ còn đó |
| `52-thu-hoi-tu-merge`, `53-thu-hoi-tu-gui` | Thu hồi ủy quyền |
| `55-gui-905-noi-dung-da-sua`, `56-gui-917-tin-rieng` | Nội dung riêng từng ticket |

### Stage 2: Visual UI
- **Công cụ**: HTML, CSS tương tác và ảnh PNG, thay Pencil như Owner đã đồng ý.
- **Bản sửa được** (bộ bằng chứng bản màu, ngoài Git, coordinator giữ):
  - `visual/index.html` SHA256 `9528e20ace284d84b58f0968cda86a7e908e9d0df2da10b314901a606ae7ffdc`
  - `visual/visual.css` SHA256 `32f4299565d97c3c70a0d140598a3b8756b570459e06eec36b6bb090152f5da2`
  - `visual/select-states.html` (mẫu trạng thái ô chọn) SHA256 `5d48895dc4bbbf05bed54f07c57710b431f33bf9835a76a1f20773538cbcd13f`
- **Đầu vào**: wireframe đã duyệt `df524af9…`, không bị ghi đè.
- **Ảnh nên xem**: `desktop/01-tong-quan`, `mobile/01-tong-quan`, `desktop/04-ticket-duyet-ban-va`, `desktop/14-deploy-bi-bo-qua`, `mobile/46-mac-dinh-tat-duyet-de-xuat`, `states/mau-select-1440`, `states/mau-select-320`; hộp xác nhận ở phiên bản cũ, chỉ để đối chiếu lịch sử: `dialog/320x640-gui-905-1-mo` (mở), `-2-nhap` (đang nhập), `-3-loi` (sai mật khẩu), `dialog/320x256-gui-905-3-loi`.
- **Thời điểm**: 2026-12-23 17:23
- **Gói bằng chứng**: `delivery-visual-261223.zip` SHA256 `cae92dd01e5796417ff7a232f2f1032dabd49813e06fd260d9bbb0fc48109c7e`.
- **Decision**: ✅ Đã duyệt bởi @AlexChu lúc 17:28 ngày 23/12/2026: “Duyệt cả hai, triển khai luôn nhé, đảm bảo không ảnh hưởng đến luồng cũ đang chạy” rồi “cho Claude execute nhé”. Chưa duyệt sản phẩm, chưa sửa mã Admin, GĐ3 chưa bật.

### Hình mẫu ô chọn cho toàn Admin

- **Bản sửa được** (ngoài Git, coordinator giữ): `index.html` SHA256 `a312b584934ebefb8cfc14d0fddfdfe74c6ba1efce06f990ab39a2a59f08e644`; `preview.css` SHA256 `b4ada0f2bc5fe5b18e2fa8f6f95ca20b939276a0454e280bdc564bbe85daa297`.
- **Gói bằng chứng**: `admin-select-261223.zip` SHA256 `f595be4d12f20b537cfaaff986add87302bfdcaa97ba20569295af7a0ce5b505`.
- **Decision**: ✅ Đã duyệt cùng Stage 2 (17:28), áp dụng cho mọi Select và Combobox của Admin theo [Design System](design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md).

## 13. Chưa vẽ trong wireframe

Các hành vi sau vẫn là yêu cầu, nhưng chưa có màn riêng; Engineering và QA Doc phải nêu cách hiển thị:

- Tạo PR hoặc merge có kết quả chưa rõ: cùng cách với lần gửi chưa rõ (đối soát, không tự thử lại).
- Ticket xếp hàng vì đang có một merge/deploy tự động khác.
- Khóa tạm sau nhiều lần sai mật khẩu ở phần cài đặt, lỗi CSRF, máy chủ bận.
- Tin gốc đổi nhóm hoặc topic (wireframe chỉ vẽ trường hợp không đọc lại được).
- Có bản mới hơn, rollback hoặc revert sau khi đã merge.
- Nội dung bản vá và tệp tải về là dữ liệu giả; bản vẽ không gọi API của Admin.
- Combobox và ô chọn của các màn Admin cũ không nằm trong bản màu GĐ3; xem hình mẫu ô chọn ở mục 12.

## 14. Lựa chọn Owner đã duyệt

**Đã chốt trong Master, không hỏi lại**: chỉ ticket mới và mặc định tắt; merge thủ công và duyệt phản hồi là mặc định; hai tùy chọn tự động bật độc lập; dừng khẩn cấp chặn mọi thao tác ghi mới, kể cả việc đang xếp hàng; kết quả chưa rõ phải đối soát và không tự gửi lại.

**Đã duyệt** lúc 16:36 ngày 23/12/2026 (giờ Việt Nam). Owner trả lời câu hỏi duyệt bố cục mới và sáu đề xuất của bản v1.0.2, gồm đề xuất bấm được cả hàng: “Duyệt, cho phép bấm cả hàng và tiếp tục dựng giao diện màu nhé. và check Design system xem đã có quy định về các select box chưa? (phần component này rất hay bị lỗi và không đồng bộ)”.

| Mã | Câu hỏi | Quyết định |
|---|---|---|
| Q1 | Tắt công tắc thì việc đang chờ xử lý thế nào? | Như mục 5.6: thu hồi ngay, chuyển thủ công, không chạy bù; yêu cầu đã rời máy chỉ đối soát |
| Q2 | Sau đối soát "Không thấy", có cho gửi lại không? | **Không cho gửi lại** nếu chỉ có "Không thấy" |
| Q3 | Dừng khẩn cấp có nhập mật khẩu không? | **Không.** Dùng phiên đăng nhập. Mở lại dự án sau khi dừng vẫn cần mật khẩu (mục 7.2) |
| Q4 | Điện thoại chọn khu vực bằng gì? | **Hộp chọn** |
| Q5 | Câu phản hồi viết thế nào? | Viết cụ thể theo từng ticket. Ví dụ: "Đã cập nhật phần hiển thị ảnh sản phẩm trên điện thoại và kiểm tra trên website. Bạn xem lại giúp mình nhé." Chỉ là mẫu minh họa; mẫu chính thức ghi vào Business DOCS trước P4 |
| Q6 | Khi GĐ3 tắt hoặc dừng, có cho sửa nháp, bỏ qua, đánh dấu đã tự trả lời không? | Không; chỉ xem, đọc lại và đối soát. Bật lại rồi mới ghi |
| Hàng | Mở ticket từ Tổng quan phải bấm nút Mở? | Không. Bấm được cả hàng |

Câu mẫu ở Q5 vẫn chỉ minh họa; mẫu chính thức phải ghi vào Business DOCS trước P4.

## 15. Related Documents

- [Master Doc GĐ3 Microbig](../00-master/microbig-delivery-noissue_master_261223_v1.0.0.md): phạm vi, quy tắc vận hành, số đo, mốc
- [Business DOCS Telegram triage](telegram-triage-noissue_business_261015_v1.0.0.md): nguồn quy tắc nghiệp vụ chính thức
- [Rulebook Telegram triage](telegram-triage-noissue_rulebook_261027_v1.0.0.md)
- [Quy tắc kênh gửi](../../listener/rules/channels.md)
- [Design System Select và Combobox](design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md): quy chuẩn ô chọn toàn Admin
- [Engineering Doc GĐ3](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md)
- [QA Doc GĐ3](../03-qa/microbig-delivery-noissue_qa_261223_v1.0.0.md)
- [Tasks Doc GĐ3](../04-tasks/microbig-delivery-noissue_tasks_261223_v1.0.0.md)

## 16. Lịch sử

| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---|---|---|---|---|---|---|
| v1.0.16 | 2026-12-27 | 07:09 | Codex / AlexChu | Đặt quyết định, câu hỏi và thao tác vào một thẻ cho cả ba khu vực. Thống nhất tiến trình, chi tiết kỹ thuật và phạm vi cần mật khẩu. | Chờ duyệt | Review |
| v1.0.15 | 2026-12-27 | 02:18 | Codex / AlexChu | Đưa chế độ và cảnh báo vào Chi tiết của từng dự án. Số cảnh báo trên dòng mở đúng phần cần xem. | Chờ duyệt | Review |
| v1.0.14 | 2026-12-27 | 01:59 | Codex / AlexChu | Mục 5.2, 9 và UX16 cập nhật chiều cao bảng, cảnh báo theo dự án, đường nối giữa các thẻ, nguồn đối chiếu và cách duyệt ticket trùng tệp. | Chờ duyệt | Review |
| v1.0.13 | 2026-12-26 | 18:54 | Codex / AlexChu | Thêm chọn nhiều thẻ, kéo nhóm, xác nhận chung và cách đọc kết quả khi một ticket bị từ chối. | Chờ duyệt | Review |
| v1.0.12 | 2026-12-26 | 09:27 | Codex / AlexChu | Mục 5.2, 5.4, 7 và 9 mô tả lọc theo dự án, dải trạng thái gọn, sáu cột, duyệt bước đang chờ, hủy ticket và chuyển trạng thái trên điện thoại. Cập nhật UX13, UX14 và UX16. | Chờ coordinator | Review |
| v1.0.11 | 2026-12-25 | 22:30 | Claude Code | Mục 7.2 và Q3 từng dùng cơ chế xác nhận cũ, được thay ở v1.0.14. | @AlexChu | Review |
| v1.0.10 | 2026-12-25 | 21:00 | Claude Code | Tổng quan thành Bảng ticket bốn cột (mục 5.2, 9.1), địa chỉ riêng cho từng ticket, số việc chờ bạn trên menu; kéo thả để chuyển bước và xếp hàng chờ. | @AlexChu (“cải thiện các màn hình khác ưu tiên UX dễ sử dụng”, “triển khai kéo thả”) | Review |
| v1.0.9 | 2026-12-24 | 03:11 | Claude Code | Tiến trình GĐ3 trên Admin như GĐ2 (mục 5.9), kiểm website thật trước khi trả lời, ảnh trước và sau. | @AlexChu (luồng) | Review |
| v1.0.8 | 2026-12-24 | 02:00 | Claude Code | Luồng một lần cho phép: mục 5.4, 5.8, 6.1. Bố cục, giao diện màu và ô chọn đã duyệt không đổi. | @AlexChu (luồng) | Review |
| v1.0.7 | 2026-12-23 | 19:35 | Claude Code | Ghi nhận duyệt toàn bộ P0 lúc 18:11 và giao P1–P6. Không đổi giao diện đã duyệt. | @AlexChu (P0) | Approved |
| v1.0.6 | 2026-12-23 | 17:46 | Claude Code | Ghi nhận Owner duyệt giao diện màu Stage 2 và hình mẫu ô chọn toàn Admin (17:28). Gắn Engineering, QA, Tasks Doc. Không đổi giải pháp, UX1–UX27 và ảnh đã duyệt. | @AlexChu (Stage 2, ô chọn) | Approved |
| v1.0.5 | 2026-12-23 | 17:23 | Claude Code | Sửa hộp xác nhận bản màu: mở từ tiêu đề, không bật bàn phím, giữ ô và lỗi trong tầm nhìn, quay vòng Tab. Thêm UX25–UX27, bỏ giới hạn 320px cũ. | chờ coordinator | CHỜ OWNER |
| v1.0.4 | 2026-12-23 | 16:57 | Claude Code | Stage 2: bản màu, hàng bấm được, rà ô chọn, UX16–UX24, liên kết Design System theo phạm vi mở rộng 16:47. | chờ coordinator | CHỜ OWNER |
| v1.0.3 | 2026-12-23 | 16:41 | Claude Code | Ghi nhận Owner duyệt wireframe Stage 1, Q1–Q6 và bấm cả hàng (16:36). Bắt đầu Stage 2. | @AlexChu (bố cục Stage 1) | Stage 2 chờ Owner |
| v1.0.2 | 2026-12-23 | 16:29 | Claude Code | Theo phản hồi của Owner: Tổng quan trải hết chiều rộng thay vì gom giữa. Thêm UX13–UX15. Không đổi khu khác và quyết định. | chờ coordinator | Draft |
| v1.0.1 | 2026-12-23 | 16:10 | Claude Code | Sửa hai lỗi chặn duyệt: GĐ3 tắt vẫn gửi được, và mất đường vào báo cáo cũ. Thêm thu hồi ủy quyền, nội dung riêng từng ticket, cổng duyệt trong luồng lỗi, lựa chọn đề xuất Q1–Q6. | chờ coordinator | Draft |
| v1.0.0 | 2026-12-23 | 15:45 | Claude Code | Bản đầu: audit, giải pháp 5 khu vực, luồng, tương tác, wireframe Stage 1 và câu hỏi cần quyết | chưa review | Draft |
