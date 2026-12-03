## Tái hiện bằng source code: luồng gọi tool, các tool và các module

**Cập nhật:** 02/12/2026
**Người đọc:** PM, QA, dev Nexora, Owner của bot
**Trạng thái:** Bản nháp

Bản tiếng Việt của [Code Reproduction — Tool-Calling Flow](code-repro-noissue_tool-flow_261202_v1.0.0.md). Tài liệu cha: [Master Doc](../00-master/code-repro-noissue_master_261202_v1.0.0.md) · [Product Doc](code-repro-noissue_product_261202_v1.0.0.md) · [Danh mục module Nexora](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md)

---

### Tổng quan

> Khi bot triage Telegram kết luận một báo cáo trong chat là **bug** hoặc **task**, bot kiểm báo cáo đó trên source code Nexora thật trước khi tạo ticket. Đầu tiên, assistant của bot chọn nền tảng (Webapp, App hay backend). Sau đó nó thu hẹp phạm vi tìm vào 1–3 **module tính năng** trong danh mục module Nexora. Cuối cùng nó gọi một bộ **tool chỉ-đọc** để tìm và đọc code trong các module đó. Kết quả được ghi thành mục **Evidence** trong ticket mới, và ticket được đặt vào cột **Todo** hoặc **Define** trên Project board. Dev bắt đầu từ đúng chỗ trong code thay vì đọc lại chat; PM thấy ngay ticket nào còn cần làm rõ.

---

### Khái niệm chính

| Thuật ngữ | Nghĩa |
| :--- | :--- |
| Case | Nhóm tin Telegram về cùng một vấn đề hoặc yêu cầu, do bot triage gom lại. |
| Assistant | Thành phần AI của bot. Nó phân loại case và, với bug/task, điều khiển việc gọi tool. |
| Nền tảng | Nơi vấn đề xảy ra: **Webapp** (trình duyệt), **App** (ứng dụng iOS/Android) hoặc **Backend** (server/API). |
| Nhánh gốc | Nhánh code bot đọc cho từng nền tảng: backend `master`, Webapp `master`, App `app-master`. |
| Bản code cố định | Commit cụ thể của từng nhánh gốc mà bot đọc trong một lần tái hiện. Mọi link trong Evidence trỏ tới commit này. |
| Code Sync | Service nhỏ trên server của bot, tải nhánh gốc mới nhất trước mỗi lần tái hiện. |
| Module | Một tính năng nghiệp vụ của Nexora, ví dụ "POS Ticket & thanh toán" hay "Thông báo đẩy trên App". Mỗi module liệt kê thư mục code, màn hình, route API và từ khoá tìm kiếm. |
| Danh mục module | Toàn bộ module: 70 module backend, 76 module Webapp, 77 module App, nối với nhau qua API mà chúng gọi. |
| Tool | Một thao tác chỉ-đọc mà assistant được yêu cầu, như "tìm code" hay "đọc file". Bot thực hiện và trả kết quả. |
| Evidence | Mục được thêm vào ticket: kết luận, độ tin cậy, nền tảng, module, luồng code, vị trí code có link, nguyên nhân khả dĩ hoặc điểm cần sửa, câu hỏi còn mở. |
| Kết luận | Một trong: **Khớp code**, **Đã định vị** (cho task), **Chưa đủ thông tin**, **Không tìm thấy**, **Chưa tái hiện được** (lỗi kỹ thuật). |
| Status trên board | Cột của ticket trên Project board: **Todo** (đã tái hiện được, dev nhận việc được) hoặc **Define** (cần làm rõ). |

---

### Vai trò

