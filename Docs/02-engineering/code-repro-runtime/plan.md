# GĐ2 · Từ tin báo lỗi Telegram đến ticket GitHub

**v1.0.22 · 15/12/2026 13:02 ICT · AlexChu · Ưu tiên Bug · Chưa nghiệm thu · NO-GO**

[Master](../../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md)

**Bản 20 · Đã kiểm cách ly trên gw-01.** [Bản 20 và biên nhận](../../../.agent-tasks/evidence/gd2-bug-e2e-gw-01-20261215/handoff/README.md) ghi nhận 1 issue, 1 comment và 4 PNG trên editor mô phỏng. Còn kiểm với Assistant, nguồn và đích thử được cấp quyền trên cùng gói. Giữ NO-GO.

| Phạm vi GĐ2 | Thứ tự |
|---|---|
| **Bug Webapp** | Làm trước. Nhận yêu cầu → phân loại và kiểm source → tái hiện → log ticket. Dùng cho mọi module trong phạm vi quyền. |
| **Feature** | **Coming soon** · Chỉ bắt đầu sau khi nghiệm thu Bug. |
| **Feedback** | **Coming soon** · Cùng mốc sau Bug. |

GĐ1 vẫn tiếp nhận và xử lý theo quy tắc hiện hành. GĐ1 chuẩn hóa `/feature` thành `feedback`. Nếu GĐ1 quyết định `task`, giữ nguyên tuyến đó. Không tự đổi loại, không tạo thêm việc GĐ2, không giữ các tin này chờ Bug. **Coming soon** mô tả lộ trình, không phải tin nhắn trả về Telegram.

## 1. Persona

Người dùng báo lỗi một lần. Dev và QA cần biết điều kiện, bước thử và điều thực sự quan sát được. Vận hành cần tra từ tin gốc đến đúng issue, comment hoặc lý do đang chờ.

## 2. Scenario

Một người dùng báo “Đổi ngày nhưng vẫn thấy lịch hôm qua”, sau đó bổ sung “Chỉ khi xem theo tuần”. Lượt đầu xác định màn hình, ngày, múi giờ và vai. Tin sau chỉ làm mới bước bị ảnh hưởng trên cùng chủ đề. Nếu đã có issue mở và tin sau làm thay đổi kết quả, bổ sung vào issue đó. [Ví dụ READY và APPEND](scenario-example.json) dùng dữ liệu minh họa.

## 3. Audit

T2.G từng đăng PNG thử trên #232. Bản 20 đã nối trọn đường thử bằng dữ liệu giả. CLI vận hành vẫn chưa nạp `editor_factory` cho đường ghi này. Cần xác nhận lại cách chạy, phiên dịch vụ và phạm vi được cấp trước khi thử tích hợp thật.

## 4. Solution (Product & UX)

Tái dùng Listener, SQLite, Assistant, skill QA, Playwright và Admin hiện có. Mỗi chủ đề có một nơi chịu trách nhiệm ghi. Quyết định ghi phụ thuộc quyền và biên nhận, tách riêng với kết luận tái hiện.

| Quan sát | Nội dung cho người xử lý |
|---|---|
| Thấy đúng hiện tượng và có bằng chứng | **Tái hiện được** trên môi trường đã thử. |
| Đủ điều kiện, chạy xong và có đối chứng phủ định | **Không tái hiện được trong lượt này**. Ghi riêng bất thường khác nếu có. |
| Thiếu dữ kiện, sai vai, bị chặn, lỗi công cụ hoặc thiếu đối chứng | **Chưa xác minh**. Ghi bước dừng, lý do và cách kiểm tiếp. Giữ yêu cầu GĐ1. |

Dùng bằng chứng thật của lượt hiện tại. Thiếu DOCS thì có thể ghi nhận hiện tượng, chưa khẳng định sai quy tắc nghiệp vụ. Đã xác định không chạy được thì ghi rõ lý do. Không gửi tự động từ trạng thái chờ. Quy tắc xử lý bản chữ nằm ở §8.3.

## 5. User Flow

