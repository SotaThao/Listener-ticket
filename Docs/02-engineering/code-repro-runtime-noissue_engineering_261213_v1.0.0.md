---
type: doc
title: "Engineering GĐ2 · Tích hợp theo phân loại GĐ1"
status: draft
area: platform
owner: AlexChu
created: 2026-12-13
updated: 2026-12-17
version: "1.0.15"
review: workflow_revision
revision_scope: "Một luồng theo ba loại ticket GĐ1 và ngữ cảnh Feature · NO-GO"
approved_baseline: "1.0.0"
approved_on: 2026-12-13
approved_by: AlexChu
---

# Engineering GĐ2 · Tích hợp theo phân loại GĐ1

**noissue · v1.0.15 · 2026-12-17 19:50 ICT · AlexChu · Chưa nghiệm thu luồng chung · NO-GO**

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](code-repro-runtime/plan.md)

Bản thử quy trình dùng chung đối chiếu Listener `526ba7f` trên `gw-01`. Các kết quả thử trước đây giữ nguyên phạm vi đã ghi.

## 1. Phạm vi và căn cứ

**Mọi loại ticket GĐ1 dùng chung một luồng.** Với `READY` và `APPEND` hợp lệ, Assistant có thể tra mã, kiểm giao diện trực tiếp hoặc tra mã rồi kiểm giao diện trong cùng phân hệ. Tối đa hai công cụ cho một phiên bản yêu cầu. Harness kiểm theo loại gốc gồm Bug, Task và Feedback. Đề xuất `/feature` giữ ngữ cảnh tính năng trong Feedback. Chỉ Bug có kết luận tái hiện. [Plan §9](code-repro-runtime/plan.md#bug-e2e).

**Bản 20 đã nối thử trên một DB.** Xem §4.7 để phân biệt bộ thử và cấu hình vận hành.

**Giới hạn của bản 19.** `__main__.py` chỉ nhận `editor_factory` ở nhánh live và từ chối supervisor diễn tập tại đó. Lời gọi mặc định chưa truyền factory. Với đợt đầu, ghép các thành phần tại điểm khởi tạo Pipeline trong môi trường thử, dùng editor giả và mạng loopback. Giữ nguyên kiểm tra live. Cần kiểm riêng điểm khởi chạy trên gói được duyệt, nguồn xác định issue để đối soát sau khi mất phản hồi và khả năng của tài khoản dịch vụ trước khi bật thật. Không dùng biên nhận giả làm bằng chứng phát hành.

| Đã chốt | Thông số Owner duyệt, cần kiểm kỹ thuật | Điều chưa chứng minh |
|---|---|---|
| Owner giữ B, mọi job trên `gw-01`, bỏ upload Release cùng đợt, P3 chung trước go-live | P01–P08, giới hạn lưu ảnh, thời gian chờ và số suất. QA cần kiểm bộ đọc POS và vận hành cần xác nhận quyền tệp | Máy cá nhân tắt, tài khoản sandbox riêng, kết nối thật, lỗi mạng thật, đọc lại ticket và rollback gói pilot |

**Tham chiếu.** Master §10 và Product §9 ghi các quyết định đã duyệt. Plan §7–§10 quy định đường tích hợp và nghiệm thu. Mẫu POS 13 bước nằm ở §2.2 và bản Plan lưu v1.0.20. QA giữ TC-01–33, Tasks §1 ghi thứ tự hiện tại.

```mermaid
flowchart TD
    A["Quyết định GĐ1 và nguồn đã xác minh"] --> B["Listener kiểm loại, chủ đề và phiên bản"]
    B -->|READY hoặc APPEND hợp lệ| C["Assistant chọn công cụ với mã hồ sơ"]
    B -->|Trạng thái khác| R["Xử lý theo GĐ1"]
    B -->|Sai nguồn hoặc đích| X
    C --> Z["Harness kiểm nguồn và lập kế hoạch theo loại"]
    Z --> V{"Harness kiểm phương pháp"}
    V -->|Phân tích| Y["Kiểm đầu ra theo loại và mục tiêu"]
    V -->|Cần UI và được cấp| D["gd2play và gd2store"]
    D -->|Có biên nhận| Y
    D -->|Chưa rõ| X["Giữ để đối soát"]
    V -->|Bị chặn| X
    Y --> F["Listener kiểm phiên bản, quyền và chủ thể ghi duy nhất"]
    F -->|Có tệp| G["Playwright GitHub giữ chỗ và đính tệp"]
    G --> H["Kiểm URL, nội dung và giữ chỗ gửi"]
    F -->|Chỉ chữ được phép| H
    H --> I["Gửi một lần và đọc lại"]
    I -->|Đã khớp| J["Lưu biên nhận rồi xét board"]
    I -->|Chưa rõ| K["Đối soát lần ghi đang giữ"]
    G -->|Mất phản hồi| K
```

## 2. Frontend · từ tin báo đến kịch bản Webapp

Không phát triển component, CSS, icon, bản dịch hay hiệu ứng mới. Bề mặt cho người đọc là Markdown của GitHub và ảnh có mô tả. Dùng vùng thu gọn cho ảnh bổ sung, mô tả được lỗi khi không tải ảnh, giữ đúng thứ tự thao tác trên màn hình hẹp. Kiểm bằng bàn phím ở TC-14. Tên nút, vùng kết quả và tín hiệu trạng thái thuộc đúng locale và SHA của Webapp.

### 2.1 Bàn giao trước, bổ sung nguồn theo nhu cầu

1. Nhận `READY` hoặc `APPEND` hợp lệ từ cả ba loại. Xác minh mã phiên, loại gốc và mục tiêu, giữ ngữ cảnh Feature khi GĐ1 có căn cứ. Không nhận loại từ lời gọi công cụ. Chỉ xét thay đổi có biên nhận khi bổ sung.
2. Bổ sung thông tin nếu có kết quả v1 hoặc cần tra Git, DOCS. Ghim SHA khi đọc mã. Phân biệt không tìm thấy với chức năng chưa tồn tại.
3. Mỗi mục tiêu có phương pháp, kết quả cần trả và phần chưa xác minh. Chỉ biên dịch ca giao diện khi thật sự cần. Tách bằng chứng hiện trạng khỏi kết luận tái hiện bug.
4. Một bên duy nhất giữ quyền ghi theo chủ đề và phiên bản. Khi GĐ1 đã công bố, chỉ xét nội dung mới theo đích và quyền hiện hữu. Không chạy hai đường tạo issue.

**Hợp đồng T3.M đề xuất**

**T4 · Quyết định sau khi tra mã.** Dùng chung mã hồ sơ, loại, phiên bản yêu cầu và giới hạn 300 giây. Worker lưu lựa chọn trước khi thực thi và lưu kết quả tra mã đã xác minh trước khi hỏi tiếp. Nếu đủ căn cứ hoặc không có màn hình được cấp, kết thúc với đánh giá từ mã. Nếu tra mã thiếu chứng cứ, dừng và giữ lý do. Không suy ra kết luận trên giao diện từ mã nguồn.

Khi có màn hình phù hợp, Assistant chọn dừng hoặc gọi `process_case` cho cùng phân hệ và từ khóa. `finish` là quyết định dừng. Hệ thống không cho tra mã lần hai. Sau khi chọn giao diện, Listener kiểm lại quyền rồi dùng luồng chụp và công bố hiện có. Khi phục hồi, đối chiếu phiên bản mã, tài liệu, vị trí trích dẫn và biên nhận. Không cấp lại thời gian hoặc gọi lại bước đã lưu. Chỉ cập nhật phần GĐ2 trên issue gốc một lần cho mỗi phiên bản. Nếu mất phản hồi sau khi lưu, chỉ đọc lại để đối soát.

[Bộ đăng ký](../../listener/src/tg_triage/gd2_assessment.py) sinh schema từ tên, docstring và tham số CaseRef của các hàm được đánh dấu. Listener chỉ chọn hàm theo loại thao tác đã cấp. Đối chiếu biên nhận, phiên bản mã và tài liệu trước khi gọi. Mỗi loại thao tác có đúng một hàm. Worker ràng buộc hai lệnh `code_repro` và `process_case` với cùng mã lượt. Tách `initial` khỏi `followup` để phân biệt chọn lần đầu và quyết định sau tra mã. Ghép với `scenario` hoặc `selection` theo quyền hiện có. Khi đánh giá mã, dùng `assessment` cùng `source` hoặc `comparison`. Nếu hướng dẫn sai mã kiểm tra hoặc thiếu mục, worker dừng trước khi gọi model. Dữ liệu cấu hình thử không tự cấp quyền. Tại `526ba7f`, `scenario_plans` và `render_preview` đã hỗ trợ ba mẫu. Còn phải nối các điểm giới hạn Bug trong tiếp nhận, `gd2_worker`, `bug_planner`, `validate_case` và công bố. Không dùng quyền Bug cho loại khác.

| Chủ thể | Đầu vào và trách nhiệm | Đầu ra |
|---|---|---|
| Listener | Nhận quyết định GĐ1 và giữ thứ tự, loại, đích, nguồn, phiên bản | Kế hoạch có định danh riêng, có thể chưa có v1 |
| Assistant | Xác định nhu cầu và truyền nguyên mã hồ sơ | `code_repro(case_ref)` hoặc `process_case(case_ref)` |
| Harness | Chọn phương pháp, nạp skill, kiểm đầu vào, nguồn, vai, phiên, thao tác và giới hạn | Kế hoạch có mã băm, phân tích theo nguồn hoặc lý do dừng |
| gd2play và gd2store | Nhận lease theo lượt. Kiểm lại quyền từng bước, lưu và đọc lại ảnh đã che | Quan sát, mã bước và biên nhận kiểm hash cùng lượt |
| Harness và Listener | Chấm dữ liệu đã kiểm. So với lần đã công bố. Xét quyền ghi độc lập | Bản xem trước hoặc lý do giữ. Nếu được phép, biên nhận Playwright và xác minh của QA |

Bản 12 dùng một số ca đã biết trên môi trường cách ly. Dùng các ca này cho hồi quy. Kiểm khả năng lập ca bằng TC-21–23 và TC-27–30 trên mã đã khóa.

### 2.2 Mẫu tham chiếu POS để QA đối chiếu

| Bước | Căn cứ kỹ thuật | Điều kiện chấp nhận |
|---|---|---|
| Chọn trang Dịch vụ | [usePosServices](https://github.com/vlink-group/vlink-nexora-fe/blob/49deae65e1a4b7c8d5698a08a8ba6bfe3f9bac8c/src/data/hooks/usePosServices.ts#L17), [view](https://github.com/vlink-group/vlink-nexora-fe/blob/49deae65e1a4b7c8d5698a08a8ba6bfe3f9bac8c/src/components/dashboard/views/pos/PosServicesView.tsx#L318), `pos-services-catalog` | `/dashboard/pos/services` trên đúng origin, phiên mới, vai thực `owner`, đúng cửa hàng. Không suy vai từ chữ merchant |
| Tải danh sách | [repository](https://github.com/vlink-group/vlink-nexora-fe/blob/49deae65e1a4b7c8d5698a08a8ba6bfe3f9bac8c/src/data/repositories/posServices.ts#L69), [controller](https://github.com/vlink-group/vlink-nexora/blob/6145a952df9651c9b8ff11633a601904b0a23423/backend/src/Web/Controllers/Merchant/MerchantServicesController.cs#L85), [query](https://github.com/vlink-group/vlink-nexora/blob/6145a952df9651c9b8ff11633a601904b0a23423/backend/src/Application/Features/Shared/Services/Queries/GetServices/GetServicesQuery.cs#L63), [nhóm](https://github.com/vlink-group/vlink-nexora-fe/blob/49deae65e1a4b7c8d5698a08a8ba6bfe3f9bac8c/src/data/repositories/posCategories.ts#L24) | GET dịch vụ và nhóm thuộc lượt điều hướng này, trạng thái thành công, dữ liệu khớp cửa hàng. Rà riêng tag, tài nguyên và đăng nhập |
| Chuẩn bị | [vùng kết quả](https://github.com/vlink-group/vlink-nexora-fe/blob/49deae65e1a4b7c8d5698a08a8ba6bfe3f9bac8c/src/components/dashboard/views/pos/PosServicesView.tsx#L1138), [locale](https://github.com/vlink-group/vlink-nexora-fe/blob/49deae65e1a4b7c8d5698a08a8ba6bfe3f9bac8c/src/locales/vi.json#L16129) | Dạng thẻ đã chọn, ô tìm rỗng, mọi nhóm, hết tải, không lỗi hoặc thay đổi chưa lưu. Gel Demo và Wax Demo có ID riêng, mỗi thẻ đúng một lần |
| Thực hiện | Bản lưu Plan v1.0.20 §8.1.2, Mode 1 | Chụp trước. Nhập `gel` theo UI. Lọc cục bộ nên không bắt buộc GET mới. Chờ tín hiệu đã áp bộ lọc, kiểm lại giá trị và đúng vùng kết quả, chụp sau |
| Đối chiếu | Đọc toàn bộ thẻ thuộc vùng đang xét | Xác minh trạng thái trước và sau ảnh không đổi. Đọc vị trí thực trong khung nhìn để đánh dấu trên bản sao. Nếu thiếu tín hiệu hoàn tất, dừng |

Mốc tham khảo FE `49deae65e` và BE `6145a952d` trong bản lưu Plan v1.0.20. Mỗi job phải xác minh SHA riêng. SHA của Listener không phải SHA Nexora. Không suy bản đang deploy. T3.P dùng dữ liệu giả và không kiểm quyền vai thật.

**Hợp đồng quan sát của mẫu.** Đọc `query, selected, filter, busy, error, dirty, complete, cards, empty`. Hai lần đọc phải đúng kiểu, `selected=true`, `filter=all`, `busy=false`, `error=false`, `dirty=false`, `complete=true`. Kiểm định danh và số lượng thẻ, thông báo rỗng và phạm vi. Đối chiếu đúng giá trị ô tìm trước và sau. Bộ đọc của thử nghiệm dùng tín hiệu giả. T3.C phải chứng minh tín hiệu thực cùng thao tác, kể cả khi cờ tải đã tắt nhưng DOM cũ còn hiển thị.

| Quan sát đã kiểm | Kết quả của mẫu → kết luận hiển thị |
|---|---|
| Còn Wax Demo, có thể kèm Gel Demo | `REPRODUCED` → Tái hiện được |
| Chỉ còn Gel Demo | `NOT_REPRODUCED` → Không tái hiện được |
| Rỗng có xác nhận, hoàn tất | `EMPTY_ANOMALY` → Không tái hiện được lỗi còn Wax, ghi riêng mất Gel |
| Thiếu đối chứng, sai phiên, thẻ lạ, mâu thuẫn, tải dở, thiếu bước | `BLOCKED` → Không chạy được, lưu bước và lý do. Thiếu Wax trước thao tác dừng tại bước 9 |

`FLOW_VERIFIED` chỉ xác nhận chạy hết bước. Kiểm thêm quan sát cả hai chiều. Khi lỗi, đọc stdout, mã thoát và pha thất bại. Không suy kết quả từ sự vắng mặt của `run.json`. Riêng ca POS thử nghiệm giới hạn đúng mẫu 13 bước, không nhận bước tự do. Phiên bản mẫu dùng trong T3.P có SHA-256 `7fcf87c19e9e7ac10554027fb538113a423a6d75db7423de7ed6e91145ce6e68`.

### 2.3 Đối chiếu source trên gw-01 ngày 13/12

Bản đọc từ ref `origin/master` lưu tại gateway. FE `70f67c2db8047051ad399444f572dc91e58b44bf`, BE `f29011de7c5ef669b2f386b525eafbeb79de8399`. Đã so 8 tệp FE và 3 controller BE với hai mốc trong plan. Cả 11 tệp giữ nguyên nội dung. Không suy từ HEAD thư mục làm việc hoặc bản đang deploy.

| Tín hiệu | Nguồn đã đối chiếu | Quy tắc cho bộ đọc |
|---|---|---|
| Phạm vi | [Màn dịch vụ](https://github.com/vlink-group/vlink-nexora-fe/blob/70f67c2db8047051ad399444f572dc91e58b44bf/src/components/dashboard/views/pos/PosServicesView.tsx#L1460-L1516) | Chỉ đọc tab dịch vụ đang chọn và panel đang hiển thị. Dừng nếu không xác định được tab |
| Chế độ và dữ liệu nháp | PosServicesView.tsx:1088–1117 | Đọc searchbox theo locale, kiểm Dạng thẻ được chọn, nút khả dụng, không có `pos-services-unsaved-hint`. Thiếu cảnh báo chưa chứng minh toàn bộ trạng thái dirty của ứng dụng |
| Phạm vi nhóm | PosServicesView.tsx:286–308, 1118–1135 | Nút Tất cả chỉ có khi nhiều nhóm. Với một nhóm phải chứng minh phạm vi bằng dữ liệu đã tải. Một dịch vụ có thể ở nhiều nhóm. Dừng nếu không xác định được cặp duy nhất |
| Kết quả | [Thẻ dịch vụ](https://github.com/vlink-group/vlink-nexora-fe/blob/70f67c2db8047051ad399444f572dc91e58b44bf/src/components/dashboard/views/pos/PosServicesCardView.tsx#L41-L76) | Kiểm `article[aria-label]` khớp `h3`. Loại selector của trang giả như `#results[data-ready]`, `#view` và `strong` |
| Hoàn tất | PosServicesView.tsx:318–320, 364–373, 558–566, 1138–1158 | Đối chiếu GET trong cùng phiên, trạng thái chờ, alert và status rỗng. Khi nhập chỉ lọc FE. Hai ảnh ổn định không chứng minh phiên hoặc dữ liệu đúng cửa hàng. Bằng chứng thiếu thì dừng |

**Danh sách cần thẩm định cho C3** — Chưa cho phép bất kỳ đích thật nào. Mỗi mục cần origin theo môi trường, phương thức, đường dẫn, tham số, vai, giới hạn, cách che và kiểm chặn trước gửi.

| Phương thức và đường dẫn | FE | BE | Trạng thái |
|---|---|---|---|
| GET `/dashboard/pos/services` | aiAssistant.ts:266 | Trang Webapp | Kiểm redirect, tài nguyên và phiên trước mở |
| GET `/api/v1/merchant/services` | posServices.ts:70 | MerchantServicesController.cs:85–90 | Fixture cũ có mô phỏng |
| GET `/api/v1/merchant/categories` | posCategories.ts:24 | MerchantCategoriesController.cs:24–29 | Không tự mở rộng tham số |
| GET `/api/v1/merchant/pos/tags` | posTags.ts:12 | PosTagsController.cs:9–14 | Hook bổ sung trên màn hình, ngoài ba GET giả |
| POST `/api/v1/authentication/signin` | apiAuthAdapter.ts:430 | ApiControllerBase.cs:7, AuthenticationController.cs:31 | Ngoại lệ xác thực riêng cần duyệt. Không dùng để mở POST nghiệp vụ |

Danh sách trên chưa bao phủ khởi tạo phiên, nguồn ảnh, tài nguyên tĩnh và chính sách đăng nhập của từng môi trường. Cần duyệt trước khi mở đường ra. R3 giữ bộ kit gốc. Bộ kiểm component chỉ dùng trong thư mục QA, chưa nối vào bộ chạy thật.

## 3. Backend · giao diện và dữ liệu

### 3.1 Điểm nối ở SHA nền

| Nơi cần xem | Trách nhiệm dự kiến |
|---|---|
| [code_repro.py](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/code_repro.py#L332), [store](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/code_repro_store.py#L275) | Cả `router` và `app_server` hội tụ sau `validate_result` và xác minh nền tảng, SHA, epoch. Chốt v1 và quyết định trong cùng giao dịch |
| [Store.transaction](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/store.py#L272), [claim](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/code_repro_store.py#L195), `telegram_io.py`, `config.py` | Cấu hình mặc định tắt, một worker Nexora, giao dịch ngắn. Tách lượt gọi model, vòng nhận tin, chạy browser và ghi GitHub |
| [pipeline](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/pipeline.py#L545), [creation](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/rules_creation_flow.py#L366), [publication](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/code_repro_comments.py#L65), [board](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/code_repro_board.py#L31) | Dùng chung điều kiện sẵn sàng cho `_observe_creation_wait`, `_next_creation`, `_next_publication` và `enqueue_promote` |
| [attachments](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/attachments.py#L193), `__main__.py`, `github_issues.py`, `rules_intake.py`, `followups.py` | T4 thay `GhCliUploader` ở tất cả tuyến có tệp, giữ lọc, hạn mức, đích, nguồn và lịch sử |
| [preview](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/rules_creation_flow.py#L327), [plan](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/rules_creation_flow.py#L245), [status_target](https://github.com/SotaThao/Listener-ticket/blob/4c4c33a184e2275898510c642122cf169087b3c3/listener/src/tg_triage/evidence_format.py#L296), `published_evidence.py`, `ticket_templates.py` | Định dạng v2 cho preview và live, đóng gói template, bảo toàn byte lịch sử. Tách luật v1 khỏi v2 |

**API nội bộ dự kiến.** Không mở HTTP công khai. Listener xác thực tiến trình và gắn quyền theo job qua socket nội bộ trên `gw-01`. `run_flow(flow, env, account_role, viewport)` chỉ nhận mẫu đã kiểm, enum môi trường và vai, cấu hình khung nhìn hợp lệ. Trả mã lượt, chặng, bước, phép kiểm, mã lỗi đã lọc, ID ảnh và số đo. `get_screenshot(id)` kiểm quyền truy cập của chính job, nguồn ảnh và hạn lưu, không nhận đường dẫn tùy ý. Lỗi xác thực, hết hạn hoặc sai hash thì từ chối. Không cấp phiên, cookie hoặc đường dẫn máy cho model.


### 3.2 Schema đề xuất và điều kiện ghi

Với cả ba loại, kiểm quyết định trước `record_ready` và `record_append`. Tin bổ sung dùng loại gốc, đúng đích mở và biên nhận. Nếu không có lượt Code Repro trước đó, tra nguồn theo quyền hoặc ghi rõ giới hạn. Không lặp phần đã công bố. Mẫu Task và Feedback chỉ có căn cứ hiện trạng, không có trường `verdict`. Ca nguồn thuần túy không cần ảnh, ca có quan sát bắt buộc xác minh ảnh.

| Bản ghi | Khóa, dữ liệu và bất biến |
|---|---|
| Kế hoạch | Khóa theo chủ đề, quyết định và phiên bản. Lưu intent, nguồn, mục tiêu, bước, trạng thái, hash và người giữ quyền công bố. Tham chiếu `v1_run_id` chỉ khi có |
| `code_repro_runtime` | Chỉ dùng cho lượt UI đủ điều kiện. Một lượt chứa ánh xạ bước sang kịch bản, mục tiêu, hash kế hoạch và epoch. Giữ nguyên ràng buộc v1 của worker hiện tại |
| Chặng và lần thử | Lượt + chặng + lần thử duy nhất, vai, môi trường, viewport, thời gian, mã dừng, quan sát đã lọc. Mỗi lần thử có ID riêng, lưu lần hoàn tất quyết định |
| Manifest ảnh | Lượt + chặng + lần thử + bước + loại ảnh. Lưu máy, digest đầu vào, SHA-256 gốc, bản gửi, vùng đánh dấu, kết quả che, quyền công bố và hạn lưu. Loại trùng trong lần gửi |
| Biên nhận | Giữ chỗ tạo theo intent và nguồn, bổ sung theo repo + issue + loại ghi + mốc APPEND. Ledger tệp lưu phiên bản, nguồn, thứ tự, hash, URL thực, trạng thái. Lần ghi lưu marker, hash nội dung cuối, actor và ID từ xa sau xác minh. Board dùng biên nhận riêng |

**Ví dụ kết quả nội bộ tối thiểu để thảo luận.** Lược các trường về thời gian, mạng và tệp. Kết quả mô phỏng bị chặn ở cổng công bố.

```json
{
  "schema": "code_repro/v2",
  "job_id": "demo-local",
  "v1_run_id": "demo-read",
  "runtime": {
    "batch": "pos-261213-a1",
    "environment": "fixture",
    "template": "pos-services-catalog",
    "observation": "EMPTY_ANOMALY",
    "verdict": "NOT_REPRODUCED",
    "reason": "Wax Demo đã ẩn, Gel Demo cũng biến mất"
  },
  "publication": { "eligible": false, "reason": "fixture" }
}
```

**Vòng đời và điểm phục hồi**

1. Tạo hoặc cập nhật kế hoạch bằng giao dịch có kiểm phiên bản. Khi có kết quả v1, gắn đúng quyết định và tối đa một hàng runtime theo quy tắc cũ. Kế hoạch thuần văn bản không tạo hàng runtime.
2. Giành khóa ghi SQLite rồi đọc đồng hồ ngay trước cập nhật có điều kiện. Nếu phải chờ khóa hoặc lặp lại giao dịch, lấy lại thời gian. Không dùng mốc đọc trước khóa để cấp suất. Nhận ca đủ điều kiện cũ nhất, sắp theo thời điểm rồi ID. Trong một giao dịch kiểm trạng thái chờ, `now < queue_deadline`, còn suất và quyền dùng tài khoản. Sweep chỉ chốt hàng chờ khi `now >= queue_deadline`. Dùng cập nhật có điều kiện và kiểm đúng một hàng đổi. Không giữ giao dịch SQLite, khóa Pipeline hoặc suất model khi chờ browser.
3. Một suất Nexora và một suất GitHub độc lập. Chờ cấp suất tối đa 15 phút. Quá hạn thì ghi `hold` và giải phóng suất. Giữ nguyên issue và APPEND của GĐ1. Khi chưa rõ tác động, chỉ đối soát. Thời gian chờ tách khỏi thời gian chạy.
4. Khi đã cấp suất, tính hạn tuyệt đối 5 phút gồm mọi chặng, tối đa hai lần thử lại cho lỗi nhất thời theo P01–P03. Lưu mốc UTC qua restart. Chỉ nhận lại khi chứng minh worker cũ đã dừng và lần trước an toàn để lặp. Kiểm epoch, ID, trạng thái và hạn khi nhận kết quả. Từ chối trả muộn, chốt lý do hết giờ nếu chưa đủ căn cứ. Đọc lại nội dung đã lưu khi chỉ còn chờ ghi.
5. Xác minh hash và tệp đã lưu bền trước khi ghi kết quả cuối. Thu hồi tệp tạm chưa gắn sau khi đối chiếu. Chỉ mở tính delta, chờ ghi, cập nhật mục được quản lý và xét board khi có quyết định hợp lệ. Không áp thời gian chờ GitHub vào 5 phút chạy Nexora. Giữ thứ tự cùng issue đến lúc xác minh hoặc dừng hợp lệ.

## 4. Công bố qua editor và đối soát

```mermaid
sequenceDiagram
    participant L as Listener
    participant S as SQLite
    participant P as Playwright GitHub
    participant G as Editor GitHub
    L->>S: Đọc kết quả cuối và manifest đúng lượt
    L->>L: Kiểm quyền và phiên bản, mở Edit trên issue GĐ1 đã xác minh
    loop Từng tệp đã duyệt
        L->>S: Giữ chỗ trước khi chọn tệp
        L->>P: Đính tệp đúng hash trong editor
        P->>G: Chọn tệp bằng giao diện
        G-->>P: Chèn Markdown khi xong
        P-->>L: Trả URL và vị trí
        L->>S: Lưu URL đã kiểm với đúng nguồn
    end
    L->>L: Ghép kết quả theo loại và URL nếu có, so lại nội dung và đích
    L->>S: Giữ chỗ lần gửi và hash cuối
    L->>P: Gửi một lần
    P->>G: Lưu phần thay đổi trên cùng issue
    alt Tìm được bài khớp sau khi đọc lại
        G-->>L: ID, actor, marker và nội dung
        L->>S: Chốt biên nhận và ghi trạng thái ảnh riêng
    else Thiếu căn cứ sau khi gửi
        L->>S: Giữ ambiguous và đối soát đúng bước
    end
```

Sơ đồ mô tả lần gửi thành công và trạng thái khi mất phản hồi. Nếu mất phản hồi **ngay khi chọn tệp**, dừng tại tệp đó, không đi tới bước gửi. Không chạy lại Playwright Nexora để dựng lại kết luận. Listener lập văn bản từ dữ liệu đã kiểm và URL đã xác minh.

| Mốc | Điều kiện và phục hồi |
|---|---|
| Trước tệp | Tách cờ chạy Nexora và chính sách tệp. Kiểm actor, ID repo, visibility, issue gốc còn mở, mẫu và phần được phép sửa, chính sách công bố, quota, hạn và SHA. Chọn tệp đã có thể ghi ra ngoài. Dry-run không mở đường ghi |
| Đã chọn | Dùng `setInputFiles` hoặc `filechooser` của editor. Kiểm URL thật do GitHub chèn, thứ tự, quyền xem, loại và hash theo bản gửi. Thiếu phản hồi → `ambiguous`, tìm biên nhận. Chỉ tái sử dụng URL đã khớp. Không chọn lại khi chưa rõ |
| Tệp bị chặn chắc chắn | Tệp bắt buộc → dừng, giữ ca. Tệp tùy chọn → nêu lý do, giữ các URL đã kiểm nếu chính sách cho phép. Chỉ dùng đường chữ khi chắc chắn chưa gửi và được phép. Không gọi endpoint upload ẩn hoặc Release |
| Trước gửi | Chung bộ định dạng preview/live, có mã nguồn và marker Evidence thích hợp. Đo lại `evidence_max_bytes` tối đa 16 KiB UTF-8 và toàn body tối đa 65.536 ký tự sau thay link. Rút gọn theo TG-34. Kiểm lại actor, đích, nhãn, nguồn, khóa và nội dung editor. Chặn cả lần bấm và yêu cầu gửi trùng |
| Sau gửi | Đọc theo repo, loại ghi, tác giả, marker và hash. Khớp đúng một kết quả mới chốt. Mất phản hồi, trùng hoặc lệch thì giữ chỗ theo TG-24/TG-27, không tự gửi lại. Có bài đúng nhưng ảnh hỏng thì ghi lỗi ảnh riêng, không tạo bài khác |
| APPEND và board | Giữ APPEND của GĐ1. Khi nội dung có thay đổi, cập nhật đúng phần theo loại trên cùng issue mở, giữ mốc cũ nếu chưa xác minh. Chỉ Bug mới xét nâng Define do bot đặt → Todo sau khi xác minh bằng chứng và đọc lại board. Giữ thay đổi của người dùng |
| Lịch sử | Giữ URL Release cũ, đọc v1 và v2 khi phục hồi, refresh, reformat, preflight. Dừng nếu lệch byte hoặc SHA. Đối soát hết lần giữ chỗ cũ trước chuyển đổi. Sau chuyển đổi số lần tạo hay upload Release từ Listener bằng 0 |

Luật v2 cho ca đã chạy theo Master §10. Tái hiện được → Todo. Không tái hiện được → Define. Không chạy được → Define trừ logic có căn cứ xử lý hoặc phép lọc đã kiểm và kết luận Khớp hay Đã định vị có độ tin cậy từ Trung bình. Không suy loại lỗi chỉ từ tên file hoặc model. Giữ `status_target` của GĐ1 cho luồng v1.


### 4.1 T4.A · phạm vi thử trên gw-01

Bản cách ly cung cấp `editor_receipts.Ledger`. Chỉ khởi tạo khi host gọi tường minh. `editor_jobs` lưu kế hoạch theo fingerprint, thứ tự, đích, hạn, phiên nhận việc và trạng thái từng tệp. `editor_links` ràng buộc URL đã kiểm với đúng yêu cầu. Giữ chỗ trước khi chọn tệp và trước khi gửi. Kiểm chéo trạng thái trong giao dịch ngắn. Phiên xác minh riêng kiểm nội dung, tác giả, số issue hoặc comment. Ghi kết quả hiển thị độc lập.

Host chịu trách nhiệm cấp quyền, cung cấp hạn mức còn lại và xác nhận tiến trình cũ đã dừng. Hợp đồng không tự cấp quyền từ bản xem trước. T4.B phải nối cổng phát hành, nhãn, giảm kích thước, quyền theo tuyến, quota dùng chung, tách khóa Pipeline, xử lý đích chờ quá hạn, đối soát biên nhận cũ và chuyển mọi điểm gọi. Cần đo chi phí kiểm toàn sổ khi tăng số bản ghi trước vận hành. [Kết quả thử](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/evidence/matrix.json).

### 4.2 T4.UI · mô hình đọc trên bản cách ly

Mở rộng chi tiết lượt hiện có. Đọc snapshot nhất quán qua lớp Admin, dùng `classification_runs` cùng tham chiếu nguồn, cuộc gọi model và công cụ. Từ tham chiếu quyết định đã lưu, đi tới đúng chủ đề, phiên bản kế hoạch, thao tác và biên nhận ghi. T4.B phải giữ ánh xạ bền vững từ quyết định đến intent và mã lần gửi. Thiếu khóa hoặc nhiều kết quả thì tạm ẩn liên kết và nêu lý do. Chỉ dùng danh sách trường cho phép, phân trang có thứ tự ổn định và giữ tương thích DB cũ. API không tạo bảng, không nhận URL, đường dẫn tệp hoặc lệnh để thực thi. Xem [kế hoạch Admin](code-repro-runtime/plan.md#admin-history).

### 4.3 Bản thử T4.B và T4.UI ngày 15/12

- Listener giữ quyết định GĐ1 và kiểm trước mỗi lần ghi. Tệp đi qua `AttachmentProcessor`, `EditorHost`, sổ SQLite và `listener/editor/editor.mjs`. Khóa ghi SQLite chỉ giữ qua bước chuyển trạng thái. Lúc đợi browser, Listener nhả khóa Pipeline. Ảnh chuẩn bị được tách theo luồng. Một suất ghi cho mỗi kho.
- Xác minh ID repo, tác giả, quyền, nhãn và đích hiện tại. Tệp có SHA-256 riêng. Khi mất phiên trước khi gửi, chỉ nạp lại URL đã có biên nhận sau khi kiểm bytes. Tác động chưa rõ thì dừng. Phục hồi dùng phiên QA chỉ đọc và đúng bản nháp khi cập nhật. Không tạo hoặc tải Release. Giữ khả năng đọc biên nhận cũ.
- `evidence_v2.trial` lấy lại quyết định đã chấm và hai ảnh đã xác minh của T3.C. Kiểm lại checkpoint trước mỗi thao tác. Phép so sánh loại thay đổi thuần thời gian, tên ảnh và SHA. Chỉ bật cho host mô phỏng. Giữ chặn công bố và đổi board từ dữ liệu thử. Bộ kiểm v1 và kiểm trạng thái board có sẵn vẫn chạy.
- `admin_journey.journey` mở rộng bản đọc chi tiết của `/api/runs/{id}` và `/api/rounds/{id}`. Kiểm fingerprint lượt, tham chiếu tin, chuỗi quyết định và chứng cứ APPEND. Tra cứu biên nhận theo phiên bản hoặc mã sự kiện. Tệp hiển thị trạng thái, số ticket chỉ hiển thị sau khi đối chiếu được. Giới hạn lịch sử ở 16 phiên bản và 8 sự kiện công bố hiển thị mỗi phiên bản. Thiếu khóa thì không ghép theo thời gian.
- Đóng gói supervisor thật, xác nhận quyền tác vụ, xung đột chỉnh sửa, retry theo hạn mức, phục hồi sau khi dừng tiến trình, trạng thái board và ảnh hết hạn vẫn thuộc nghiệm thu trước vận hành. API ghi thật mặc định đóng. Không dùng bản thử làm bằng chứng GO.

### 4.4 Điều kiện trước T5 trên bản 18

- `Ledger.preflight` trừ các lượt đã giữ chỗ và ưu tiên tệp bắt buộc trước khi mở editor. Kiểm lại trong transaction của từng tệp. Giữ mã lý do nếu tệp tùy chọn vượt hạn mức. Chỉ cho phép gửi bản chữ khi có quyền riêng.
- `check_followup` xác minh lại trạng thái giữ chỗ, payload, nguồn, episode, đích và chủ sở hữu trước thao tác. Gắn ảnh với tin nguồn trong transaction hoàn tất. Chặn thay đổi trước gửi hoặc khi nhận kết quả. Biên nhận tệp chưa rõ ngăn APPEND cùng đích, kể cả khi thao tác trước là tạo issue.
- Giữ sửa mô tả tự động ở chế độ mô phỏng trong luồng editor. Cần cơ chế ghi có điều kiện tại đích trước khi mở thật. Xác minh đọc lại ảnh tách khỏi xác nhận ticket. Admin chỉ đọc số ticket từ biên nhận có nguồn đã đối chiếu. Còn giới hạn đọc tối đa hai ứng viên khi đối chiếu thông điệp nguồn.
- `BoardWorker` kiểm đúng job, phiên bản worker, repo, issue, tình trạng công bố, marker runtime và các mã đích khi nhận việc và sát khi ghi. Khôi phục cũ vẫn có thể đọc lại. Giữ `V1_READY`. Biên nhận v2 ở môi trường thử chưa cho phép ghi board.
- [Bằng chứng](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Pre-T5/README.md) có bài riêng cho Ledger, worker board, trình duyệt và kho ba UID. Không ghép các phần này thành kết luận đã chạy qua dịch vụ thật.

### 4.5 Supervisor Playwright · bản 19

- Listener điều phối SQLite như phương án B. Khi được cấp quyền qua factory của bản cài, mỗi lần ghi hoặc đọc lại có một unit systemd riêng trong phiên người dùng. Khóa tệp theo DB, quyền sở hữu và lượt nhận trong SQLite cùng bảo vệ suất ghi. Lưu tên unit trước khi chạy. Kiểm ID của lần chạy, tiến trình chính và cgroup trước khi lưu rồi mới gửi lệnh bắt đầu. Không cấp lệnh hệ thống từ nội dung tin nhắn.
- Chỉ nhả suất sau khi toàn bộ nhóm cũ đã dừng, manager xác nhận unit đã được thu hồi và biên nhận vẫn đúng phiên. Giữ suất nếu mất quyền đọc, thiếu bằng chứng hoặc đổi định danh. Chờ systemd và trình duyệt bên ngoài giao dịch SQLite và khóa Pipeline. Kiểm lại chính sách, thời hạn và tệp trước khi tiếp tục lượt chưa gửi.
- Sau khi đã chọn tệp mà chưa lưu URL, giữ yêu cầu đối soát. Nếu đã lưu URL thì kiểm lại từng byte qua phiên đọc. Nếu có thể đã nhấn gửi, chỉ kiểm đích bằng số issue từ nguồn tin cậy. Sau khi suất đã nhả, kết quả khôi phục trống vẫn có thể đi cùng bài chờ xác minh. Dùng mã yêu cầu và đích đã đối chiếu cho `observe_post`. Phần điều phối tự tìm đích thật vẫn cần tích hợp.
- [Bản vá](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/19-Editor-Supervisor.patch) và [bằng chứng](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Supervisor/README.md) áp dụng cho bản tách biệt, cùng lần khởi động Linux, UID, DB và tệp khóa. Đổi máy, reboot hoặc mất tệp khóa cần điều tra trước khi nhận lại. Chưa cấu hình unit hay tài khoản dịch vụ thật.

### 4.6 Supervisor dưới UID dịch vụ · gw-01

**Cấu hình hiện tại chưa đáp ứng.** Tài khoản `tglistener` dùng UID 994 và GID 972. Không có user manager và bus tại `/run/user/994`. Bản 19 dùng `systemctl --user` và `systemd-run --user` nên chưa thể khởi chạy editor từ cấu hình này. Khi thiếu manager, Listener giữ suất vì không thể chứng minh nhóm cũ đã dừng. Sau khi manager có mặt, chỉ nhả suất nếu có bằng chứng và kiểm lại trước khi gửi.

**Điều kiện đã kiểm.** [Biên bản riêng](../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/QA-Service/README.md) dùng UID thật trong unit tạm với mạng loopback, PID và thư mục chạy riêng. Chỉ unit ngoài của bài thử được ủy quyền quản lý nhóm con. Listener thử có hệ thống tệp gốc và cgroup chỉ đọc. Kho DB cùng tệp khóa thuộc UID 994, chế độ 0600. Không cấp Delegate cho Listener thật. Với giới hạn của môi trường thử, mặc định 48 tác vụ của unit con làm Chromium lỗi. Mức 230 cho unit con qua bộ thử. Số đo toàn nhóm không dùng để ấn định hạn mức vận hành.

**Trước khi dùng tài khoản dịch vụ để ghi.** Xác minh phương thức chạy hẹp nhất đủ quyền, cách dừng an toàn, khả năng đối soát sau restart, tài nguyên và phiên QA. Nếu giữ thiết kế phụ thuộc user manager, phải chứng minh điều kiện đó trên máy đích. Hoãn mở rộng vòng đời systemd và diễn tập lỗi nhiều tầng. Không bật linger hoặc cấp thêm quyền để chạy bài tích hợp đầu tiên.

### 4.7 Từ Bug đến ticket trong bản thử 20

[Bản 20 và biên nhận](../../.agent-tasks/evidence/gd2-bug-e2e-gw-01-20261215/handoff/README.md) dùng tùy chọn `bug_trial` chỉ khi có editor diễn tập, quyết định GĐ1 và kịch bản. CLI dịch vụ không nạp tùy chọn này. Mỗi bài có DB và đích riêng. Tin mẫu vào `enqueue_event`. Bộ trích xuất và đề xuất Assistant dùng dữ liệu giả. Listener xác nhận READY, kiểm dòng Git mẫu tại SHA đã ghim qua CaseTools, dùng `test-generator`, khóa kế hoạch và cấp một lượt quan sát.

Bộ chạy `drill.cjs` dùng Playwright, kiểm vai và đối chứng. Hàng đợi chỉ được lấy chính lượt vừa tạo. Lưu nguyên tử trên phân vùng `/data` trong thư mục thử riêng, kiểm che ảnh và đọc lại từng tệp. Trước lúc đính và gửi, kiểm lại nguồn, quyền, kế hoạch, thời hạn, kết luận và hash. Editor nhận đúng hai tệp mỗi bài. Phiên QA đọc lại và so sánh độc lập.

APPEND trực tiếp kiểm lại cùng mục tiêu với issue cha đã xác minh, phiên bản đích ổn định và kết luận thay đổi. Chỉ sau biên nhận và thông báo mới có bản kế tiếp trong lịch sử. Khi thiếu biên nhận, giữ riêng trạng thái của tin. Không dựng thêm bản APPEND đã xác minh. Admin đọc kết luận từ biên nhận của đúng lượt và hiển thị riêng trạng thái tệp. Dòng GĐ2 trong Hành trình xử lý hiển thị lý do chờ của tin bổ sung, kể cả khi chưa có bản APPEND.

Giới hạn đã thử là một tin văn bản, một bổ sung cùng mục tiêu và hai thao tác danh sách. Chưa nối Assistant thật, nguồn nghiệp vụ, phiên ba UID và editor thật trên cùng lượt. Việc thử nhiều lượt, nhiều tệp Telegram và phục hồi trong cấu hình dịch vụ thuộc kiểm riêng.

## 5. Bảo mật, vận hành và hiệu năng

- **Danh sách API cần duyệt.** Mẫu giả chỉ dùng GET trang `/dashboard/pos/services`, `/api/v1/merchant/services` và `/api/v1/merchant/categories` trên loopback. Chưa cấp quyền đi ra ngoài. Đối chiếu controller thật cho từng origin, đường dẫn chuẩn hóa, phương thức và tham số, gồm cả đăng nhập, tag và tài nguyên tĩnh. Cần người duyệt và ca âm cho từng ngoại lệ. Cài lớp kiểm đường ra trước điều hướng, chặn mặc định kể cả redirect, popup, service worker và WebSocket. Kiểm từ phía máy chủ giả. Không mặc định mọi GET đều an toàn.
- **Cách ly.** Tách user, BrowserContext, thư mục, vùng mạng và phiên Nexora với GitHub. Tài khoản thử Nexora đúng vai và dữ liệu cửa hàng do Owner cấp. T2 dùng SotaThao cho Writer và QA, QA có trình duyệt riêng đọc cùng dữ liệu phiên. Chưa chứng minh quyền xem của một tài khoản độc lập. Không gán tài khoản GitHub cho POS.
- **Bí mật và ảnh.** Root quản lý cấu hình. Chỉ chuyển bí mật đúng vai cho tiến trình được phép. Bộ chạy phải che trước khi ghi ảnh hoặc log ra đĩa, kiểm lại trước công bố. Cấm lưu token, cookie, thông tin đăng nhập, query và nội dung trao đổi trong Evidence. Không đính trace, video hoặc log thô. Kiểm quyền đọc và giới hạn dung lượng tệp. Mặc định đề xuất `enabled=false`, `allow_public_media=false`.
- **Chính sách lưu đã được Owner duyệt, chờ kiểm vận hành.** Gỡ tệp tạm bị từ chối khi kết thúc xác minh. Ảnh đã lọc giữ 7 ngày sau đối soát cuối, chỉ người có quyền đọc, lưu hash và biên nhận theo chính sách Listener. Lượt chưa rõ cần khóa dọn và cảnh báo vận hành. Thiếu hạn mức đĩa hoặc chính sách lưu thì dừng thu ảnh thật. Chưa đặt cấu hình thật.
- **Rủi ro T3.P.** Bộ đọc chỉ chạy trên bản sao kit. Duyệt phương án bổ sung bộ đọc mà vẫn giữ R3, kiểm SHA và từ chối chính sách CSP lạ trước khi dùng app thật. Tín hiệu giả và log debug của fixture không chuyển thẳng sang Production.
- **Đo tải.** Theo dõi số ca chờ, tuổi ca cũ nhất, thời gian chờ từng khâu, thời gian chạy, tỷ lệ hết hạn, số lần giữ chỗ chưa rõ và số byte ảnh. A chờ ghi GitHub thì B có thể chạy Nexora. Không dùng đồng thời một tài khoản Nexora. Tăng suất sau khi có số đo và dữ liệu tách biệt.
- **Dừng và khôi phục.** Dừng nhận lượt mới, tạm dừng chọn tệp mới, giữ đối soát cũ. Xác minh checkpoint, backup SQLite, manifest và hash gói. Chỉ quay về bản đọc được cả hai định dạng. Không xóa hàng đang chờ, phát lại thao tác chưa rõ hoặc khôi phục uploader Release.

## 6. Bàn giao triển khai

Kiểm theo thành phần bên dưới và thực hiện luồng chung tại Tasks §1. Mọi kết quả trước đây là bằng chứng riêng của phiên bản đã thử.

| Gói | Đầu ra cần review | Kiểm bắt buộc |
|---|---|---|
| T3.C | Chính sách, migration, worker, cổng ghi chung, fixture của hai transport và hợp đồng bàn giao cho T4 | TC-01–03, 05–06, 08, 12, 18–20 trên DB tạm. Kiểm các điểm mở ghi bằng đích giả |
| T3.M | Một lệnh cho ba mẫu và ngữ cảnh Feature. GĐ1 tiếp tục quyết định trạng thái | TC-21–24 và TC-27–30 theo QA §6 |
| T4.A | Sổ biên nhận cách ly | Kiểm khóa SQLite, T2.G lưu trữ và hai editor mô phỏng |
| T4.UI | Tra cứu Admin theo từng mục tiêu | TC-31–33, T4.A và ánh xạ T4.B |
| T4.B | Đổi toàn bộ tuyến có tệp, biên nhận, render, refresh, board, template, preflight | T2 thật, TC-04, 08–11, 13, 15–19 và không còn upload Release |
| T5 và T5.M | Gói đã ghim, phiên bản công cụ, quyền theo loại và cách dừng | T3.M, T4.B, T4.UI, TC-21–33 theo loại, P3 chung đúng SHA và wheel, GATE 0b, GO, kiểm sau bật |

Phần FE và BE cùng lập bản đầu ngày 13/12. Khi thay đổi ghi rõ phần ảnh hưởng tại lịch sử dưới đây.


## 7. Phê duyệt và lịch sử

Owner đã duyệt hợp đồng v1.0.0. Cần QA xác nhận bộ đọc và vận hành đối chiếu chính sách thực tế. GATE 0b và P3 vẫn mở.

[Master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Plan chi tiết](code-repro-runtime/plan.md)

| Phiên bản | Ngày | Giờ VN | Người soạn | Thay đổi | Duyệt |
|---|---|---|---|---|---|
| v1.0.15 | 2026-12-17 | 19:50 | AlexChu | T4. Cho phép tra mã rồi kiểm giao diện cùng phân hệ. Lưu kết quả từng bước và chỉ cập nhật một lần cho mỗi phiên bản. |
| v1.0.14 | 2026-12-17 | 19:02 | AlexChu | T3. Đăng ký hai công cụ QA từ mã, giữ nguyên quyền và giới hạn. |
| v1.0.13 | 2026-12-17 | 18:34 | AlexChu | T1–T2. Dùng hướng dẫn theo bước và một danh mục đã kiểm. |
| v1.0.12 | 2026-12-17 | 10:02 | Codex · AlexChu | Dùng process_case cho ba mẫu. Tách xác minh hiện trạng và kết luận tái hiện. | Chưa GO |
| v1.0.11 | 2026-12-15 | 13:02 | Codex · AlexChu | Gắn biên nhận theo tin, kịch bản gốc, cặp ảnh và đối chiếu Admin trong chế độ diễn tập. | Chưa GO |
| v1.0.10 | 2026-12-15 | 12:25 | Codex · AlexChu | Ưu tiên kết nối dọc cho một Bug, giới hạn tiếp nhận và tách kiểm cách ly khỏi triển khai dịch vụ. | Chưa GO |
| v1.0.9 | 2026-12-15 | 11:59 | Codex · AlexChu | Kiểm UID dịch vụ với bản 19. Phân biệt cấu hình hiện tại và phiên tạm, giữ NO-GO. | Chờ duyệt |
| v1.0.8 | 2026-12-15 | 11:33 | Codex · AlexChu | Bản 19. Kiểm supervisor Playwright và phục hồi đồng thời trên gw-01. Chưa GO. | Chờ duyệt |
| v1.0.7 | 2026-12-15 | 10:56 | Codex · AlexChu | Điều kiện trước T5. Kiểm luồng bổ sung, trạng thái tệp, giới hạn và bằng chứng trên gw-01. | Chờ duyệt |
| v1.0.6 | 2026-12-15 | 10:22 | Codex · AlexChu | Bản thử T4.B và T4.UI, bằng chứng và phần điều kiện trước T5. | Chờ duyệt |
| v1.0.5 | 2026-12-15 | 08:52 | Codex · AlexChu | Phân ranh giới T4.A, T4.B và mô hình đọc T4.UI. | Chờ duyệt |
| v1.0.4 | 2026-12-15 | 00:10 | Codex · AlexChu | Tách phiên bản kế hoạch và lượt thực thi. Bổ sung đường feedback. | Chờ duyệt |
| v1.0.3 | 2026-12-14 | 23:56 | Codex · AlexChu | Tách quyền đề xuất, biên dịch, thực thi và ghi. | Chờ duyệt |
| v1.0.2 | 2026-12-14 | 10:27 | Codex · AlexChu | Thêm hợp đồng chọn module và bộ chấm, ràng buộc ảnh với lượt, phục hồi và kiểm cấu hình triển khai. | Chờ kiểm trên bản ứng viên |
| v1.0.1 | 2026-12-13 | 14:28 | Codex · AlexChu | Căn cứ DOM, quyền API và mốc đọc đồng hồ SQLite. | Ghi nhận sau duyệt, chưa nghiệm thu |
| v1.0.0 | 2026-12-13 | 02:58 | Codex · AlexChu | FE · mẫu POS và cách chấm. BE · SQLite, quyền ghi, editor, đối soát và phục hồi. | Chờ duyệt |