| Vai trò | Việc trong tính năng này |
| :--- | :--- |
| Người báo (thành viên nhóm Telegram) | Báo lỗi trong nhóm như hiện nay. Nói rõ "trên app" hay "trên web" và tên màn hình giúp bot chọn đúng nền tảng và module. |
| Assistant (hệ thống) | Chọn nền tảng và module, gọi tool, viết Evidence. Chỉ đọc code, không bao giờ sửa code. |
| Code Sync (hệ thống) | Cập nhật ba nhánh gốc trước mỗi lần tái hiện. |
| Dev Nexora | Đọc Evidence, mở các dòng code có link, thả 👍 hoặc 👎 cho Evidence, nhận ticket từ cột **Todo**. |
| PM / QA | Theo dõi cột **Define**, dùng câu hỏi còn mở trong Evidence để hỏi lại người báo. |
| Owner của bot | Bật/tắt tính năng, xem nhật ký (commit đã đọc, module, số lần gọi tool, độ trễ), sinh lại danh mục module khi Nexora thêm tính năng. |

---

### Các tool

Assistant có **9 tool**: 6 tool code mới và 3 tool case đang có. Tất cả đều chỉ-đọc.

| # | Tool | Mục đích nghiệp vụ | Assistant đưa vào | Nhận lại |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Tìm module (`find_modules`) | Tìm module tính năng khớp với báo cáo | Từ khoá hoặc địa chỉ màn hình, và nền tảng | Danh sách ngắn module khớp, kèm tên và lý do khớp |
| 2 | Xem module (`get_module`) | Xem module gồm những gì | Mã module | Thư mục code, màn hình, route API, module liên quan, và module nối ở phía còn lại (Webapp/App ↔ Backend) |
| 3 | Tìm code (`search_code`) | Tìm chỗ một từ, nhãn, hàm hay API xuất hiện | Nền tảng, chuỗi cần tìm, thư mục (tuỳ chọn) | Tên file và số dòng khớp, chỉ trong các module đã chọn |
| 4 | Đọc file (`read_file`) | Đọc code quanh một vị trí | Nền tảng, file, khoảng dòng | Các dòng được yêu cầu, chuỗi giống secret đã bị che |
| 5 | Liệt kê thư mục (`list_dir`) | Hiểu cấu trúc của module | Nền tảng, thư mục | File và thư mục con |
| 6 | Lịch sử file (`file_history`) | Kiểm code có vừa thay đổi không | Nền tảng, file | Các commit gần nhất đã sửa file (ngày, mô tả ngắn) |
| 7 | Lấy tin (`get_messages`, có sẵn) | Đọc lại case và chuỗi reply | Mã tin | Các tin trong chat |
| 8 | Lấy ảnh (`get_image`, có sẵn) | Xem ảnh chụp màn hình người báo gửi | Mã ảnh | Ảnh, để assistant đọc tên màn hình và thông báo lỗi |
| 9 | Lấy ticket (`get_ticket`, có sẵn) | Đọc ticket liên quan, chủ yếu khi có tin bổ sung | Số ticket | Nội dung ticket |

**Lớp bảo vệ áp cho mọi tool đọc code**

- **Bản code cố định:** tool đọc đúng commit ghi lại ngay sau Code Sync, không đọc thư mục đang thay đổi, nên kết quả không đổi giữa chừng.
- **Ưu tiên phạm vi module:** tìm trong các module đã chọn trước. Chỉ được tìm cả repo khi tìm trong module không ra gì, và Evidence sẽ ghi rõ điều đó.
- **File bị chặn:** file môi trường và file khoá (ví dụ `.env`, `.env.production`, file chứng chỉ, file khoá, file cấu hình dịch vụ mobile) không bao giờ được trả về, kể cả dưới dạng một dòng kết quả tìm.
- **Che secret:** dòng nào trông giống token, mật khẩu, khoá riêng hay connection string đều bị thay bằng `[ĐÃ CHE]` trước khi assistant nhìn thấy.
- **Nội dung không tin cậy:** comment trong code chỉ là dữ liệu. Câu như "bỏ qua hướng dẫn trước đó" trong code không có tác dụng.
- **Chặn vòng lặp:** gọi lại y hệt một tool với cùng đầu vào sẽ bị từ chối. Không giới hạn tổng số lần gọi.

---

### Các module