```mermaid
flowchart TD
    A["Tin Telegram"] --> B{"GĐ1 xác minh chủ đề và loại"}
    B -->|Ngoài Bug| C["Tiếp tục theo GĐ1"]
    B -->|Chưa rõ| D["Giữ yêu cầu và lý do"]
    B -->|Bug READY hoặc APPEND hợp lệ| E["Kiểm source và lập kịch bản"]
    E --> F{"Đủ điều kiện chạy?"}
    F -->|Có| G["Playwright quan sát và lưu ảnh đã che"]
    F -->|Thiếu| H["Ghi bước dừng và phần chưa xác minh"]
    G -->|Đủ đối chứng| I["Lưu kết luận theo lượt"]
    G -->|Chưa đủ căn cứ| H
    H --> U["Giữ lượt GĐ2, chốt lý do trong Listener"]
    U --> P
    I --> J{"Đủ quyền và có nội dung mới?"}
    J -->|Không| K["Lưu bản xem trước hoặc lý do chờ"]
    J -->|Có| L["Chuẩn bị tệp và gửi đúng một lần"]
    L -->|Đã gửi| M{"QA đọc lại khớp?"}
    L -->|Thiếu URL hoặc mất phản hồi| O
    M -->|Có| N["Lưu URL issue hoặc comment"]
    M -->|Chưa rõ| O["Chờ đối soát, không gửi lại"]
    K --> P["Tra cứu trong Admin"]
    N --> P
    O --> P
```

## 6. Wireframe

Giữ mẫu `bug.md` trong issue và phần thay đổi trong comment. Một cột trên điện thoại, máy tính bảng và desktop. Thứ tự đọc là hiện tượng → căn cứ source và phiên bản → môi trường, vai và bước thử → kỳ vọng có nguồn → thực tế, kết luận → ảnh đã che có mô tả hoặc lý do thiếu. [Product §6](../../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) có các mẫu chi tiết. Dùng lại màn hình Admin đã duyệt.

## 7. Solution vs codebase

Nền Listener `4c4c33a184e2275898510c642122cf169087b3c3` cùng các thay đổi cách ly đến bản 19. Các điểm nối nằm trong `listener/src/tg_triage/`. Bảng này xác định việc còn phải kiểm trên cùng một đường chạy.

| Chặng | Thành phần dùng lại | Việc cần chứng minh |
|---|---|---|
| Nhận và phân loại | `rules_intake.py`, `rules_creation_flow.py`, `scenario_plans.py` | Lọc đúng loại trước khi lập kế hoạch cho READY và APPEND. GĐ1 giữ các loại còn lại. |
| Kiểm mã và lập ca | `code_repro.py`, `scenario_enrichment.py` | Gắn mục tiêu với tin, tài liệu và dòng Git đúng SHA. Không yêu cầu mã module có sẵn. |
| Chạy và lưu | `runtime_handoff.py`, `runtime_evidence.py`, `scenario_drill.py` | Chạy ca theo tin bằng Playwright. Lưu kết quả và ảnh đã che của đúng lượt trước khi ghi ticket. |
| Ghi và đọc lại | `__main__.py`, `editor_supervisor.py`, `editor_publish.py`, `editor_receipts.py` | Nối editor được cấu hình cho môi trường thử, đối soát theo nguồn đích đáng tin cậy. Khi thiếu điều kiện thì giữ lượt, không mở ghi thật. |
| Tra cứu | `admin_journey.py` | Tìm được tin, kết luận, tình trạng tệp và URL hoặc lý do chờ từ Nhật ký lượt và Theo dõi batch. |

## 8. Technical

### 8.1. Đầu vào và kịch bản

GĐ1 chốt loại và chủ đề. `READY` cần đối tượng và hiện tượng. Với `APPEND`, kiểm loại gốc, biên nhận, đúng một issue mở và phần thay đổi. Không đòi lại đủ dữ kiện tạo mới. Nếu sai nguồn, xung đột loại hoặc mơ hồ đích, giữ để xác minh. Tin phát lại không sinh thao tác mới.

Assistant lập bản nháp ngay khi nhận Bug, bổ sung từ kết quả GĐ1, DOCS theo chức năng, vai và phiên bản. CodeGraph hỗ trợ định vị, kiểm lại Git tại SHA đã đọc. Thiếu chỉ mục thì tra Git trực tiếp. Ghi riêng khi chưa biết phiên bản đang chạy. Dùng `test-generator` và `qa-tester` để xác định điều kiện, đối chứng, bước, tín hiệu ổn định, tiêu chí dừng và mốc chụp. Dùng `evidence` khi môi trường đã sẵn sàng. Không cố định ca theo POS hay theo danh mục 95 mã.

### 8.2. Môi trường và bằng chứng

Mọi job trên `gw-01`. Lượt tích hợp đầu dùng dữ liệu giả, DB tạm, Webapp thử và GitHub mô phỏng trên loopback. Tách phiên Nexora và GitHub. Harness kiểm vai, môi trường, nguồn và quyền trước từng thao tác. Không nhận lệnh, URL hoặc selector tùy ý từ tin báo. Production chỉ đọc trong phạm vi được duyệt riêng, kiểm trước khi gửi, kể cả chuyển hướng và request nền. Không ghi nghiệp vụ. Ca cần ghi chỉ thực hiện trên Staging hoặc Test được cấp phép.

