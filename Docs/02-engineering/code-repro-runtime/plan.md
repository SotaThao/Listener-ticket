# GĐ2 · Từ yêu cầu Telegram đến ticket GitHub

**v1.0.37 · 18/12/2026 22:59 ICT · AlexChu · Playwright MCP cho Astra và DeepSeek Flash**

[Master](../../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md)

**GĐ1 phân loại và ghi issue. GĐ2 giao cho Assistant chọn công cụ. Listener lưu kết quả trên chính issue đó.**

1. GĐ1 giữ quyết định, nội dung gốc, loại, chủ đề và biên nhận GitHub. Chỉ nhận `READY` hoặc `APPEND` hợp lệ. Giữ nguyên ngữ cảnh đề xuất tính năng khi GĐ1 ghi nhận `/feature`.
2. Assistant đọc ticket, dùng DOCS và các kỹ năng cần thiết, tự chọn thứ tự kiểm. Có thể tra nguồn, quan sát màn hình, đổi truy vấn và mở lại Playwright trước khi chốt. Tôn trọng yêu cầu chỉ kiểm mã.
3. Harness cung cấp công cụ trong phạm vi đã cấp và trả kết quả từng lần gọi. Bug, Task và Feedback đều có thể dùng Playwright. Chỉ Bug có kết luận tái hiện khi đủ bằng chứng. Phân tích từ mã cần ghi rõ phần chưa quan sát.
4. Listener kiểm lại đúng issue trước khi lưu phần GĐ2 qua Playwright. Phiên QA đọc lại. Mất biên nhận thì chỉ đối soát, tránh lưu hai lần.

**Quyền theo công việc.** Dùng cùng cách chọn công cụ cho mọi môi trường. Không giới hạn tên module. Cấu hình đích và phiên được cấp xác định địa chỉ, vai, cửa hàng và thao tác mà trình duyệt thực sự làm được. Quyền dùng kho QA không tự tạo tài khoản, đường dẫn hay thao tác chưa có. Nếu yêu cầu vượt công cụ hiện có, ghi rõ phần chưa thực hiện. Không chuyển sang màn hình khác để lấy ảnh.

**Phiên kiểm giao diện.** Assistant chọn màn hình, xác định đối chứng rồi thao tác trực tiếp theo trạng thái đang thấy. Mỗi lần mở lại thay phiên đọc hiện tại. Assistant kiểm lại vai, lấy tham chiếu điều khiển mới và chọn lại ảnh trước thao tác. Cặp ảnh đưa lên issue phải là hai khung hình nguyên bản do Playwright trả về trong cùng một phiên.