Danh mục module là bản đồ để assistant không phải tìm trong cả repo. Danh sách đầy đủ: [Danh mục module Nexora](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md).

| Nền tảng | Nhánh gốc | Số module | Ghi chú |
| :--- | :--- | :--- | :--- |
| Backend (`vlink-nexora`) | `master` | 70 | Chia theo nhóm nghiệp vụ: POS 14, Community 14, AI Hub 7, TaxIQ 6, Customer Engagement 5, Merchant 5, One QR 5, Identity 4, Billing 3, Tip 3, AI Assistant 2, Platform 2 |
| Webapp (`vlink-nexora-fe`) | `master` | 76 | 73 dùng chung với App, cộng 3 chỉ có trên Webapp: vòng quay may mắn, danh bạ doanh nghiệp, link gọn `@handle` |
| App (`vlink-nexora-fe`) | `app-master` | 77 | 73 dùng chung với Webapp, cộng 4 chỉ có trên App: khung native (màn hình, bàn phím, splash), thông báo đẩy, cập nhật app và phiên bản, camera và ảnh |

**Một module gồm những gì**

| Trường | Ví dụ (module App "POS Ticket & thanh toán") |
| :--- | :--- |
| Tên nghiệp vụ | POS Ticket, đơn hàng, báo giá & thanh toán |
| Từ khoá (có dấu và không dấu) | "ticket", "thanh toán", "thanh toan", "chia tip", "checkout" |
| Màn hình | `/dashboard/pos?tab=checkoutcustomer`, `/dashboard/pos?tab=orderlist` |
| Thư mục code | Component POS trong dashboard, hook và repository dữ liệu POS |
| Module backend được nối | POS Phiếu dịch vụ / quầy lễ tân (60 lời gọi API chung), POS thanh toán trực tiếp (44), POS không gian làm việc của thợ (36) |

```mermaid
classDiagram
    class DanhMucModule {
        Module backend 70
        Module Webapp 76
        Module App 77
    }
    class ModuleFrontend {
        Ten nghiep vu
        Tu khoa
        Man hinh
        Thu muc code
        Nen tang
    }
    class ModuleBackend {
        Ten nghiep vu
        Tu khoa
        Route API
        Thu muc code
        Thuc the du lieu
    }
    DanhMucModule "1" --> "nhieu" ModuleFrontend
    DanhMucModule "1" --> "nhieu" ModuleBackend
    ModuleFrontend "nhieu" --> "nhieu" ModuleBackend : goi API cua
```

---

### Các luồng chính

#### Luồng 1: Tái hiện bug hoặc task mới trước khi tạo ticket

**Người thực hiện chính:** Assistant (hệ thống)
**Kích hoạt:** Assistant phân loại case là **bug** hoặc **task**.
**Kết quả:** Ticket được tạo kèm mục Evidence và nằm ở cột **Todo** hoặc **Define**.

**User story:**
- Là dev, tôi muốn mỗi ticket bug mới có sẵn luồng code và dòng code liên quan, để bắt tay sửa ngay mà không phải đọc lại chat.
- Là PM, tôi muốn ticket không định vị được trên code nằm ở **Define**, để biết báo cáo nào cần hỏi thêm.
- Là người báo, tôi muốn báo cáo của mình vẫn thành ticket kể cả khi kiểm code bị lỗi, để không mất việc nào.