`gd2play` chạy trình duyệt. `gd2store` kiểm và lưu ảnh đã che trên `/data` theo lượt, bước và hash. Kiểm quyền, dung lượng và thông tin nhạy cảm trước lưu và trước xuất. Giữ ảnh hợp lệ 7 ngày sau đối soát, giữ riêng lượt chưa rõ. Không đưa bí mật hay log thô vào ticket.

### 8.3. Đính tệp và log ticket

**Nếu bị chặn hoặc hết hạn trước khi ghi** — GĐ2 lưu lý do và giữ lượt (`hold`). Listener chỉ được chuyển quyền xử lý một lần về GĐ1 khi đã chốt lần dừng, đã xác minh đúng đích, có quyền đăng chữ, không thiếu tệp bắt buộc, không còn kết quả thao tác chưa rõ và chỉ còn một bên được ghi. GĐ1 dùng kết quả gốc kèm lý do. Với APPEND vẫn phải có thay đổi mới. Nếu chưa đủ điều kiện, giữ để đối soát. Không chuyển giao khi chưa biết GitHub đã nhận tệp hoặc bài hay chưa.

1. Listener dùng đúng kết luận và ảnh đã lưu để dựng bản xem trước. Kiểm lại quyền, đích, phiên bản, quota và biên nhận. Đã tạo thì không tạo lại. Chỉ thêm phần mới có nghĩa vào issue mở đã xác minh.
2. Thao tác chọn tệp đã có tác động bên ngoài. Khi được phép, Playwright đính ảnh trực tiếp trong editor GitHub, chờ đủ URL hợp lệ, kiểm nội dung cuối rồi gửi **một lần**. Dùng chung cho tệp được phép của Listener, kể cả tệp Telegram. Giữ khả năng đọc link cũ. Không upload qua GitHub Release.
3. Phiên QA chỉ đọc đối chiếu repo, issue hoặc comment, tác giả, dấu nhận diện, nội dung và ảnh hiển thị. Lưu URL và trạng thái tệp riêng. HTTP 204 thiếu URL, mất phản hồi hoặc ảnh chưa xác minh thì giữ chờ đối soát. Không tự tải lại, gửi lại, tạo ticket khác hay hạ xuống bản chữ để dò kết quả. Chỉ xét board khi đủ biên nhận và quyền.

### 8.4. Nhiều yêu cầu

Theo phương án B, Listener điều phối qua SQLite. Một suất Nexora và một suất ghi GitHub độc lập. Giữ đúng thứ tự trên cùng issue, cho phép ca khác tiến tiếp. Không giữ khóa DB khi chờ model hoặc trình duyệt. Hạn chờ 15 phút, chạy tối đa 5 phút gồm tối đa hai lần thử lại cho lỗi nhất thời an toàn. Sau restart chỉ tiếp tục nếu đủ chứng cứ, còn thiếu thì giữ lượt. Xem [Engineering §3–5](../code-repro-runtime-noissue_engineering_261213_v1.0.0.md).

<a id="webapp-go-live"></a>

### 8.5. Phạm vi phát hành

[Hợp đồng thiết kế](triage-workflow.json) giữ cách phân loại GĐ1 và giới hạn phần mới ở Bug. Cờ chạy và quyền ghi mặc định đóng. Tách nghiệm thu luồng Bug khỏi phát hành. Trước khi bật dịch vụ, kiểm gói, tài khoản, quyền, giới hạn, khả năng dừng và đối soát, P0 áp dụng, P3 chung GĐ1–GĐ2, GATE 0b, review độc lập và GO riêng của Owner. Sau bật đối chiếu TC-26, theo dõi K1–K5 trong 14 ngày. Lệch gói hoặc quyền thì dừng nhận GĐ2, giữ GĐ1 và đối soát.

<a id="admin-history"></a>

### 8.6. Admin UI

Dùng **Hành trình xử lý** chỉ đọc của T4.UI. Phân biệt kết quả lọc bằng code, đề xuất Assistant, quyết định GĐ1, kết quả trình duyệt và trạng thái công bố. Phân quyền tại máy chủ. Không mở thêm màn hình hoặc nút gửi lại trong đợt này.

<a id="bug-e2e"></a>

## 9. To-Do List

Ba mục đầu chỉ tính bản thử. Mẫu thay Telegram, Assistant, Git của Webapp và GitHub bằng dữ liệu kiểm soát. Listener, SQLite, GitReader và Playwright chạy thật. Admin đã kiểm lượt thành công và 13 trường hợp cần đối chiếu qua cả Nhật ký lượt và Theo dõi batch.