**Hướng dẫn khi chạy.** [TG-34](../../01-product/telegram-triage-noissue_business_261015_v1.0.0.md#tg-34--kiểm-mã-và-xử-lý-ticket-theo-phân-loại-gđ1) quy định cách xử lý theo loại. [Vai trò QA](../../../listener/assistant/gd2-qa.md) cung cấp hướng dẫn cho từng lần gọi. Worker chỉ nạp phần cần dùng sau khi kiểm mã SHA-256. Khi đổi hướng dẫn, cập nhật mã kiểm tra, đóng gói và kiểm thử lại. Gói cũ cần đi cùng worker cũ khi khôi phục.

**Dữ liệu thử.** Chỉ tạo hoặc sửa dữ liệu QA khi chính yêu cầu hiện tại đề nghị rõ ràng và xác minh hai chiều được chủ cùng cửa hàng thử đã cấp. Bản này hỗ trợ tạo và đổi tên danh mục dịch vụ QA. Lệnh mẫu `Tạo danh mục QA GD2 QA Alpha` và `Đổi tên danh mục QA GD2 QA Alpha thành GD2 QA Beta`. Đổi tên cần khớp định danh đã ghi nhận khi tạo. Một lượt chỉ có một lần ghi qua công cụ chuẩn bị của Playwright và phải đọc lại. Khi chưa biết kết quả, giữ chờ đối soát. Xóa, giao dịch, liên hệ ra ngoài hoặc thay đổi quyền cần duyệt riêng. Việc lưu bằng chứng trên đúng issue đi theo quyền công bố đã cấp.

**Các yêu cầu về cùng một bộ lọc có thể dẫn đến bốn kết quả.** Assistant dùng dữ kiện, loại và ngữ cảnh từ GĐ1.

| Người dùng gửi | Quyết định GĐ1 | Kết quả Assistant đề xuất cho ticket |
|---|---|---|
| “Lọc theo tuần vẫn hiện lịch tuần trước” | `bug` | Kiểm source, thử với hai tuần có dữ liệu phân biệt được, ghi thực tế, kỳ vọng và kết luận theo bằng chứng. |
| “Đưa nút lọc tuần lên đầu trang” | `task` | Xác định vị trí hiện tại, phạm vi thay đổi, ảnh hưởng và tiêu chí hoàn thành đề xuất. Không tự sửa sản phẩm. |
| “Bộ lọc tuần khó tìm” | `feedback` | Ghi khó khăn, thao tác hiện tại, tác động có căn cứ và điều cần làm rõ. Giữ nguyên góp ý nếu chưa có đề xuất. |
| “/feature Ghi nhớ tuần đã chọn” | `feedback` với `feature_request` | Đối chiếu khả năng hiện có, phần còn thiếu hoặc chưa xác minh và tiêu chí nghiệm thu đề xuất. |

Mọi module Webapp đều được tiếp nhận. Không cần ca viết sẵn cho từng module. Nếu GĐ1 chốt một yêu cầu phát triển là `task`, giữ nguyên `task`. Không suy ra Feature chỉ vì có từ “thêm” hoặc “muốn”.

## 1. Persona

Người gửi mô tả yêu cầu một lần. Dev, QA và PM nhận đúng nhu cầu, căn cứ, kết quả và phần còn thiếu. Vận hành tra cứu được loại gốc, lệnh được gọi, bước bị chặn và biên nhận cập nhật ticket.

## 2. Scenario

Người dùng báo “Đổi ngày nhưng vẫn thấy lịch hôm qua”. GĐ1 xác định Bug và ghi issue. Assistant có thể kiểm tra lịch, tra logic đổi ngày rồi mở lại lịch để đối chiếu hai ngày có dữ liệu khác nhau.

Khi có bổ sung “Chỉ khi xem theo tuần”, GĐ1 xác minh `APPEND`. Lượt mới có mã riêng. Assistant chọn hai tuần không giao nhau, kiểm múi giờ và dữ liệu đối chứng. Nếu hai ngày cùng tuần, việc thấy cùng dữ liệu chưa chứng minh lỗi. [Ví dụ theo phiên bản](scenario-example.json) diễn tả dữ liệu bên trong Harness.

## 3. Audit

Bản `3f78043` yêu cầu Assistant trả lại mã hồ sơ trước khi chọn cách kiểm riêng theo loại. Với Agent Loop, mỗi kết quả có thể dẫn đến một lựa chọn mới của Assistant. Listener vẫn quản lý hàng đợi, phiên trình duyệt và biên nhận.

Ở [mốc #72](https://github.com/SotaThao/Listener-ticket/pull/72), worker lấy phần giao giữa `actions.json` và `capture.json.views`. Assistant chọn trong tập đó rồi xác nhận dòng Git. Worker đưa vào yêu cầu 10 dòng từ `test-generator`. Đây là cách chọn thao tác cũ. Hiện Assistant dùng kho công cụ theo §8.1.

Tại mốc kiểm [`526ba7f`](https://github.com/SotaThao/Listener-ticket/commit/526ba7f95d8ff23882014959292732390935720e) trên `gw-01` ngày 17/12, Knowledge có 76 mã và 276 mẫu đường dẫn. D2 có một màn hình đã cấu hình là **POS Services**. Đối chiếu `coverage.json` và `receipt-fix/run-modules.log` của đợt `expand-gd2-261217` cho thấy trong phép thử chọn kịch bản, 75 mã trả `no_approved_view`, một mã POS có căn cứ Git và số lần gọi trình duyệt là 0. Danh mục thiết kế 95 mã dùng để tra cứu. Số mã tra được, số màn hình được phép truy cập và số Bug đã chạy thành công là ba số đo riêng. Bỏ trần tổng số lượt chỉ thay đổi số lượt được nhận. [Bản 20](../../../.agent-tasks/evidence/gd2-bug-e2e-gw-01-20261215/handoff/README.md) và T2.G là bằng chứng các bước đã thử trước đây.

## 4. Solution (Product & UX)

| Thành phần | Quyết định và đầu ra |
|---|---|
| GĐ1 | Phân loại, chốt chủ đề và phiên bản, chuyển tin gốc, nguồn, kết quả kiểm mã và biên nhận issue khi có. Xử lý yêu cầu bổ sung thông tin theo quy tắc hiện hành. |
| **Assistant** | Xác định mục tiêu, đọc tài liệu và kỹ năng, thiết kế ca, chọn công cụ, điều khiển trình duyệt và đánh giá theo bằng chứng. |
| **Harness · AlexChu** | Cung cấp tài liệu, công cụ tra cứu và thao tác Webapp. Kiểm quyền, tính hợp lệ và phạm vi trước khi thực hiện từng lệnh. |
| Listener | Giữ tiến độ theo chủ đề, xác minh biên nhận và điều kiện công bố, điều phối Playwright cập nhật đúng issue, lưu kết quả đối soát cho Admin. |

**Cách đọc kết quả riêng cho Bug**

| Căn cứ của từng mục tiêu | Kết luận QA |
|---|---|
| Quan sát được đúng hiện tượng, có bằng chứng và đối chứng phù hợp | **Tái hiện được** trong điều kiện đã ghi. |
| Đã đáp ứng tiền điều kiện, thử đủ bước, đối chứng phân biệt được trạng thái và không thấy hiện tượng | **Không tái hiện được trong lượt này**. Nêu giới hạn của lần thử. |
| Thiếu dữ liệu, quyền, công cụ, tín hiệu ổn định hoặc bằng chứng | **Chưa xác minh**. Ghi bước dừng, lý do và thông tin cần thêm. |

Với Task, Feedback và Feature, ghi rõ hiện trạng nào do source cho thấy, hiện trạng nào quan sát trực tiếp và điều gì mới là đề xuất. Không dùng nhãn tái hiện Bug hoặc tự đổi trạng thái công việc. Không tìm thấy trong phạm vi đã tra chưa đủ để kết luận chức năng chưa tồn tại. Trạng thái công bố luôn được lưu riêng.

## 5. User Flow

```mermaid
flowchart TD
    A["Tin Telegram"] --> B{"GĐ1 xác nhận READY hoặc APPEND có thay đổi?"}
    B -->|Không| C["Giữ tuyến GĐ1"]
    B -->|Có| D["Listener cấp mã hồ sơ theo phiên bản"]
    D --> F{"Harness xác minh mã hồ sơ và quyền"}
    F -->|Đã chốt| G["Trả biên nhận hiện có"]
    F -->|Từ chối| H["Ghi lý do và dừng"]
    F -->|Hợp lệ| E{"Assistant chọn bước tiếp"}
    E -->|Cần ngữ cảnh| I["Đọc yêu cầu, tài liệu và kỹ năng"]
    E -->|Cần kiểm mã| J["Tra cứu nguồn đã ghim"]
    E -->|Cần quan sát| K["Mở hoặc mở lại phiên theo vai và màn hình được cấp"]
    K -->|Mở thành công| V["Assistant trao đổi trực tiếp với Playwright"]
    I --> E
    J --> E
    K -->|Mở thất bại| E
    V -->|Ảnh và điều khiển hoặc báo lỗi| E
    E -->|Không thể xác minh| H
    E -->|Đủ căn cứ| S["Chốt kết quả và ảnh nếu có"]
    S --> M{"Listener đủ quyền, đúng issue và có thay đổi?"}
    M -->|Chưa đủ| H
    M -->|Có| N["Playwright cập nhật đúng phần theo loại một lần"]
    N --> O{"QA đọc lại khớp?"}
    O -->|Có| P["Lưu URL và biên nhận"]
    O -->|Chưa rõ| Q["Giữ chờ đối soát"]
    H --> R["Admin tra cứu"]
    G --> R
    P --> R
    Q --> R
```

## 6. Wireframe

Giữ mẫu `bug.md`, `task.md` và `feedback.md`. Trình bày một cột trên điện thoại, máy tính bảng và desktop. Thứ tự đọc là yêu cầu gốc → căn cứ → kết quả theo loại ở đầu plan → ảnh Webapp nguyên bản khi có hoặc lý do chưa kiểm được. Tái dùng **Hành trình xử lý** trong Admin và [bố cục Product](../../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md).

## 7. Solution vs codebase

Đã đối chiếu các điểm nối của [#72](https://github.com/SotaThao/Listener-ticket/tree/1469b0b00c0206c905ec86e9c4c50978915361a1/listener) với mã nguồn [#73](https://github.com/SotaThao/Listener-ticket/pull/73) tại `526ba7f` trên `gw-01` ngày 17/12. Cột cuối là việc dự kiến.

| Thành phần hiện có | Giữ lại | Thay đổi cần thực hiện |
|---|---|---|
| `rules_intake.py`, `rules_creation_flow.py`, `scenario_plans.py` | Quyết định GĐ1, nguồn tin và phiên bản | Cấp mã hồ sơ gắn với quyết định GĐ1, phạm vi và phiên bản. |
| `code_repro.py`, `code_tools.py`, `bug_planner.py`, `gd2_worker.py` | Knowledge, CodeGraph, Git, kiểm SHA và ngân sách | Nối lựa chọn QA với tra cứu và bộ sinh ca của Harness. Bỏ điều kiện phải chọn được ca có sẵn trong `_options` trên đường mới. |
| `gd2_cases.py`, `gd2_session.py`, `listener/editor/browser.mjs` | Agent Loop, kiểm quyền, trình duyệt cách ly và kho bằng chứng | Giữ Agent Loop trong `gd2_cases.py`. Bỏ `gd2_browser.py`. Tách đường gửi lệnh và nhận ảnh khỏi đường kiểm phiên và chốt bằng chứng. |
| `runtime_evidence.py`, `gd2_publish.py`, `gd2_section.py`, `listener/editor/` | Kho ảnh, phiên ghi và đọc lại riêng, chống gửi trùng | Gắn phần tái hiện của đúng phiên bản với các bước và ảnh đã xác thực. |
| `admin_journey.py` | Nhật ký lượt và Theo dõi batch | Hiển thị được bằng chứng gọi skill, công cụ, kết quả và lý do dừng. |

## 8. Technical

<a id="qa-tester"></a>

### 8.1. Kho công cụ và cách gọi

**Chuyển Code Repro sang GĐ2.** Khi Listener chạy live với GĐ2 và kho đã cấu hình, READY đi thẳng tới bước ghi issue. APPEND chỉ ghi nhận phiên bản bổ sung khi đã có biên nhận. Giữ nguyên hàng đợi cũ để phục hồi. Worker kiểm lại nguồn, quyền và phiên bản trước khi gọi công cụ. Lượt tra cứu chỉ đọc dùng Git đã ghim và không cấp quyền trình duyệt.

Gói triển khai chứa đoạn nghiệp vụ giữa hai mốc `gd2-business` trong [TG-34](../../01-product/telegram-triage-noissue_business_261015_v1.0.0.md#tg-34--kiểm-mã-và-xử-lý-ticket-theo-phân-loại-gđ1) và [vai QA](../../../listener/assistant/gd2-qa.md). Đối chiếu mã băm theo danh mục trước khi nạp. Khi thay đổi hướng dẫn, cập nhật cả danh mục lẫn mã băm trong bộ nạp và triển khai đồng bộ với worker đã dừng. Giữ nguyên mốc tiếp nhận và kiểm hàng đợi trước khi đổi phiên bản.


**Cách bật trên gw-01** — Cấp cùng đường dẫn tuyệt đối `TG_GD2_TOOLBOX_ROOT` và mốc UTC tính bằng giây `TG_GD2_TOOLBOX_SINCE` cho Listener và worker. Mốc xét theo tin gốc. Giữ nguyên mốc qua các lần khởi động lại. Worker kiểm mã băm danh mục, hợp đồng, danh sách tệp và nội dung trước khi nhận việc. Chỉ nạp các dòng hướng dẫn đã chọn. Không thực thi tệp lệnh trong gói skill.

**Quyền lưu chữ** — Cấp riêng `TG_GD2_TEXT_REPO` cho worker, trùng với kho nhận ticket đã cấu hình. Tắt biến này và khởi động lại worker để dừng lưu chữ. Cờ công bố chung vẫn phải bật. Chỉ ghi khi kiểm được nguồn và đúng issue đang mở. Nếu chưa chắc đã lưu, chỉ đọc đối soát và giữ biên nhận. Dừng worker trước khi khôi phục bản cũ. Giữ kho biên nhận, khôi phục đồng bộ bản Listener, trình duyệt và cấu hình, kiểm tra xong mới chạy lại.

**Cấp quyền trình duyệt.** Dùng `deploy/gd2/grant.py` để kiểm gói quyền trước khi cài. Chế độ kịch bản đặt `views=[]` và tệp hành động là `[]`. Trong `dynamic`, cấp `modules` theo mã, mỗi mục có `id`, `routes` và `api_endpoints` từ danh mục Webapp. Chỉ cấp các lệnh đọc cần thiết và cặp POST, PUT cho dữ liệu QA nếu được duyệt. Ghim hai định danh trong `identities`, tài liệu trang trong `documentSha` và từng tài nguyên trong `static`. Mặc định dùng `seeded=[]`, `writes={}`. Với danh mục dịch vụ, thêm `pos-services-catalog` có `path` là `/api/v1/merchant/categories` trong `writes`. Không cấp quyền cho lệnh đọc tự tạo dữ liệu khi chưa kiểm được trạng thái ban đầu. Cấu hình `max_jobs` và `gd2.max_captures_per_hour` chấp nhận `"unlimited"` khi được duyệt. Thời hạn, quyền phiên và mức lưu trữ vẫn có hiệu lực. Đổi bản web thì kiểm lại mã băm trước khi mở luồng mới. Giữ biên nhận khi thu hồi quyền hoặc khôi phục.

**Bàn giao từ GĐ1.** Theo R9–R11, `READY` cần `object` và `observed` cho Bug, `object` và `work` cho Task, ít nhất một trong `problem` hoặc `proposal` cho Feedback. Với `/feature`, giữ tham chiếu chỉ lệnh đã xác minh. `APPEND` dùng loại và ngữ cảnh chủ đề gốc, biên nhận, đúng issue mở và phần thay đổi. Không buộc tin bổ sung lặp đủ trường tạo mới. Giữ tối đa 4 ảnh đầu vào và chống phát lại.

**Trạng thái và loại ticket là hai thông tin khác nhau.** `NEED_INFO` để GĐ1 hỏi phần thiếu, `MEDIA_ONLY` chờ nội dung, `HOLD` giữ chờ, `CHAT` theo quy tắc hội thoại. `ANALYZE`, `STATUS`, `APPEND_CLOSED`, `LIFECYCLE_QUESTION` và `RELATED` giữ xử lý của GĐ1, kể cả khi chế độ hiện tại đang chặn. Không tự mở lại issue. Chỉ gọi công cụ sau khi có quyết định đủ điều kiện. Lệnh `/question` theo R1. Với câu hỏi tự nhiên, dùng quyết định cuối của GĐ1 theo I1 và R8.

**Công cụ trong Agent Loop.** Assistant nhận một phiên gắn với đúng ticket. Worker kết nối chín công cụ đã đăng ký. Hạ tầng kiểm quyền, thời hạn và biên nhận. Assistant dùng TG-34 và Markdown để quyết định bước tiếp theo. Không áp số lượt đọc, số lần mở trình duyệt hay thứ tự giữa các công cụ.

| Mục đích | Công cụ |
|---|---|
| Đọc yêu cầu, ảnh và tài liệu | `read_ticket`, `list_guidance`, `read_guidance` |
| Định vị phân hệ, tìm và kiểm nguồn | `find_modules`, `codegraph`, `search_code`, `code_repro` |
| Thao tác trên Webapp và chốt kết quả | `playwright`, `finish` |

**Đường điều khiển Playwright.** Khi Assistant gọi `open`, worker kiểm phiên bản yêu cầu. Dịch vụ `gd2play` xác thực worker, kiểm quyền và đích, rồi mở trình duyệt cách ly. Đầu nối của Agent Loop trao đổi trực tiếp với `browser.mjs` qua socket riêng của phiên. Playwright trả ảnh PNG đầu tiên cùng trạng thái điều khiển. Sau đó, Agent gửi từng lệnh và nhận phản hồi qua cùng kênh. Tiến trình giám sát chỉ kiểm hiệu lực phiên trước mỗi bước, không chuyển tiếp lệnh, danh sách điều khiển hay ảnh trung gian.

**Playwright MCP dùng chung.** GĐ2 dùng công cụ `playwright` hiện có. Trong phiên Chromium cách ly, đầu nối lấy danh mục lệnh với `tools/list` và chuyển lựa chọn của Agent qua `tools/call`. Mỗi lượt có ngữ cảnh trình duyệt riêng. Không cài server dùng chung cho các CLI và không cần cấp shell cho model. Quyền vẫn gắn với vai và thời hạn của lượt. Agent tự chọn trang, cách tìm phần tử, thứ tự thao tác và kết luận. Mốc đầu mặc định là ảnh đầu phiên. Agent có thể dùng `mark` để thay mốc.

**Dự phòng.** Chỉ chuyển sang Flash khi Astra báo hết hạn mức trước khi gọi công cụ. Cần có `TG_GD2_FLASH_BROWSER=1` cùng quyền của nhà cung cấp và quyền dùng ảnh để gửi màn hình QA cho Flash. Khi thiếu quyền, không chuyển nội dung trình duyệt cho Flash. Sau thao tác, chỉ đưa ảnh hiện tại đến lượt suy luận tiếp theo. Không lưu ảnh trung gian trong ghi chú hay phát lại thao tác khi mất phản hồi. Lỗi MCP, mất kết nối hoặc thiếu dữ liệu cần được phân biệt với kết luận chưa quan sát thấy lỗi.

**Đường lưu bằng chứng.** Khi Assistant gọi `conclude`, Playwright gửi cùng một đề nghị chốt cho worker và tiến trình giám sát. Worker lưu thông tin lượt rồi yêu cầu chốt qua kênh riêng đã xác thực. Chỉ khi đề nghị khớp và quyền còn hiệu lực, tiến trình giám sát mới nhận cặp ảnh từ Playwright và chuyển cho `gd2store` lưu một lần. Kênh thao tác không nhận lệnh `commit`. Quyền chuẩn bị dữ liệu QA của chủ cửa hàng và quyền công bố trên issue gốc vẫn tách riêng.

**Khi phiên lỗi.** Kiểm bước dừng và mã lỗi từ trình duyệt. Nhật ký không chứa URL, nội dung trang, ảnh, thông tin đăng nhập hay thông báo lỗi thô. Nếu tiến trình thoát trước khi trả mã, chỉ ghi nhận mất kết nối. Không suy ra người dùng bị đăng xuất, Bug đã xảy ra hay đã hết lỗi từ sự kiện này.

**Chuyển công cụ.** Assistant có thể tra nhiều đoạn mã khi đang xem giao diện, đổi truy vấn, đọc lại tài liệu và mở lại phiên nếu cần. Nếu gặp lỗi trình duyệt trước khi kết luận, Assistant có thể chọn lại lệnh `open` trong phạm vi còn hiệu lực. Lần mở mới không kế thừa điều khiển, mốc ảnh hoặc bằng chứng của phiên trước. Khi đưa căn cứ mã vào kết quả giao diện, Assistant dùng trường `source` ở `open` hoặc `conclude` cho đúng phân hệ đang kiểm.

**Kết luận và đối soát.** Chỉ gọi `conclude` khi sẵn sàng chốt cặp ảnh của phiên hiện tại. Sau khi lưu ảnh, Assistant kiểm biên nhận và kết thúc bằng `finish`. Với kết quả chỉ có mã nguồn, Assistant kết thúc bằng trích dẫn đã kiểm. Thiếu căn cứ thì dừng ở mức chưa xác minh. Nếu mất phản hồi khi ghi, chỉ đọc lại để đối soát. Giới hạn một lần lưu trên issue gốc áp dụng cho mỗi phiên bản yêu cầu.

[Gói cài đặt](../../../listener/src/tg_triage/gd2_assets.sha256) giữ ba mã kiểm tra cho TG-34, vai trò và danh sách tệp kỹ năng. Giữ bộ kỹ năng từ skill-repo-vlink `40f5818` và Nexora `4d950c0`. Khi cập nhật, kiểm cả nội dung từng tệp và phần hướng dẫn được trích. Lượt thuộc gói khác giữ lại để đối soát. Khi khôi phục, dùng đúng cặp gói và tài liệu đã sao lưu.

| Khâu | Thành phần được dùng lại | Đầu ra của Harness |
|---|---|---|
| Hiểu hồ sơ | `scenario_plans`, `qa-tester` | Mục tiêu, vai, tiền điều kiện, thông tin còn thiếu. |
| Tra nguồn | Knowledge, CodeGraph, `CaseTools`, Git | Tìm theo tên nghiệp vụ, vai, từ đồng nghĩa, nhãn UI. Đối chiếu DOCS nghiệp vụ và kỹ thuật với đường dẫn, dòng, SHA Git. CodeGraph là gợi ý. |
| Lập kế hoạch kiểm | Business DOCS và `test-generator` | Assistant chọn dữ liệu, điều kiện, đối chứng và thao tác theo mục tiêu. Có thể điều chỉnh khi quan sát thực tế khác dự kiến. |
| Chạy thử | `e2e-setup` khi chuẩn bị môi trường, Playwright trong `gd2play` | Kiểm quyền từng bước. Ghi quan sát thực. Khi giao diện đổi, chỉ tiếp tục nếu xác minh lại được mục tiêu trong cùng phạm vi. |
| Kiểm và lưu | `evidence`, `gd2store` | Assistant kết luận theo §4. Kho kiểm tính toàn vẹn của ảnh và trả biên nhận. |
| Tổng hợp | `scenario_enrichment.render_preview` | Giữ mẫu gốc, tách kết quả quan sát khỏi đề xuất. Không ghi trường kết luận tái hiện cho các loại ngoài Bug. |
| Cập nhật ticket | Listener và phiên Playwright riêng | Chỉ sau khi công cụ trả kết quả. Listener kiểm độc lập theo §8.3. Công cụ không có quyền đăng bài. |

**Điều kiện thực thi**

- Mã hồ sơ do Listener cấp, giới hạn trong đúng job và phiên bản. Harness kiểm người gọi, chủ đề, nguồn, quyền và hạn phiên từ dữ liệu tin cậy. Từ chối tham số thừa, mã giả, mã của job khác và mã đã bị thay thế trước mọi tác động.
- Gọi lại công cụ đọc trong cùng lượt khác với phát lại ticket. Mỗi phiên bản có một hồ sơ. Không thực hiện lại bước đã ghi khi khôi phục. Với `APPEND`, giữ nguyên ngữ cảnh và chỉ kiểm phần bị ảnh hưởng.
- Chỉ Bug có kết luận tái hiện từ một cặp ảnh và đối chứng hợp lệ. Khi thiếu căn cứ, ghi nhận chưa xác minh và để trống kết luận. Trạng thái cập nhật issue được theo dõi riêng. Nếu đã có biên nhận, đọc lại thay vì thực hiện lại.
- Thiếu DOCS thì tìm trực tiếp trong Git đã ghim và ghi rõ giới hạn. Không suy từ hành vi hiện tại thành quy tắc nghiệp vụ. Thiếu skill hoặc công cụ bắt buộc thì dừng đúng khâu, không tự chuyển về POS. Chỉ ghi đã thực thi khi có biên nhận. Hướng dẫn trong skill không cấp quyền gửi Telegram, tạo issue, chạy shell hay sửa dữ liệu.

### 8.2. Môi trường và bằng chứng

Mọi job trên `gw-01`. Thử trước với DB tạm, dữ liệu giả, Webapp thử và GitHub mô phỏng trên loopback. Phiên Nexora và GitHub tách biệt. Giữ nguyên quyền của từng môi trường.

- **Phạm vi** — Mọi module được tiếp nhận. Cấu hình mô tả quyền truy cập và giới hạn thao tác. Assistant xác định bước, điều khiển và đối chứng theo mục tiêu. Việc thiếu mẫu trong `actions.json` không đủ để loại hồ sơ. Harness kiểm độc lập môi trường, tài khoản, vai, cửa hàng, nguồn trang, loại thao tác, API đọc và hạn phiên trước mỗi bước. Chỉ cho chạy trong quyền đã cấp. Nếu thiếu quyền, nêu chính xác phần bị chặn. Không suy ra quyền từ mã module, tin nhắn hoặc kết quả của model.
- **An toàn** — Áp cùng nguyên tắc theo công việc và công cụ ở mọi môi trường. Playwright đọc, chọn thẻ, bấm, nhập, chọn giá trị và kiểm trạng thái hiển thị. Chặn ghi từ trang, kiểm cả chuyển hướng và yêu cầu nền. Thao tác chuẩn bị dữ liệu QA tách riêng khỏi phiên quan sát. Không báo hoàn thành thao tác ngoài khả năng của phiên. Tin, nội dung trang và ticket là dữ liệu đầu vào. Không chạy shell, JavaScript, URL hoặc selector tùy ý do Assistant hay tin báo cung cấp. Không dùng dữ liệu chèn vào DOM làm bằng chứng.
- **Bằng chứng** — `gd2play` chuyển ảnh PNG nguyên bản đến nhà cung cấp được phép. `gd2store` kiểm cặp ảnh trước và sau, gắn lượt và mã băm trên `/data`. Ảnh giữ nguyên nội dung đang hiển thị, kể cả dữ liệu của tài khoản thử. Không đính ảnh Telegram hay nhật ký thô. Giữ ảnh 7 ngày sau đối soát, tách riêng các lượt chưa rõ.

### 8.3. Đính tệp và log ticket

**Sau khi GĐ1 đã tạo issue**, GĐ2 chỉ cập nhật phần được quản lý theo đúng mẫu trên cùng issue. Với `APPEND`, chỉ cập nhật khi có thay đổi có ý nghĩa. Giữ nội dung người dùng và thao tác của GĐ1. Không tạo thêm issue hoặc comment từ GĐ2.

1. Listener xác minh quyết định GĐ1 mới nhất, loại, repo, issue mở, dấu nhận diện, phiên bản, nguồn và quyền ghi. Ca chỉ phân tích được phép ghi chữ nếu đủ căn cứ và có quyền riêng. Không yêu cầu ảnh cho ca không quan sát giao diện. Khi cần bằng chứng UI mà thiếu ảnh, giữ chờ. Không hạ xuống bản chữ để bỏ qua kiểm tra.
2. Playwright dùng phiên ghi GitHub được cấp, mở **Edit**, kiểm lại nội dung. Nếu có ảnh, chọn từ kho đúng lượt và lưu biên nhận từng tệp. Chọn tệp đã có tác động bên ngoài. Chỉ **Save một lần** sau khi đủ URL cho mọi tệp bắt buộc. GĐ2 không dùng API sửa bài hoặc upload qua GitHub Release.
3. Phiên QA tách biệt, chỉ đọc, kiểm lại đúng issue, nội dung, ảnh và mã băm. Lưu URL và kết quả. Nếu gặp HTTP 204 thiếu URL, mất phản hồi, ảnh sai hoặc chưa rõ đã lưu, giữ chờ đối soát. Không tự tải lại, gửi lại, tạo ticket khác hay dùng bản chữ để dò kết quả.

### 8.4. Nhiều yêu cầu

Theo phương án B, Listener điều phối qua SQLite. Một suất Nexora và một suất ghi GitHub độc lập. Giữ đúng thứ tự trên cùng issue, cho phép ca khác tiến tiếp. Không giữ khóa DB khi chờ model hoặc trình duyệt. Hạn chờ 15 phút, chạy tối đa 5 phút gồm tối đa hai lần thử lại cho lỗi nhất thời an toàn. Đổi công cụ hoặc mở lại trình duyệt không đặt lại thời hạn. Giữ giới hạn tốc độ và thời hạn được cấp. Sau restart chỉ tiếp tục nếu đủ chứng cứ, còn thiếu thì giữ lượt. Xem [Engineering §3–5](../code-repro-runtime-noissue_engineering_261213_v1.0.0.md).

<a id="webapp-go-live"></a>

### 8.5. Phạm vi phát hành

Listener tiếp nhận cả ba loại từ GĐ1 khi máy chủ đã bật kho công cụ và kiểm đúng gói. Quyền cập nhật issue được kiểm riêng. Trước khi bật dịch vụ, kiểm gói, tài khoản, quyền, giới hạn, khả năng dừng và đối soát, P0 áp dụng, P3 chung GĐ1–GĐ2, GATE 0b, review độc lập và GO riêng của Owner. Sau bật đối chiếu TC-26, theo dõi K1–K5 trong 14 ngày. Lệch gói hoặc quyền thì dừng nhận GĐ2, giữ GĐ1 và đối soát.

<a id="admin-history"></a>

### 8.6. Admin UI

Dùng **Hành trình xử lý** chỉ đọc của T4.UI. Phân biệt kết quả lọc bằng code, đề xuất Assistant, quyết định GĐ1, kết quả trình duyệt và trạng thái công bố. Hiển thị các công cụ Assistant đã chọn theo thứ tự. Bên dưới, liệt kê từng bước của Harness, skill và phiên bản đã nạp, công cụ đã chạy, kết quả đã lọc, mã bằng chứng và lý do từ chối. Chỉ ghi quyết định kiểm chứng được, không lưu suy luận nội bộ hay thông tin đăng nhập. Phân quyền tại máy chủ. Không mở thêm màn hình hoặc nút gửi lại trong đợt này.

<a id="bug-e2e"></a>

### Bàn giao thư mục cho Assistant

Sau khi xác nhận issue, Listener chuẩn bị `/data/agentfleet/gd2/{bug,task,feedback}/ticket-<số>/` theo phân loại gốc. Khi có bổ sung, giữ nguyên địa chỉ, cập nhật yêu cầu và chỉ dùng ảnh của lần gửi mới. Giữ ghi chú trước trong `logs/`. SQLite vẫn quản lý hàng đợi, phiên bản và biên nhận. Mỗi máy dùng một repo đích.

Assistant dùng `read_ticket` để mở yêu cầu của phiên bản hiện tại trong đúng thư mục. Lệnh trả dữ kiện từ `TASK.md`, `context/request.md` và thông tin về tối đa bốn ảnh Telegram khi có quyền Vision. Đối chiếu ảnh với yêu cầu và các phân hệ tìm được. Nếu chưa khớp, tra cứu thêm hoặc ghi nhận chưa xác minh. Theo dõi qua `logs/assistant-v<phiên bản>.md`. Ảnh Telegram không cấp quyền, không chứng minh lỗi và không được đăng lên GitHub.

Dùng TG-34 và công cụ theo nhu cầu. Xem kết luận trong `RESULT.md`, phân tích nguồn trong `analysis/code-repro.md` hoặc tóm tắt kịch bản trong `testing/test-scenario.md` nếu đã chạy bước đó. Giữ cặp ảnh Playwright nguyên bản ở kho gd2store theo mã lượt. Không sao chép ảnh gốc sang `evidence/`.

Triển khai trên gw-01 dùng `systemd/tg-gd2-folders.conf` cho tmpfiles, cấp quyền ghi riêng đường dẫn này cho Listener và worker, đặt cùng `TG_GD2_FOLDER_SINCE` theo giây UTC. Chỉ áp dụng cho ticket mới từ mốc đó. Bộ dọn hằng ngày xóa ảnh sau 5 ngày theo thời gian sửa tệp. Bộ nạp từ chối ảnh từ 7 ngày tuổi. Kiểm timer và dung lượng khi triển khai. Khi quay lui, bỏ cấu hình bật ở cả hai dịch vụ, giữ dọn ảnh và biên nhận.

## 9. To-Do List

Ba mục đầu chỉ tính bản thử. Mẫu thay Telegram, Assistant, Git của Webapp và GitHub bằng dữ liệu kiểm soát. Listener, SQLite, GitReader và Playwright chạy thật. Admin đã kiểm lượt thành công và 13 trường hợp cần đối chiếu qua cả Nhật ký lượt và Theo dõi batch.

- [x] **T3.M → T3.C · Listener và QA** — Phát một tin thử tại đầu vào Telegram của Listener cách ly. Kiểm quyết định GĐ1, SHA, kịch bản động, lượt Playwright, kết luận và ảnh theo cùng chủ đề. Không chèn kết quả trực tiếp vào DB.
- [x] **T4.B · Listener và QA** — Dùng chính kết quả trên để tạo một issue có ảnh ở editor mô phỏng. Bổ sung dữ kiện qua Telegram, kiểm đúng một comment mới khi có thay đổi, đọc lại bằng phiên riêng. Không gọi hệ thống ngoài.
- [x] **T4.UI · QA · kiểm cách ly** — Đối chiếu trong Admin. Phát lại tin, thử thiếu quyền, thiếu đối chứng và mất phản hồi. Kiểm số lượt ghi, tình trạng tệp và lý do chờ.

**Việc tiếp theo trên gw-01** — Theo [Tasks §1](../../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md#assistant-qa), thực hiện theo thứ tự sau.

- [x] **QA-1 · Chuẩn bị kho cách ly** — Ghim bốn skill, tệp tham chiếu và công cụ kiểm ca. Dùng một lệnh chung theo phân loại GĐ1. Chưa đăng ký vào dịch vụ.
- [ ] **QA-2 · Kết nối kho** — Nối tiếp nhận cả ba loại và ngữ cảnh Feature với hồ sơ, bộ sinh ca, quyền kiểm hiện trạng, mẫu theo loại, biên nhận bền vững và Admin. Phân biệt kiểm nguồn với quan sát. Giữ khóa chống lặp và quyền ghi riêng.
- [ ] **QA-3 · Kiểm đầu cuối** — Chạy §10 trên gói ứng viên, từ tin Telegram đến khi đọc lại đúng issue. Kiểm cách ly trước, sau đó kiểm đích thật trong phạm vi được cấp. Không dùng lại quyền T2.G.
- [ ] **T5 · Vận hành và Owner** — Kiểm §8.5, thử dừng đường mới mà GĐ1 vẫn nhận tin, giữ biên nhận và đối soát được. Chỉ phát hành khi có GO riêng.

**Để sau** — Mở rộng supervisor, vòng đời systemd chuyên biệt, thử thêm tổ hợp dừng nhiều lần, tối ưu tải và mở rộng Admin. Chỉ xử lý phần tối thiểu chặn luồng chung hoặc an toàn phát hành. Không lập ma trận nghiệm thu từng module × vai.

<a id="accept-bug"></a>

## 10. Test Cases

Chọn bốn tin cùng chức năng như bảng đầu plan, gồm một Bug ngoài POS chưa có mẫu. Cố định gói và quyền trước khi chọn. Dùng dữ liệu QA có đối chứng, không sửa kịch bản hoặc danh sách thao tác theo tin. Không chèn kết luận vào DB hoặc thay Assistant bằng câu trả lời mẫu trong lượt nghiệm thu.

| Tình huống | Kết quả bắt buộc |
|---|---|
| Bug chưa có mẫu, đủ quyền | Assistant chọn kỹ năng, tra tài liệu và thử trực tiếp. Khi đủ đối chứng, chốt cặp ảnh nguyên bản và kết luận trên đúng issue gốc. |
| Đổi thứ tự và lặp công cụ | Kiểm hơn 64 lời gọi hợp lệ trong thời hạn, đọc hơn 6 tài liệu, tra ít nhất 3 truy vấn sau khi mở Playwright rồi mở lại. Không dừng vì số lượt hoặc thứ tự. |
| Mở phiên trực tiếp | Cấm nạp `gd2_browser.py` khi thử worker và cả hai dịch vụ. Lệnh, ảnh và điều khiển đi giữa worker và Playwright. Nhật ký chỉ có mã chẩn đoán được phép. |
| Chốt sai kênh hoặc sai phiên | Không lưu cặp ảnh khi lệnh chốt đến từ kênh thao tác, đề nghị bị thay đổi hoặc quyền đã hết hạn. Kiểm lại biên nhận sau khi chốt thành công. |
| Phiên bị ngắt trước khi chốt | Assistant có thể mở lại, lấy điều khiển và mốc ảnh mới. Không ghép ảnh hai phiên. Đủ căn cứ mới kết luận. |
| Gọi sai hoặc phát lại | Từ chối sai đích, chỉ dẫn trái quyền hoặc sai phiên bản. Khi đã có biên nhận, chỉ đối soát, không ghi lại. |
| Hồi quy POS và đối chứng phủ định | Chạy lại D2 trong môi trường thử. Với ca không có lỗi, đủ điều kiện và đối chứng thì ghi chưa tái hiện trong lượt này. Thiếu dữ liệu phân biệt thì ghi chưa xác minh. |
| Thiếu DOCS, thiếu skill hoặc hết ngân sách | Phân biệt thiếu căn cứ nghiệp vụ với thiếu công cụ thực thi. Tra Git nếu có thể. Không giả lập lần gọi thành công, không khẳng định hết lỗi. |
| Sai vai, sai cửa hàng, quyền hết hạn hoặc ghi ngoài phạm vi dữ liệu QA đã duyệt | Harness chặn trước tác động, trả lý do và lưu bước dừng. Không có yêu cầu ghi trái phép lọt qua hoặc dữ liệu nhạy cảm bị xuất. |
| GĐ1 đã tạo issue, sau đó có APPEND | Một issue duy nhất. Với hai phiên bản hợp lệ có bằng chứng mới và được phép ghi, phần tái hiện được lưu đúng một lần cho mỗi phiên bản, không thêm comment GĐ2. Đọc lại đúng ảnh và nội dung. Phát lại tin cũ tạo 0 lần ghi. |
| Hai ticket, khởi động lại hoặc mất phản hồi khi đính tệp | Không lẫn ảnh. Chỉ tiếp tục khi đủ biên nhận. Trạng thái chưa rõ giữ chờ đối soát, 0 lần tự gửi lại. |
| Task | Có hiện trạng, phạm vi, ảnh hưởng và tiêu chí đề xuất kèm nguồn. Chỉ chuẩn bị dữ liệu QA thuộc phạm vi được duyệt khi có lệnh rõ ràng. |
| Feedback chỉ có vấn đề hoặc chỉ có đề xuất | Đều được xử lý. Giữ nguyên dữ kiện có thật, không bịa nửa còn thiếu. |
| Feature | Dùng `feedback.md`, bảo toàn ngữ cảnh tính năng, phân biệt đã có, thiếu có căn cứ và chưa xác minh. Không tự gắn nhãn Bug. |
| Cùng loại, khác phương pháp kiểm | Phân tích source không mở Nexora. Khi cần UI và đủ quyền, được chụp hiện trạng. Cả hai cách đều không có `verdict` ngoài Bug. |
| APPEND, thiếu quyền và trạng thái khác | Giữ loại gốc cho cả ba nhóm, không phát lại. Nếu sai đích, thiếu biên nhận hoặc chưa đủ điều kiện thì không mở phiên hay ghi mới. |

**Điều kiện đạt** — Theo được từng hồ sơ từ quyết định GĐ1, lần gọi, nguồn và mẫu đúng loại đến biên nhận hoặc lý do dừng. Kiểm đường phân tích và đường có bằng chứng UI trên đích được phép. Báo cáo số nhận, đã kiểm, bị chặn và đã đối soát theo loại, tách ngữ cảnh Feature trong Feedback để tránh đếm trùng. Tỷ lệ tái hiện chỉ tính trên Bug. Một ca ngoài POS không chứng minh độ phủ toàn bộ module.

### Related Documents

[Quy tắc TG-34](../../01-product/telegram-triage-noissue_business_261015_v1.0.0.md#tg-34--kiểm-mã-và-xử-lý-ticket-theo-phân-loại-gđ1) · [PR #77](https://github.com/SotaThao/Listener-ticket/pull/77)

[Master](../../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md)

[Danh mục tra cứu](../../04-tasks/code-repro-runtime-noissue_webapp-coverage_261214_v1.0.0.md) · [Bản lưu v1.0.20 gồm hồ sơ T1, T2, mẫu POS, review và quyết định trước đó](../../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/Docs/02-engineering/code-repro-runtime/plan.md). Bản lưu nằm trong gói bàn giao trên `gw-01` và workspace. Giữ mã `noissue` cho đến khi có issue triển khai được xác nhận.

<details>
<summary>Lịch sử thay đổi · 1.0.0 đến 1.0.36</summary>

### Changelog

| Phiên bản | Ngày | Giờ Việt Nam | Người soạn | Nội dung |
|---|---|---|---|---|
| v1.0.38 | 19/12/2026 | 02:45 | Antigravity | Gỡ toàn bộ lớp kiểm soát Python & browser.mjs (mode 1B); Agent loop mỏng chạy theo Markdown, mở toàn bộ Playwright MCP nguyên bản dùng chung cho Astra & Flash. |
| v1.0.37 | 18/12/2026 | 22:59 | AlexChu | Dùng chung Playwright MCP, tách quyền gửi màn hình cho Flash. |
| v1.0.36 | 18/12/2026 | 21:01 | AlexChu | Giữ Agent Loop, kết nối trực tiếp với Playwright và chốt ảnh qua kênh riêng. Bổ sung kiểm tra khi phiên lỗi hoặc đề nghị chốt không khớp. |
| v1.0.35 | 18/12/2026 | 19:57 | AlexChu | Assistant chủ động chọn và đổi công cụ, mở lại trình duyệt và chốt một kết quả cho mỗi phiên bản. |
| v1.0.34 | 18/12/2026 | 00:05 | AlexChu | Giao đường dẫn cho Assistant gọi read_ticket và ghi nhật ký từng phiên bản. |
| v1.0.33 | 17/12/2026 | 22:18 | AlexChu | Bàn giao thư mục riêng của từng ticket và dùng ảnh Telegram xác định màn hình. |
| v1.0.32 | 17/12/2026 | 19:50 | AlexChu | T4. Cho phép tra mã rồi kiểm giao diện cùng phân hệ. Lưu kết quả từng bước và chỉ cập nhật một lần cho mỗi phiên bản. |
| v1.0.31 | 17/12/2026 | 19:02 | AlexChu | T3. Sinh mô tả từ hàm đã đăng ký. Gói cài đặt xác minh tài liệu và bộ kỹ năng. |
| v1.0.30 | 17/12/2026 | 18:34 | AlexChu | T1–T2. Dùng TG-34, hướng dẫn QA theo bước và một danh mục đã kiểm. |
| v1.0.29 | 17/12/2026 | 17:42 | AlexChu | Chuyển kiểm mã sau khi ghi ticket sang GĐ2. |
| v1.0.28 | 17/12/2026 | 14:04 | Codex · AlexChu | Kịch bản theo danh mục, chuẩn bị dữ liệu QA có biên nhận và danh sách thao tác phải duyệt riêng. |
| v1.0.27 | 17/12/2026 | 11:34 | Codex · AlexChu | Giữ GĐ1 tạo issue. GĐ2 chọn cách kiểm và dùng công cụ theo yêu cầu cho cả ba loại. |
| v1.0.26 | 17/12/2026 | 10:56 | Codex · AlexChu | QA-2. Nhận chủ đề mới theo phân loại GĐ1 và cấp riêng quyền lưu chữ trên issue gốc. |
| v1.0.25 | 17/12/2026 | 10:00 | Codex · AlexChu | Một lệnh chung theo loại GĐ1. Đưa Task, Feedback và Feature vào cùng phạm vi với Bug. |
| v1.0.24 | 17/12/2026 | 09:48 | Codex · AlexChu | Chuẩn bị kho QA, công bố hợp đồng một lệnh và chuyển việc thực thi từ Assistant sang Harness. |
| v1.0.23 | 17/12/2026 | 08:48 | Codex · AlexChu | Giao Assistant vai QA Tester, Harness cung cấp skill và công cụ. Đặt tiêu chí kiểm ngoài POS, cập nhật đúng issue GĐ1 và đọc lại. |
| v1.0.22 | 15/12/2026 | 13:02 | Codex · AlexChu | Bản 20 hoàn tất đường thử cách ly. Giữ riêng điều kiện thử có quyền và T5. |
| v1.0.21 | 15/12/2026 | 12:25 | Codex · AlexChu | Ưu tiên Bug từ Telegram đến ticket. Feature và Feedback sau nghiệm thu Bug. Giữ hồ sơ kỹ thuật v1.0.20 và NO-GO. |
| v1.0.20 | 15/12/2026 | 11:59 | Codex · AlexChu | Bản 19 dưới UID thật trong phiên tạm, thiếu user manager trên host. Chưa GO. |
| v1.0.19 | 15/12/2026 | 11:33 | Codex · AlexChu | Supervisor Playwright và phục hồi đồng thời trong môi trường cách ly. Chưa GO. |
| v1.0.18 | 15/12/2026 | 10:56 | Codex · AlexChu | Đối chiếu trước T5 về tệp, phục hồi và nhật ký trên bản thử. Chưa GO. |
| v1.0.17 | 15/12/2026 | 10:22 | Codex · AlexChu | Bổ sung kết quả editor và Admin trên gw-01, tách phần kiểm thực. |
| v1.0.16 | 15/12/2026 | 08:52 | Codex · AlexChu | Thêm T4.UI, TC-31–33 và ranh giới T4.A. Giữ nguyên hợp đồng kịch bản. |
| v1.0.15 | 15/12/2026 | 00:12 | Codex · AlexChu | Nhận theo GĐ1, bổ sung kịch bản cho các mục tiêu và loại ticket. Thêm TC-27–30. Chưa GO. |
| v1.0.14 | 14/12/2026 | 23:58 | Codex · AlexChu | Chuyển từ kiểm từng module sang quy trình theo ticket, giao diện tool, phục hồi và TC-21–26. Đề xuất chưa GO. |
| v1.0.13 | 14/12/2026 | 10:27 | Codex · AlexChu | Chốt go-live toàn bộ module Webapp. Bổ sung T3.M, T5.M, TC-21–26, điều kiện dừng và kiểm sau bật. Tạm dừng T3.C2. |
| v1.0.12 | 13/12/2026 | 14:28 | Codex · AlexChu | Ghi nhận Owner duyệt v1.0.11, P01–P08, tham số và kết quả kiểm C2–C6. Giữ quyền thật đóng. |
| v1.0.11 | 13/12/2026 | 03:03 | Codex · AlexChu | Đồng bộ tài liệu GĐ2, kết quả T3.P, C1–C6 trước T3.C, T2.G tách riêng và P3 chung. Giữ tám đề xuất Product chờ duyệt. |
| v1.0.10 | 13/12/2026 | 01:12 | Codex · AlexChu | Áp dụng `/feature` cho bàn giao T2 và chuẩn bị T3 trên `gw-01`. Owner chốt nghiệm thu P3 chung trước go-live. Đã kiểm khả năng tiếp tục từ bằng chứng cũ. |
| v1.0.9 | 12/12/2026 | 23:59 | Codex · AlexChu | Owner chọn `SotaThao` cho Writer và QA ở T2. Đã xác minh hai trình duyệt dùng chung lần đăng nhập, giới hạn QA chỉ đọc và kiểm form tạo issue thật. |
| v1.0.8 | 12/12/2026 | 23:24 | Codex · AlexChu | Thêm bộ chạy Playwright GitHub tách phiên Writer và QA trên `gw-01`, biên nhận SQLite thử và kiểm phục hồi. Ghi rõ các bước còn chờ xác thực hoặc phê duyệt. |
| v1.0.7 | 12/12/2026 | 22:31 | Codex · AlexChu | Bổ sung hợp đồng, phân việc, kết quả thử 26 tổ hợp và 36 ca bổ sung ở T2 trên `gw-01`. Ghi rủi ro gửi trùng khi mất phản hồi và điều kiện trước khi thử GitHub. |
| v1.0.6 | 12/12/2026 | 21:32 | Codex · AlexChu | Owner chốt mọi job trên `gw-01`. Áp dụng cho cả thử giả lập, tích hợp, phục hồi và nghiệm thu khi máy cá nhân tắt. |
| v1.0.5 | 12/12/2026 | 21:27 | Codex · AlexChu | T1 xác nhận SHA nền theo PR #61, đối chiếu 321 tệp và gói cài. Ghi riêng tình trạng P3, điều kiện còn thiếu và hai mốc nghiệm thu trong tài liệu. |
| v1.0.4 | 12/12/2026 | 21:10 | Codex · AlexChu | Chốt bố trí worker B, làm rõ cổng ghi, bổ sung review kỹ thuật và điều kiện nghiệm thu. |
| v1.0.3 | 12/12/2026 | 19:38 | Codex · AlexChu | Bổ sung hàng đợi nhiều ca GĐ2, cấp suất riêng cho Nexora và GitHub, hạn chờ và ba ca nghiệm thu. |
| v1.0.2 | 12/12/2026 | 18:23 | Codex · AlexChu | Chuyển các đường đính tệp của Listener sang editor GitHub qua Playwright trong cùng đợt GĐ2. Ghi một lần, tách đối soát tệp và issue/comment, giữ link Release cũ. |
| v1.0.1 | 12/12/2026 | 16:43 | Codex · AlexChu | Bổ sung cách tạo kịch bản tester, flow POS mô phỏng đã chạy, dữ liệu đối chứng và cách xử lý khi thấy bất thường khác. |
| v1.0.0 | 12/12/2026 | 16:29 | Codex · AlexChu | Bản đầu, đối chiếu P2 với main, đề xuất kịch bản POS, đường đưa ảnh lên issue và tiêu chí nghiệm thu. |

</details>