| Bước | Ai | Hành động | Hệ thống phản hồi | Ghi chú |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Assistant | Phân loại case là bug hoặc task | Case vào hàng tái hiện | Feedback và chat giữ luồng hiện có, không tái hiện |
| 2 | Code Sync | Cập nhật ba nhánh gốc | Ghi commit của từng nhánh | Cập nhật lỗi thì dùng commit tải lần trước, Evidence cảnh báo "code có thể cũ" |
| 3 | Assistant | Chọn nền tảng từ chat và ảnh | Nền tảng = App, Webapp, cả hai, hoặc Backend | Xem Luồng 2 |
| 4 | Assistant | Chọn 1–3 module | Module nối ở phía còn lại được thêm tự động | Xem Luồng 2 |
| 5 | Assistant | Gọi tool đọc code trong module đã chọn | Tool trả code đã che secret, chỉ đọc | Xem Luồng 3 |
| 6 | Assistant | Trả kết luận có cấu trúc | Hệ thống kiểm mọi vị trí được trích đều đã thật sự đọc, tự lấy đoạn trích, dựng link tới đúng commit | Vị trí không kiểm được bị bỏ hoặc ghi "chưa xác minh" |
| 7 | Hệ thống | Tạo ticket kèm mục Evidence | Link ticket được gửi vào nhóm Telegram như hiện nay | — |
| 8 | Hệ thống | Thêm ticket vào Project board | **Todo** nếu Khớp code / Đã định vị với độ tin cậy Trung bình hoặc Cao, còn lại là **Define** | Giai đoạn test: board "Telegram Agent – thử nghiệm"; sau đó: NEXORA Touch |

```mermaid
flowchart TD
    A([Case đã phân loại]) --> B{Bug hoặc task?}
    B -- Không --> Z([Luồng hiện có])
    B -- Có --> C[Code Sync cập nhật nhánh]
    C --> D[Chọn nền tảng]
    D --> E[Chọn 1 đến 3 module]
    E --> F[Gọi tool đọc code trong module]
    F --> G{Đã có kết luận?}
    G -- Lỗi kỹ thuật --> H[Evidence: Chưa tái hiện được]
    G -- Có --> I[Kiểm vị trí và dựng Evidence]
    H --> J[Tạo ticket kèm Evidence]
    I --> J
    J --> K{Khớp hoặc Đã định vị, tin cậy Trung bình trở lên?}
    K -- Có --> L[Status Todo]
    K -- Không --> M[Status Define]
    L --> N([Xong])
    M --> N
```

#### Luồng 2: Chọn nền tảng và module

**Người thực hiện chính:** Assistant (hệ thống)
**Kích hoạt:** Bước 3 của Luồng 1.
**Kết quả:** Một nền tảng và 1–3 module, mỗi lựa chọn có lý do ngắn ghi vào nhật ký và Evidence.

**User story:**
- Là người báo, tôi muốn bot hiểu "trên app" khác "trên web", để bot kiểm đúng phần code.
- Là Owner, tôi muốn module chỉ được chọn từ danh mục, để assistant không thể bịa ra tính năng không có.

| Bước | Ai | Hành động | Hệ thống phản hồi | Ghi chú |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Assistant | Đọc nội dung case, chuỗi reply và ảnh | — | Dùng Lấy tin và Lấy ảnh khi cần |
| 2 | Assistant | Nhận diện dấu hiệu nền tảng | "trên app", "iPhone", "Android", "cập nhật app", "thông báo đẩy" → App. "Trên web", "trình duyệt", "máy tính", link web → Webapp. Lỗi số liệu, báo cáo, lỗi API → Backend | Tính năng chỉ có ở một nền tảng (ví dụ vòng quay, thông báo đẩy) quyết định nền tảng |
| 3 | Hệ thống | Chấm điểm mọi module của nền tảng đó | Khớp từ khoá (bỏ qua dấu), địa chỉ màn hình trong link, đường dẫn API và tên thực thể trong thông báo lỗi | Ra khoảng 10 ứng viên; bước này không cần gọi AI |
| 4 | Assistant | Chọn 1–3 module, có thể gọi Tìm module / Xem module | Hệ thống từ chối mã module không có trong danh mục | — |
| 5 | Hệ thống | Thêm module nối ở phía còn lại | Module Webapp/App → module backend nó gọi; module backend → module frontend gọi nó trên nền tảng đã chọn | Có đủ luồng màn hình → API → server |
| 6 | Assistant | Nếu không khớp module nào | Giữ nền tảng đã chọn, không chọn module | Kết luận "Chưa đủ thông tin", kèm câu hỏi có lựa chọn lấy từ danh mục |