- [x] **T3.M → T3.C · Listener và QA** — Phát một tin thử tại đầu vào Telegram của Listener cách ly. Kiểm quyết định GĐ1, SHA, kịch bản động, lượt Playwright, kết luận và ảnh theo cùng chủ đề. Không chèn kết quả trực tiếp vào DB.
- [x] **T4.B · Listener và QA** — Dùng chính kết quả trên để tạo một issue có ảnh ở editor mô phỏng. Bổ sung dữ kiện qua Telegram, kiểm đúng một comment mới khi có thay đổi, đọc lại bằng phiên riêng. Không gọi hệ thống ngoài.
- [x] **T4.UI · QA · kiểm cách ly** — Đối chiếu trong Admin. Phát lại tin, thử thiếu quyền, thiếu đối chứng và mất phản hồi. Kiểm số lượt ghi, tình trạng tệp và lý do chờ.
- [ ] **Nghiệm thu Bug · QA và vận hành** — Khi có quyền thử riêng, chạy xuyên suốt với đích thử đã duyệt. Xác nhận các tiêu chí §10. Không dùng lại quyền T2.G.
- [ ] **T5 · Vận hành và Owner** — Kiểm điều kiện phát hành Bug tại §8.5 trên gói ứng viên. Hoàn thành phần an toàn cần cho cách chạy đã chọn trước khi bật.

**Để sau** — Mở rộng supervisor, vòng đời systemd chuyên biệt, thử thêm các tổ hợp dừng nhiều lần, tối ưu tải và mở rộng Admin. Chỉ xử lý phần tối thiểu nếu chặn trực tiếp đường Bug hoặc an toàn khi phát hành. Không lập ma trận nghiệm thu từng module × vai. Không mở thêm nhánh GĐ2 trước khi hoàn thành Bug.

<a id="accept-bug"></a>

## 10. Test Cases

| Tình huống | Kết quả phải đối chiếu |
|---|---|
| Bug mới, đủ điều kiện | Một issue có bằng chứng ngay lần gửi đầu. Truy được nguồn, SHA, bước, mã lượt, ảnh và URL đã kiểm. |
| Bổ sung và phát lại | Cùng issue mở, một comment cho thay đổi đã xác minh. Lặp lại cùng tin hoặc không có thay đổi thì thêm 0 issue, 0 comment. |
| Đối chứng phủ định | Đủ bằng chứng thì ghi chưa thấy trong lần thử. Không kết luận từ việc kịch bản chạy hết bước. |
| Thiếu dữ liệu, sai vai hoặc lỗi trình duyệt | Giữ yêu cầu và lý do. Không khẳng định hết lỗi. Không gửi tệp ngoài quyền. |
| Mất phản hồi, thiếu URL hoặc sai đích | Giữ biên nhận, chờ đối soát đúng thao tác, 0 lần gửi lại. Không ghép ảnh của hai ticket. |
| Feature, Feedback, task hoặc quyết định ngoài phạm vi | GĐ1 tiếp tục đúng tuyến. Không tạo kế hoạch, lượt Nexora hoặc lượt ghi mới **do GĐ2**. |

**Khi nào Bug hoàn tất?** QA phải truy được cùng một hồ sơ từ tin đến URL issue và comment đã đọc lại, có ảnh đúng lượt, kết quả khi bị chặn, số lần ghi và đối chứng gửi trùng. Phải có bằng chứng trên đích thử được phép cho đường ghi thật. Đợt mô phỏng và T2.G riêng lẻ chỉ xác nhận từng phần. Khi nghiệm thu Bug đạt, Feature và Feedback mới đến lượt xem xét triển khai. Không tự mở quyền.

### Related Documents

[Master](../../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](../code-repro-runtime-noissue_engineering_261213_v1.0.0.md) · [QA](../../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md) · [Tasks](../../04-tasks/code-repro-runtime-noissue_tasks_261213_v1.0.0.md)

[Danh mục tra cứu](../../04-tasks/code-repro-runtime-noissue_webapp-coverage_261214_v1.0.0.md) · [Bản lưu v1.0.20 gồm hồ sơ T1, T2, mẫu POS, review và quyết định trước đó](../../../.agent-tasks/evidence/gd2-service-supervisor-gw-01-20261215/handoff/Docs/02-engineering/code-repro-runtime/plan.md). Bản lưu nằm trong gói bàn giao trên `gw-01` và workspace. Giữ mã `noissue` cho đến khi có issue triển khai được xác nhận.

<details>
<summary>Lịch sử thay đổi · 1.0.0 đến 1.0.22</summary>

### Changelog

| Phiên bản | Ngày | Giờ Việt Nam | Người soạn | Nội dung |
|---|---|---|---|---|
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