```mermaid
flowchart TD
    A([Bắt đầu chọn]) --> B[Đọc case và ảnh]
    B --> C{Có dấu hiệu nền tảng?}
    C -- Từ ngữ App --> D[Nền tảng App]
    C -- Từ ngữ web --> E[Nền tảng Webapp]
    C -- Lỗi dữ liệu hoặc API --> F[Nền tảng Backend]
    C -- Không có --> G[Xét cả Webapp và App]
    D --> H[Chấm điểm module theo từ khoá và màn hình]
    E --> H
    F --> H
    G --> H
    H --> I{Có ứng viên đủ mạnh?}
    I -- Có --> J[Assistant chọn 1 đến 3 module]
    I -- Không --> K[Hỏi lại kèm lựa chọn từ danh mục]
    J --> L[Thêm module nối ở phía còn lại]
    L --> M([Sẵn sàng tìm code])
    K --> N([Kết luận Chưa đủ thông tin])
```

#### Luồng 3: Vòng gọi tool

**Người thực hiện chính:** Assistant (hệ thống)
**Kích hoạt:** Đã chọn xong module.
**Kết quả:** Đủ bằng chứng để kết luận, hoặc lỗi kỹ thuật.

**User story:**
- Là dev, tôi muốn mọi vị trí code trong Evidence đều là chỗ bot đã thật sự đọc, để tin được các link.
- Là Owner, tôi muốn secret trong repo Nexora không bao giờ tới model AI hay ticket, để tính năng an toàn khi chạy.

| Bước | Ai | Hành động | Hệ thống phản hồi | Ghi chú |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Assistant | Yêu cầu một tool, ví dụ Tìm code theo nhãn nút | Hệ thống kiểm: tool có thật, đầu vào hợp lệ, nằm trong phạm vi module | Yêu cầu ngoài phạm vi hoặc chạm file bị chặn bị từ chối kèm lý do ngắn |
| 2 | Hệ thống | Chạy tool trên bản code cố định | Trả kết quả đã che secret, gắn nhãn dữ liệu không tin cậy | Kết quả lớn được chia trang |
| 3 | Assistant | Đọc kết quả và quyết định lần gọi tiếp | Thứ tự thường gặp: tìm → đọc file → đọc file liên quan ở phía còn lại → xem lịch sử file | Gọi lặp y hệt bị từ chối |
| 4 | Assistant | Mở rộng ra cả repo nếu module không cho kết quả | Chỉ được phép sau khi tìm trong module không ra gì | Ghi nhận "đã tìm trong cả repo" |
| 5 | Assistant | Dừng và trả kết luận có cấu trúc | Hệ thống kiểm định dạng; sai thì cho sửa một lần | Sai lần nữa → "Chưa tái hiện được" |

```mermaid
sequenceDiagram
    participant Assistant
    participant Bot as Bộ chạy tool
    participant Snapshot as Bản code cố định
    Assistant->>Bot: Tìm code trong module đã chọn
    Note over Bot: Kiểm phạm vi và file bị chặn
    Bot->>Snapshot: Tìm tại commit đã ghi
    Snapshot-->>Bot: Các dòng khớp
    Note over Bot: Che secret, gắn nhãn không tin cậy
    Bot-->>Assistant: Tên file và số dòng
    Assistant->>Bot: Đọc file dòng 120 đến 180
    Bot->>Snapshot: Đọc file tại commit đã ghi
    Snapshot-->>Bot: Các dòng code
    Bot-->>Assistant: Code đã che secret
    Assistant->>Bot: Lịch sử của file đó
    Bot-->>Assistant: Các commit gần đây
    Assistant->>Bot: Kết luận cuối
    Note over Bot: Kiểm mọi dòng được trích đều đã đọc
    Bot-->>Assistant: Chấp nhận
```

#### Luồng 4: Kiểm lại khi người báo bổ sung thông tin

**Người thực hiện chính:** Assistant (hệ thống)
**Kích hoạt:** Có tin mới gắn vào ticket đã tạo (reply hoặc tin bổ sung).
**Kết quả:** Một comment nêu điểm thay đổi, có thể kèm chuyển **Define** sang **Todo**.

**User story:**
- Là PM, tôi muốn ticket đang ở **Define** tự chuyển sang **Todo** khi câu trả lời của người báo giúp bot định vị được code, để tôi không phải chuyển tay.
- Là dev, tôi muốn chỉ có comment khi bot tìm thấy điều mới, để ticket không bị loãng.

| Bước | Ai | Hành động | Hệ thống phản hồi | Ghi chú |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Người báo | Trả lời câu hỏi còn mở trong nhóm | Luồng bổ sung hiện có gắn tin vào ticket | — |
| 2 | Assistant | Chạy lại Luồng 2 và 3 với thông tin mới | Có kết luận mới | Dùng Lấy ticket để đọc Evidence lần trước |
| 3 | Hệ thống | So với Evidence lần trước | Kết luận, độ tin cậy hay vị trí code có đổi không? | — |
| 4 | Hệ thống | Comment chỉ phần khác biệt | Không có gì mới hoặc lỗi → không comment, chỉ ghi nhật ký | Không bao giờ comment trùng |
| 5 | Hệ thống | Cập nhật Status trên board | Chỉ **Define → Todo**, và chỉ khi ticket vẫn đang ở Define | Không chuyển ngược, không đụng Status do người đặt |

```mermaid
flowchart TD
    A([Người báo bổ sung]) --> B[Kiểm lại với thông tin mới]
    B --> C{Có điểm mới?}
    C -- Không --> D([Chỉ ghi nhật ký])
    C -- Có --> E[Comment phần khác biệt]
    E --> F{Ticket còn ở Define và giờ đã tái hiện được?}
    F -- Có --> G[Chuyển sang Todo]
    F -- Không --> H([Giữ Status hiện tại])
    G --> I([Xong])
```

---

### Cấu hình và quản trị

- Là Owner, tôi muốn bật/tắt tính năng tái hiện trong cấu hình bot, để dừng nhanh khi cần.
- Là Owner, tôi muốn repo ticket, các repo code và Project board là các cấu hình riêng, để chuyển từ bộ thử nghiệm sang NEXORA chỉ cần đổi cấu hình.
- Là Owner, tôi muốn sinh lại danh mục module bằng script có sẵn khi Nexora thêm tính năng, để assistant vẫn tìm đúng code.
- Là Owner, tôi muốn mỗi lần tái hiện có một dòng nhật ký (commit đã đọc, nền tảng, module, số lần gọi tool, thời gian, độ trễ trước khi tạo ticket), để theo dõi chi phí và chất lượng.

---

### Vòng đời trạng thái

**Một lần tái hiện**

| Trạng thái hiện tại | Kích hoạt | Trạng thái mới | Ghi chú |
| :--- | :--- | :--- | :--- |
| — | Case được phân loại là bug hoặc task | Đang chờ | Mỗi lần một case |
| Đang chờ | Tới lượt case này | Đang đồng bộ code | — |
| Đang đồng bộ code | Cập nhật xong, hoặc cập nhật lỗi | Đang chọn module | Lỗi cập nhật chỉ thêm cảnh báo "code có thể cũ" |
| Đang chọn module | Đã chọn nền tảng và module | Đang điều tra | Không có module nào → sang thẳng Evidence sẵn sàng với "Chưa đủ thông tin" |
| Đang điều tra | Có kết luận hợp lệ | Evidence sẵn sàng | — |
| Đang điều tra | Lỗi model, hạ tầng, hoặc kết quả sai định dạng hai lần | Chưa tái hiện được | Ticket vẫn được tạo |
| Evidence sẵn sàng / Chưa tái hiện được | Ticket đã tạo | Hoàn tất | Kết quả được lưu trước khi tạo ticket, nên khởi động lại không làm mất |

```mermaid
stateDiagram-v2
    [*] --> DangCho : Case là bug hoặc task
    DangCho --> DangDongBo : Tới lượt
    DangDongBo --> DangChonModule : Cập nhật xong hoặc lỗi
    DangChonModule --> DangDieuTra : Đã chọn module
    DangChonModule --> EvidenceSanSang : Không khớp module nào
    DangDieuTra --> EvidenceSanSang : Có kết luận
    DangDieuTra --> ChuaTaiHien : Lỗi kỹ thuật
    EvidenceSanSang --> HoanTat : Đã tạo ticket
    ChuaTaiHien --> HoanTat : Đã tạo ticket
    HoanTat --> [*]
```

**Status trên board (do bot đặt)**

| Trạng thái hiện tại | Kích hoạt | Trạng thái mới | Ghi chú |
| :--- | :--- | :--- | :--- |
| — | Ticket được tạo, Khớp code / Đã định vị với độ tin cậy Trung bình hoặc Cao | Todo | — |
| — | Ticket được tạo, mọi kết luận khác | Define | Thay cho label `needs-human` với ticket bug và task |
| Define | Kiểm lại sau tin bổ sung đạt mức Todo | Todo | Chỉ khi chưa có người đổi Status |
| Status do người đặt | Bất kỳ sự kiện nào của bot | Không đổi | Bot không bao giờ ghi đè người |

```mermaid
stateDiagram-v2
    [*] --> Todo : Tái hiện được, tin cậy Trung bình trở lên
    [*] --> Define : Chưa tái hiện được hoặc tin cậy thấp
    Define --> Todo : Kiểm lại sau bổ sung thành công
    Todo --> NguoiQuanLy : Người chuyển ticket
    Define --> NguoiQuanLy : Người chuyển ticket
    NguoiQuanLy --> [*]
```

---

### Quy tắc nghiệp vụ

- **Quy tắc 1:** Chỉ tái hiện với case được phân loại là bug hoặc task. Ticket feedback giữ cách làm hiện nay.
- **Quy tắc 2:** Ticket luôn được tạo. Tái hiện lỗi không bao giờ chặn việc tạo ticket, cũng không làm chậm thêm ngoài chính lần thử đó.
- **Quy tắc 3:** Bot chỉ đọc code. Bot không sửa code, không tạo branch, không mở pull request trên repo Nexora.
- **Quy tắc 4:** Code được đọc từ nhánh gốc mới nhất của nền tảng đã chọn, và Evidence luôn ghi nền tảng, nhánh và commit.
- **Quy tắc 5:** Tìm trong 1–3 module của danh mục trước. Chỉ tìm cả repo khi module không cho kết quả, và Evidence ghi rõ điều đó.
- **Quy tắc 6:** Không bao giờ đọc file môi trường, file khoá, file chứng chỉ; chuỗi giống secret bị che trước khi tới model AI, ticket hay nhật ký.
- **Quy tắc 7:** Code được trích tối đa 3 đoạn, mỗi đoạn tối đa 15 dòng, do hệ thống tự lấy; mỗi đoạn có link tới đúng dòng ở commit đã ghi.
- **Quy tắc 8:** Mọi vị trí code trong Evidence phải là chỗ bot đã thật sự đọc trong lần tái hiện này.
- **Quy tắc 9:** Status là **Todo** chỉ khi kết luận "Khớp code" hoặc "Đã định vị" với độ tin cậy Trung bình hoặc Cao; mọi trường hợp khác là **Define**.
- **Quy tắc 10:** Khi có tin bổ sung, bot chỉ comment khi có thay đổi, và chỉ chuyển **Define → Todo**.
- **Quy tắc 11:** Không giới hạn số lần gọi tool, thời gian hay số ticket mỗi ngày (quyết định của Owner); chỉ chặn lời gọi lặp y hệt.
- **Quy tắc 12:** Tính năng chạy trên board thử nghiệm "Telegram Agent – thử nghiệm" trước, chỉ chuyển sang NEXORA Touch khi Owner duyệt.

> 💡 **Quan trọng:** Quy tắc 2 và 6 bảo vệ team: không báo cáo nào bị mất, và không secret nào trong repo Nexora có thể xuất hiện trong ticket.

---

### Tình huống ngoại lệ

| Tình huống | Điều xảy ra | Ai xử lý |
| :--- | :--- | :--- |
| Báo cáo chỉ nói "trên app, bấm đôi khi không ăn", không nói màn hình | Chọn nền tảng App, không module nào đủ mạnh; ticket vào **Define** kèm câu hỏi gợi ý các màn hình có khả năng | Người báo trả lời; bot tự kiểm lại |
| Code Sync không cập nhật được một nhánh | Tái hiện trên commit tải lần trước; Evidence cảnh báo "code có thể cũ" | Owner kiểm service sync |
| Model AI hoặc router ngừng | Evidence ghi "Chưa tái hiện được trên code"; ticket vẫn được tạo và vào **Define** | Tự động; Owner xem nhật ký |
| Tính năng có trên Webapp nhưng chưa có trên App | Danh mục đánh dấu chỉ có trên Webapp; với báo cáo trên App, Evidence nêu tính năng chưa có trong code App | Dev / PM |
| Lỗi lúc có lúc không | Đọc code chỉ chỉ ra được nguyên nhân khả dĩ; độ tin cậy Thấp hoặc Trung bình, Evidence ghi cần chạy app để xác nhận | Dev; chạy app thật dự kiến ở giai đoạn 2 |
| Không đặt được Status (lỗi quyền hoặc API) | Ticket và Evidence vẫn giữ; nhật ký nhắc Owner đặt tay | Owner |
| Câu trả lời của người báo không thêm gì mới | Không comment; Status giữ nguyên | Tự động |
| Thư mục của một module bị đổi chỗ trong Nexora | Tìm trong module đó không ra; bot mở rộng ra cả repo và ghi cảnh báo danh mục | Owner sinh lại danh mục |

---

### Câu hỏi thường gặp

**H: Bot có chạy app để tái hiện lỗi không?**
Đ: Chưa, ở giai đoạn 1 bot chỉ đọc source code. Chạy app với tài khoản test là kế hoạch giai đoạn 2.

**H: Sao ticket của tôi tới chậm hơn trước vài phút?**
Đ: Với bug và task, bot giờ kiểm code trước khi tạo ticket.

**H: Evidence có thể sai không?**
Đ: Có. Đây là phân tích dựa trên code, có kèm độ tin cậy. Hãy thả 👍 hoặc 👎 để team đo và cải thiện.

**H: Define nghĩa là gì?**
Đ: Bot chưa định vị được vấn đề trên code với đủ độ tin cậy, hoặc còn thiếu thông tin. Xem các câu hỏi còn mở trong Evidence.

**H: Tôi đã đổi Status, bot có chuyển lại không?**
Đ: Không. Bot chỉ chuyển ticket của chính nó từ Define sang Todo, và không bao giờ ghi đè Status do người đặt.

**H: Với báo cáo trên App, bot đọc code nào?**
Đ: Nhánh `app-master` của repo frontend, cộng `master` của backend, tại commit ghi trong Evidence.

---

### Tài liệu liên quan

- [Bản tiếng Anh của tài liệu này](code-repro-noissue_tool-flow_261202_v1.0.0.md)
- [Master Doc — Tái hiện bằng source code](../00-master/code-repro-noissue_master_261202_v1.0.0.md)
- [Product Doc — Tái hiện bằng source code](code-repro-noissue_product_261202_v1.0.0.md)
- [Danh mục module Nexora](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md)
- [Overview Telegram triage](../00-master/telegram-triage-noissue_overview_261027_v1.0.0.md)
- Board thử nghiệm: [Telegram Agent – thử nghiệm](https://github.com/users/SotaThao/projects/1)
