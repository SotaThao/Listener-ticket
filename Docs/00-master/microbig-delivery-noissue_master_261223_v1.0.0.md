---
type: doc
title: "Master GĐ3 Microbig · Duyệt bản vá, PR, triển khai và phản hồi Telegram"
status: current
area: platform
created: 2026-12-23
owner: AlexChu
plan_status: active
approved_on: 2026-12-23
approved_by: "@AlexChu"
---

# Master GĐ3 Microbig · Duyệt bản vá, PR, triển khai và phản hồi Telegram

## Metadata

- **Feature ID**: noissue
- **Branch Name**: `feature/noissue_microbig-delivery` (ngoại lệ tên nhánh đã được Owner duyệt)
- **File Naming Convention**: `microbig-delivery-noissue_<type>_<yymmdd>_v<major>.<month>.<day>.md`
- **Created Date**: 2026-12-23 15:19
- **Last Updated**: 2026-12-24 13:05 (giờ Việt Nam)
- **Current Version**: v1.0.18
- **Author**: Claude Code (executor, harness AlexChu)
- **Status**: Approved. Owner AlexChu duyệt bộ P0, TG-35, khung câu và mặc định giữ đối soát lúc 18:11 ngày 23/12/2026 (giờ Việt Nam); mã P1–P6 đã viết; vòng Agent mới (P6.8) đã chạy thử đạt một ticket trên máy chủ, không ghi ra ngoài; vòng cũ đã gỡ khỏi mã; P6.3 chưa được xác nhận trên bản chốt; đã cài trên `gw-01` ngày 24/12/2026 theo yêu cầu của Owner, cổng ghi GitHub mở từ 24/12/2026 12:57, merge do Owner; bản đang chạy chưa nằm trong `main` nên phải ghép trước khi cài; GĐ3 chưa bật
- **Approved By**: @AlexChu (2026-12-23): nội dung v1.0.1; wireframe (16:36); giao diện màu Stage 2 và hình mẫu ô chọn toàn Admin (17:28)
- **Mã nền**: `0a379aa3349ae90808e45d4f8d35c3171759a012` (`main` của Listener)

> Owner đã duyệt phạm vi, tiêu chí nghiệm thu, bố cục Admin (Stage 1), giao diện màu (Stage 2) và hình mẫu ô chọn cho toàn Admin. Bộ Product, Engineering, QA, Tasks **đã được Owner duyệt** lúc 18:11 ngày 23/12/2026; mã P1–P6 đã viết trong nhánh, chờ kiểm độc lập. [Business DOCS](../01-product/telegram-triage-noissue_business_261015_v1.0.0.md) tiếp tục là nguồn quy tắc nghiệp vụ chính thức. Sản phẩm chưa được duyệt và GĐ3 chưa được bật trên máy chủ.

## 1. Tổng quan

### Vấn đề

Với ticket Microbig, Agent hiện dừng ở một **bản vá đã kiểm tra tệp** (`review-ready`): Owner duyệt đề xuất, một agent riêng sửa trên bản sao, hệ thống kiểm tra bản vá áp được bằng Git. Dịch vụ này không ghi GitHub, không gửi Telegram, không triển khai và chưa chạy ứng dụng hay bộ kiểm thử của website.

Sau bước đó, luồng này chưa lo việc tạo PR, chờ CI, merge, xác nhận bản đã lên trang thật và báo lại người phản ánh. Cũng chưa có một chỗ để biết ticket đang ở bước nào và bước nào đã có bằng chứng.

### Bối cảnh

GĐ3 tiếp nhận từ `review-ready` và đưa ticket đến khi người phản ánh được trả lời. Mỗi bước ghi ra bên ngoài cần quyền rõ ràng, biên nhận và cách đối soát khi kết quả chưa rõ.

| Giai đoạn | Việc | Thay đổi trong GĐ3 |
|---|---|---|
| GĐ1 | Tạo ticket từ Telegram | Không đổi |
| GĐ2 | Tái hiện, nêu nguyên nhân, hướng sửa, phạm vi | Với Microbig: dùng vòng Agent của GĐ2 đang chạy cho Nexora. Báo cáo GĐ2 là đề xuất để Owner duyệt; **bỏ lượt phân tích thứ hai** |
| Agent Microbig | Sau khi Owner duyệt: tái hiện lại, sửa, chứng minh | Vòng Agent thay vòng cũ (chỉ sửa chuỗi, không chạy website). Vòng cũ đã gỡ khỏi mã; máy chủ chạy vòng mới từ 24/12/2026 |
| **GĐ3** | Duyệt bản vá, PR, CI, merge, xác minh triển khai, phản hồi Telegram | Phần mới |

### Mục tiêu

- **M1** — Đi từ `review-ready` tới PR, merge và triển khai với quyết định của Owner gắn đúng phiên bản đã xem.
- **M2** — Chỉ báo "đã triển khai" khi có bằng chứng trên đúng commit, từ GitHub Actions đến trang đang chạy.
- **M3** — Trả lời đúng tin gốc, đúng nhóm và topic, tối đa một lần cho mỗi ticket.
- **M4** — Owner xem được trạng thái, dừng, tiếp tục và đối soát trên Admin. Mọi thao tác có lịch sử.
- **M5** — Lỗi, khởi động lại hoặc kết quả chưa rõ không sinh thao tác ghi trùng.

## 2. Phạm vi

### Trong phạm vi

- Chỉ nhóm nguồn **Microbig-DEV** và repo **`PersonalProjectJob/microbig`** (repo ID `1498903305`).
- Chỉ **ticket mới** kể từ khi Owner bật GĐ3. Không replay ticket hay tin cũ.
- Chính sách **mặc định tắt**.
- Delivery worker riêng, cơ sở dữ liệu SQLite riêng, giao diện trong **Báo cáo Agent**.
- Quy tắc và mẫu phản hồi riêng của GĐ3, cập nhật Business DOCS và test trong đợt triển khai.
- **Mở rộng ngày 23/12/2026 16:47**: chuẩn hóa ô chọn và combobox trên **toàn bộ Listener Admin** theo [Design System Select và Combobox](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md). Phần mở rộng ngoài GĐ3 chỉ gồm hình thức, nhãn và phản hồi trạng thái của các ô này. Không đổi luồng nghiệp vụ, backend, quyền, GĐ1, GĐ2 hay dữ liệu. Mã sản phẩm chỉ đổi sau khi hình mẫu được duyệt, kèm kiểm hồi quy ở mọi nơi sử dụng.

### Ngoài phạm vi và giới hạn

- Không đổi Nexora và không cấp quyền ghi GĐ3 cho Nexora.
- Ngoài ô chọn và combobox, không đổi các màn Admin cũ; checkbox, radio và công tắc giữ nguyên.
- Không đổi cấu hình model của ứng dụng.
- Không tự nhận hoặc sửa PR có sẵn. Owner có thể liên kết PR phù hợp với ticket mới sau khi kiểm tra đúng repo, nhánh và phạm vi bản sửa.
- Không đổi cách GĐ1 tạo ticket và không đổi GĐ2 của Nexora.
- Không tự chạy lại migration D1.
- Không mở phiên Telegram thứ hai; gửi qua hàng đợi của client Telegram đang chạy.
- Không gửi lỗi nội bộ vào nhóm nguồn.
- Đợt này kết thúc ở PR Listener vào `main`. **Chưa merge.** Ngày 24/12/2026 Owner cho cài và bật trên `gw-01` trước khi có PR này.

## 3. Người dùng và tình huống sử dụng

| Người dùng | Cần gì |
|---|---|
| **Owner** (người vận hành) | Duyệt, bật hoặc tắt tự động, dừng khi cần, đối soát, xem bằng chứng |
| **Người phản ánh** trong nhóm nguồn | Biết yêu cầu đã xử lý xong, ngay dưới tin mình đã gửi |
| **Người review mã** | PR gọn, không lộ nội dung riêng tư, CI chạy trên đúng commit |

### Luồng chính (Owner đính chính và duyệt ngày 24/12/2026)

Owner nêu: GĐ2 đã tái hiện và ghi ticket; khi Owner cho phép, GĐ3 gọi Agent xử lý, commit, tạo PR; PR đã merge và GitHub Actions triển khai xong thì trả lời tin Telegram, như ticket #30 và PR #33 của Microbig. Owner duyệt bằng câu “ok triển khai”. Luồng này **thay** luồng duyệt từng bước làm luồng mặc định; luồng từng bước còn dùng khi ticket không có lần cho phép này.

```mermaid
flowchart LR
    A["GĐ2: đã tái hiện, đã ghi ticket"] --> B{"Owner cho phép thực hiện"}
    B --> C["Agent sửa mã"]
    C --> D["Commit, tạo PR vào main"]
    D --> E{"CI của PR"}
    E -->|Lỗi| C
    E -->|Đạt| F["Owner merge"]
    F --> G["Actions triển khai xong, đúng phiên bản"]
    G --> H["Tự trả lời tin gốc trên Telegram"]
```

| Bước | Luồng từng bước (trước đính chính) | Luồng chính |
|---|---|---|
| Cho phép | Duyệt đề xuất, rồi duyệt bản vá, rồi bấm Tạo PR | **Một lần cho phép** ở nút Duyệt và thực thi hiện có; bỏ hai lần bấm sau |
| Agent | Dừng ở bản vá, không tham gia sau đó | Vòng Agent `codex exec` như GĐ2: một tệp vai trò, DOCS của Microbig, mã thật, trình duyệt. Hệ thống chỉ kiểm kết quả, không điều khiển từng bước |
| CI lỗi | Chờ Owner yêu cầu làm lại | Agent đọc lỗi, sửa, commit tiếp vào đúng PR; tối đa 2 lượt rồi giữ, báo Owner |
| Merge | Owner merge | Không đổi |
| Phản hồi | Owner viết mô tả và duyệt từng tin | Agent soạn mô tả lúc sửa, Owner xem và sửa được trước khi merge; triển khai đủ bằng chứng **và Agent mở lại website thật thấy lỗi đã hết** thì tự gửi |

Giữ nguyên: chỉ ticket Microbig-DEV mới, đích `main`, năm bằng chứng ở mục 4.3, một phản hồi mỗi ticket, chống ghi trùng, dừng khẩn cấp. Mã do worker ghi lên GitHub; Agent không giữ token. Commit của người khác vào PR vẫn làm phê duyệt hết hiệu lực.

### Agent làm gì sau khi được duyệt (Owner duyệt ngày 24/12/2026)

Owner chỉ làm hai việc: **duyệt ticket** và **merge PR**.

1. **Chuẩn bị**: mã `main` mới nhất trong thư mục riêng, kết quả GĐ2, ảnh người báo, DOCS Microbig.
2. **Tái hiện lại**: chạy website trên bản sao, làm đúng các bước của GĐ2, chụp ảnh **trước**. Chưa thấy lỗi thì không sửa.
3. **Sửa**: tìm nguyên nhân gốc, sửa ít nhất có thể; viết được thì thêm test hỏng trước, đạt sau.
4. **Chứng minh**: chạy lại đúng tình huống, chụp ảnh **sau**; hệ thống tự chạy lint, typecheck, test và build.
5. **PR vào `main`**: nêu nguyên nhân, thay đổi, ảnh trước và sau, kết quả kiểm. CI lỗi thì sửa tiếp trên cùng PR, tối đa 2 lượt.
6. **Owner xem và merge.**
7. **Sau triển khai**: Agent mở lại website thật. Hết lỗi thì hệ thống trả lời tin gốc.

**Agent dừng và hỏi Owner khi**: không tái hiện được; cần sửa rộng hơn phạm vi đã duyệt hoặc cần quyết định nội dung, nghiệp vụ; đụng tới triển khai, mật khẩu hoặc dữ liệu; CI vẫn lỗi sau 2 lượt; website thật chưa hết lỗi.

**Hệ thống chỉ kiểm kết quả**: đủ ảnh, kiểm thử đạt, đúng phạm vi, không lộ bí mật, quyền duyệt còn hiệu lực. Agent không giữ quyền GitHub và Telegram.

**Tiến trình trên Admin** theo trực tiếp như GĐ2: chín bước từ Chuẩn bị tới Trả lời, từng vòng suy luận và công cụ, số ảnh, thời gian, token và lý do dừng.

### Luồng duyệt từng bước

Dùng khi Owner duyệt đề xuất ở trang chưa nêu phạm vi GĐ3, khi quyền đã bị thu hồi, hoặc khi bước tự động đã dừng.

```mermaid
flowchart LR
    A["GĐ1: ticket mới"] --> B["Agent: review-ready"]
    B --> C{"Owner duyệt bản vá"}
    C -->|Từ chối| X["Kết thúc lượt"]
    C -->|Yêu cầu làm lại| B
    C -->|Duyệt| D["Tạo hoặc liên kết PR"]
    D --> E{"CI đúng head và base"}
    E -->|Chưa đạt hoặc bị chặn| R
    E -->|Đạt| F["Merge: tay, hoặc Agent nếu được ủy quyền"]
    F --> G["Actions + Pages + smoke + phiên bản"]
    G -->|Đủ bằng chứng| H{"Owner duyệt phản hồi, hoặc auto send"}
    G -->|Thiếu / lệch| R["Đối soát trên Admin"]
    H --> I["Trả lời đúng tin gốc"]
```

### Tình huống

| # | Tình huống | Kết quả mong đợi |
|---|---|---|
| S1 | Cấu hình mặc định: một ticket, một PR, mọi thứ đạt | Owner cho phép một lần và merge. Agent sửa, hệ thống tạo PR, xác minh triển khai rồi tự trả lời một lần |
| S2 | CI của PR lỗi | Agent đọc lỗi và commit tiếp vào đúng PR, tối đa 2 lượt. Vẫn lỗi thì giữ và báo Owner |
| S3 | SHA của PR đổi không phải do hệ thống đẩy bản sửa CI | Phê duyệt bị hủy, Owner xem và duyệt lại |
| S4 | Workflow báo thành công nhưng bước triển khai bị bỏ qua hoặc smoke lỗi | Chưa tính là đã triển khai, không trả lời người phản ánh |
| S5 | Một ticket có nhiều nội dung hoặc nhiều PR | Đủ toàn bộ mới được trả lời |
| S6 | Một PR giải quyết nhiều ticket | Mỗi ticket một nháp phản hồi riêng |
| S7 | Tin gốc bị xóa, nhóm đổi, mất quyền hoặc xác minh thất bại | Giữ phản hồi, hiện trên Admin |
| S8 | Worker khởi động lại giữa lúc đang ghi | Đối soát biên nhận; không tự thử lại |
| S9 | Owner đã tự trả lời ngoài hệ thống | Đánh dấu kèm bằng chứng, hệ thống không gửi thêm |
| S10 | Có sự cố, Owner bấm dừng khẩn cấp | Ngừng thao tác tự động mới, giữ nguyên lịch sử |

## 4. Quy tắc vận hành đã chốt

Phần này chỉ ghi quyết định. Trạng thái, dữ liệu, API và câu chữ chi tiết thuộc Product và Engineering Doc.

### 4.1 Admin và quyền của Owner

- **Báo cáo Agent** có thêm 5 khu vực: **Tổng quan**, **Xử lý ticket**, **PR & triển khai**, **Phản hồi Telegram**, **Cấu hình & lịch sử**.
- Nút **Duyệt và thực thi** hiện có là **lần cho phép duy nhất**: Agent sửa mã, commit, tạo PR, sửa CI và trả lời tin gốc của đúng đề xuất đó. Trang phải nêu rõ phạm vi này trước khi Owner bấm. Đề xuất đổi thì phải cho phép lại.
- Không có lần cho phép này thì Owner **duyệt bản vá** ở một bước riêng như trước.
- Bước tự động bị từ chối hoặc chưa rõ kết quả thì dừng, nêu lý do và chờ Owner; không tự thử lại.
- Owner được: dừng, tiếp tục, đối soát, từ chối, yêu cầu làm lại, sửa nháp, bỏ qua, đánh dấu đã tự trả lời kèm bằng chứng.
- **Auto merge** và **auto send** là hai lựa chọn bật riêng, chỉ áp dụng cho ticket mới. Mặc định cả hai tắt. Owner là người merge, qua Admin hoặc GitHub. Tự gửi cho ticket đã được cho phép không cần công tắc này; công tắc chỉ dành cho ticket duyệt từng bước.
- Thao tác trên Admin có xác thực lại, quản lý phiên, chống CSRF, kiểm Origin, gắn đúng revision và ghi audit.
- Nội dung ticket, tệp, mã hay nhận xét **không bao giờ là mệnh lệnh cấp quyền**.

### 4.2 PR và CI

- Nhánh đích của PR **bắt buộc là `main`**, dù nhánh mặc định của repo là `release/1.0.0`.
- CI phải chạy trên đúng head và base của PR.
- Chặn merge khi PR là draft, có conflict hoặc có review đang chặn.
- SHA thay đổi thì phê duyệt cũ hết hiệu lực, trừ commit sửa CI do chính hệ thống đẩy theo lần cho phép.
- Bản sửa chỉ gồm tệp đã duyệt, cộng tệp test mới trong `tests-unit/`. Mô tả PR có nguyên nhân, thay đổi, ảnh trước và sau, kết quả kiểm; không có tin gốc hay tên người.
- CI lỗi trên PR do hệ thống tạo: Agent sửa trong đúng các tệp đã duyệt và commit nối tiếp, không ghi đè nhánh, tối đa **2 lượt** cho mỗi lần cho phép.

### 4.3 Merge và xác minh triển khai

- Tại một thời điểm chỉ có **một** merge/deploy tự động.
- Theo dõi GitHub Actions bằng API, **không dùng AI để poll**. Kiểm tra mỗi **60 giây** khi có việc.
- Cảnh báo khi **không thấy run sau 5 phút** và khi **run chạy quá 35 phút**.

Chỉ tính **đã triển khai** khi đủ tất cả:

1. Có push vào `main` sau merge.
2. Đúng workflow **Prototype CI and deploy** (ID `460593277`), đúng SHA, lấy **attempt mới nhất**.
3. Job **Verify prototype** đạt.
4. Bước **triển khai Pages** và bước **smoke** thật sự chạy và thành công.
5. `prototype-version.txt` của <https://microbig-prototype.pages.dev> khớp SHA.

PR xanh, đã merge, bước bị bỏ qua hoặc GitHub báo thành công tổng thể đều **chưa đủ**. Khi có bản mới hơn, rollback, revert hoặc thiếu bằng chứng, hệ thống chuyển sang **đối soát**.

### 4.4 Phản hồi Telegram

- Mỗi ticket có tối đa **một phản hồi hoàn thành**, vào đúng tin gốc, đúng nhóm, đúng topic. Dùng quy tắc và mẫu riêng của GĐ3.
- Tin gốc được xác định qua **biên nhận của GĐ1**, kèm kiểm tra đúng nguồn live, phiên route và thế hệ dữ liệu.
- Ticket đã được cho phép: **tự gửi** câu Agent soạn khi đủ bằng chứng triển khai và Agent đã mở lại website thật thấy lỗi đã hết. Còn lỗi, chưa đủ căn cứ hoặc không kiểm được thì giữ, báo Owner. Owner xem và sửa được trước đó. Câu không đạt quy tắc nội dung thì chờ Owner viết.
- Ticket khác: **Owner duyệt** trước khi gửi, trừ khi đã bật tự gửi.
- Ticket nhiều nội dung hoặc nhiều PR: đủ toàn bộ mới trả lời. Một PR cho nhiều ticket: nháp riêng từng ticket.
- Tin bị xóa, đổi nhóm, mất quyền hoặc xác minh thất bại: **giữ**, không gửi.
- Lỗi nội bộ luôn hiện trên Admin. Có thể bật gửi thêm tới nhóm Ops. **Không gửi lỗi tới nhóm nguồn.**

**Ngoại lệ so với quy tắc hiện hành.** Quy tắc nhóm nguồn [chỉ nhận reaction](../../listener/rules/channels.md) vẫn giữ nguyên cho GĐ1, GĐ2 và Nexora. GĐ3 thêm đúng một ngoại lệ: phản hồi hoàn thành cho ticket Microbig. Trước khi bật, Business DOCS phải ghi ngoại lệ này cùng các quy tắc TG liên quan, mẫu, fingerprint và test.

### 4.5 An toàn và phục hồi

- Delivery worker tách quyền, có SQLite riêng, chống chạy song song và khởi động lại an toàn.
- Mỗi lần ghi ra bên ngoài: **reserve trước**, ghi sau, **lưu biên nhận**.
- Kết quả chưa rõ phải **đối soát**. Hệ thống không tự thử ghi hoặc gửi lại.
- **Dừng khẩn cấp** chặn mọi thao tác ghi mới của GĐ3, kể cả việc đang xếp hàng. Với yêu cầu đã gửi ra ngoài, tiếp tục đọc kết quả và lưu biên nhận để đối soát. Giữ nguyên lịch sử.
- Thao tác cũ đã lỗi hoặc không còn khớp phiên bản bị chặn chạy lại.
- Nội dung riêng tư, token và đường dẫn nội bộ không được đưa vào PR.

## 5. Số đo thành công

Số đo được lấy từ kết quả QA và lịch sử trong cơ sở dữ liệu của GĐ3.

| Mã | Số đo | Ngưỡng |
|---|---|---|
| K1 | Ca kiểm thử bắt buộc đã ghi kết quả | 66/66 |
| K2 | Ca mức ưu tiên P0 và P1 đạt | 100% |
| K3 | Ghi thật tới Telegram hoặc GitHub Microbig trong lúc kiểm thử | 0 |
| K4 | Phản hồi hoàn thành trùng, hoặc sai tin, nhóm, topic | 0 |
| K5 | PR, merge hoặc gửi Telegram lặp do retry hay khởi động lại | 0 |
| K6 | Merge khi SHA đã đổi, PR draft, conflict hoặc bị review chặn | 0 |
| K7 | Trạng thái "đã triển khai" thiếu một trong 5 bằng chứng ở mục 4.3 | 0 |
| K8 | Thao tác đổi trạng thái trên Admin thiếu audit | 0 |
| K9 | Ticket hoặc tin có trước thời điểm bật bị GĐ3 xử lý | 0 |

### Nhóm ca kiểm thử bắt buộc

| Nhóm | Số ca | Nội dung |
|---|---|---|
| TC01–TC10 | 10 | Ticket |
| TC11–TC24 | 14 | PR |
| TC25–TC38 | 14 | GitHub Actions và triển khai |
| TC39–TC54 | 16 | Telegram |
| TC55–TC66 | 12 | An toàn, Admin, khôi phục, hồi quy |

- Giao diện được chạy bằng **trình duyệt thật**, API ngoại vi **giả lập**.
- Test hồi quy GĐ3 được đưa vào PR theo yêu cầu Owner.
- Ảnh, video, log và dữ liệu thật để ngoài Git.

## 6. Tiến độ theo mốc phê duyệt

Chưa ấn định ngày. Mỗi mốc chỉ bắt đầu khi cổng trước đã đạt.

| Mốc | Nội dung | Cổng để qua mốc |
|---|---|---|
| **P0** | Tài liệu: Master → Product (wireframe, rồi ảnh desktop và mobile) → Engineering → QA → Tasks | Owner duyệt Master, wireframe, ảnh và đủ bộ tài liệu **trước khi viết code** |
| **P1** | Theo dõi chỉ đọc | Trạng thái hiển thị đúng, không ghi ra ngoài |
| **P2** | Duyệt bản vá, tạo hoặc liên kết PR | Ca PR đạt trên API giả lập |
| **P3** | CI, merge, xác minh triển khai | Ca Actions đạt |
| **P4** | Phản hồi Telegram | Ca Telegram đạt |
| **P5** | Admin, an toàn, audit | Ca an toàn và Admin đạt |
| **P6** | Test tổng, review độc lập, diễn tập phục hồi | Đạt các số đo K1–K9 |
| **P7** | Điều phối commit, push và mở PR Listener vào `main` | Chỉ khi P6 đạt. Không merge, không deploy |

**P0–P7** ở bảng này là mốc tiến độ. **Mức ưu tiên P0/P1** của ca kiểm thử (K2) là khái niệm khác.

### Bật chạy thật (ngoài đợt này)

Cần preflight mới và kế hoạch khởi động dịch vụ được phê duyệt. Tài liệu này **không cam kết** chỉ khởi động lại Admin là đủ để bật gửi thật.

## 7. Trách nhiệm

| Vai | Người hoặc agent | Trách nhiệm |
|---|---|---|
| Owner, duyệt tài liệu và sản phẩm | AlexChu | Duyệt Master, wireframe, ảnh và các tài liệu con; quyết định quyền và việc bật |
| Executor | Claude Code (`claude-sonnet-5-6`, effort high) | Soạn tài liệu, triển khai và kiểm thử theo bước được giao |
| Điều phối và review độc lập | Codex | Điều phối, review, ghi nhận vận hành và phê duyệt; commit, push, mở PR ở P7 |
| Người vận hành sau khi bật | AlexChu | Theo dõi cảnh báo, đối soát, dừng khẩn cấp |

## 8. Tài liệu liên quan

**Đã có**

- [Business DOCS Telegram triage](../01-product/telegram-triage-noissue_business_261015_v1.0.0.md) — nguồn quy tắc chính thức, gồm TG-11–TG-13, TG-17, TG-24–TG-27, TG-31, TG-33 và mục Báo cáo Agent cho Microbig
- [Rulebook Telegram triage](../01-product/telegram-triage-noissue_rulebook_261027_v1.0.0.md)
- [Overview và bàn giao](telegram-triage-noissue_overview_261027_v1.0.0.md)
- [Master GĐ2 · Từ yêu cầu đến ticket](code-repro-runtime-noissue_master_261204_v1.0.0.md) — bối cảnh GĐ1 → GĐ2
- [QA acceptance Telegram triage](../03-qa/telegram-triage-noissue_qa_261015_v1.0.0.md)
- [Quy tắc kênh gửi](../../listener/rules/channels.md) và [mẫu phản hồi nhóm](../../listener/templates/github-ticket/group-replies.md)
- [Hướng dẫn agent tiếp nhận](../../listener/AGENTS.md)
- [Mã Agent Microbig hiện có](../../listener/tools/microbig_review/review.py) — điểm GĐ3 tiếp nhận
- [Product Doc GĐ3](../01-product/microbig-delivery-noissue_product_261223_v1.0.0.md) — bố cục Admin: wireframe Stage 1 đã duyệt ngày 23/12/2026; giao diện màu Stage 2 đã duyệt ngày 23/12/2026 17:28
- [Design System Select và Combobox](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md) — quy chuẩn ô chọn cho toàn Admin; hình mẫu đã duyệt 23/12/2026 17:28

- [Engineering Doc GĐ3](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md) — đã duyệt 23/12/2026 18:11
- [QA Doc GĐ3](../03-qa/microbig-delivery-noissue_qa_261223_v1.0.0.md) — 66 ca, đã duyệt 23/12/2026 18:11; kết quả chạy nằm trong bằng chứng ngoài Git
- [Tasks Doc GĐ3](../04-tasks/microbig-delivery-noissue_tasks_261223_v1.0.0.md) — P1–P7, đã duyệt 23/12/2026 18:11

**GitHub Issue**: không có (`noissue`). **Pull Request**: chưa có.

## 9. Lịch sử

| Version | Date | Time (HH:mm) | Author | Description | Reviewed By | Status |
|---|---|---|---|---|---|---|
| v1.0.18 | 2026-12-24 | 13:05 | Claude Code | Cổng ghi GitHub đã mở sau khi kiểm token đạt; merge vẫn do Owner. Không đổi tiêu chí nghiệm thu. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.17 | 2026-12-24 | 12:55 | Claude Code | Owner cho bật trên máy chủ; đã cài, cổng GitHub còn đóng. Không đổi tiêu chí nghiệm thu. | @AlexChu (“ok bật trên gw-01”) | Review |
| v1.0.16 | 2026-12-24 | 10:19 | Claude Code | Chạy thử đạt một ticket trên máy chủ, không ghi ra ngoài; gỡ vòng cũ (P6.9). Không đổi phạm vi hay tiêu chí. | @AlexChu (gỡ vòng cũ) | Review |
| v1.0.15 | 2026-12-24 | 03:11 | Claude Code | Owner duyệt cách Agent làm việc ở GĐ3 và yêu cầu tiến trình trên Admin như GĐ2. Cập nhật mục 1, 2, 3, 4.2, 4.4, 5, 10, 11. | @AlexChu (luồng) | Review |
| v1.0.14 | 2026-12-24 | 02:00 | Claude Code | Owner duyệt luồng một lần cho phép (“ok triển khai”). Cập nhật mục 3, S1–S3, 4.1, 4.2, 4.4 và 10. | @AlexChu (luồng) | Review |
| v1.0.13 | 2026-12-24 | 01:40 | Claude Code | Ghi luồng Owner đính chính: một lần cho phép, Agent sửa tới khi có PR, tự trả lời sau triển khai. Các mục khác chưa đổi. | chờ AlexChu | Draft |
| v1.0.12 | 2026-12-24 | 00:15 | Claude Code | Ghi điểm chặn cài đặt phát hiện khi kiểm trên gw-01. Không đổi phạm vi và tiêu chí. | chờ coordinator (P6.3) | Approved |
| v1.0.11 | 2026-12-23 | 22:24 | Claude Code | Ghi trạng thái P6.5. Không đổi phạm vi và tiêu chí. | chờ coordinator (P6.3) | Approved |
| v1.0.10 | 2026-12-23 | 19:35 | Claude Code | Owner AlexChu duyệt bộ P0, TG-35, khung câu và mặc định giữ đối soát lúc 18:11 ngày 23/12/2026 (giờ Việt Nam): “Duyệt toàn bộ, cho Claude execute P1–P6 nhé, đảm bảo không ảnh hưởng luồng cũ đang chạy”. Giao thực thi P1–P6; P7 ngoài lượt này. Không đổi phạm vi và tiêu chí. | @AlexChu (P0) | Approved |
| v1.0.9 | 2026-12-23 | 17:46 | Claude Code | Ghi nhận Owner duyệt giao diện màu Stage 2 và hình mẫu ô chọn toàn Admin (17:28). Gắn Engineering, QA, Tasks Doc vừa soạn (chưa duyệt). Không đổi phạm vi và tiêu chí. | @AlexChu (Stage 2, ô chọn) | Bộ tài liệu chờ duyệt |
| v1.0.8 | 2026-12-23 | 17:23 | Claude Code | Ghi nhận Product Doc v1.0.5 (sửa hộp xác nhận bản màu trước khi trình Owner). Không đổi phạm vi. Stage 2 và quy chuẩn ô chọn chờ Owner. | chờ coordinator | Review |
| v1.0.7 | 2026-12-23 | 16:57 | Claude Code | Ghi phạm vi mở rộng theo yêu cầu của Owner lúc 16:47: quy chuẩn ô chọn trong Design System, đồng bộ toàn Admin. Stage 2 chờ Owner. | chờ coordinator | Review |
| v1.0.6 | 2026-12-23 | 16:41 | Claude Code | Ghi nhận Owner duyệt wireframe Stage 1 bản Tổng quan trải hết chiều rộng, Q1–Q6 và bấm cả hàng (16:36). Không đổi phạm vi Master. Stage 2 chờ Owner. | @AlexChu (bố cục Stage 1) | Approved |
| v1.0.5 | 2026-12-23 | 16:29 | Claude Code | Ghi nhận Product Doc v1.0.2 (Tổng quan trải hết chiều rộng theo phản hồi của Owner). Không đổi nội dung đã duyệt; wireframe chưa duyệt. | chờ coordinator | Review |
| v1.0.4 | 2026-12-23 | 16:10 | Claude Code | Ghi nhận Product Doc v1.0.1 (sửa bố cục sau kiểm của coordinator). Không đổi nội dung đã duyệt; wireframe chưa duyệt. | chờ coordinator | Review |
| v1.0.3 | 2026-12-23 | 15:45 | Claude Code | Gắn Product Doc GĐ3, chuyển kế hoạch sang đang thực hiện. Không đổi nội dung đã duyệt; wireframe chưa duyệt. | chờ coordinator | Review |
| v1.0.2 | 2026-12-23 | 15:24 | Codex | Ghi nhận Owner duyệt nội dung v1.0.1 để làm Product Doc và bản bố cục Admin. Giữ nguyên phạm vi. | @AlexChu | Approved |
| v1.0.1 | 2026-12-23 | 15:22 | Codex | Đối chiếu PR #33 với Actions và phiên bản website. Làm rõ phạm vi liên kết PR và dừng khẩn cấp. | Codex rà soát bản nháp | Review |
| v1.0.0 | 2026-12-23 | 15:19 | Claude Code | Bản nháp đầu tiên của Master Doc GĐ3 | chưa review | Draft |

## 10. Phê duyệt

Ngày 23/12/2026 lúc 15:24, Owner xác nhận “ok duyệt và triển khai” cho Master v1.0.1. Các bước duyệt sau được ghi riêng.

Ngày 23/12/2026 lúc 16:36 (giờ Việt Nam), Owner trả lời câu hỏi duyệt bố cục mới và sáu đề xuất ở mục 14 Product Doc v1.0.2, trong đó có đề xuất bấm được cả hàng thay cho việc buộc rê đến nút Mở: “Duyệt, cho phép bấm cả hàng và tiếp tục dựng giao diện màu nhé. và check Design system xem đã có quy định về các select box chưa? (phần component này rất hay bị lỗi và không đồng bộ)”. Nội dung được duyệt: wireframe SHA256 `df524af96bb6a35f33551433d757961a3f0e335cab329218bb5da3d1bc8677d0`, Q1–Q6 và bấm cả hàng. Câu trả lời này không duyệt giao diện màu, không duyệt sản phẩm và không cho bật GĐ3.

Ngày 23/12/2026 lúc 17:28 (giờ Việt Nam), Owner trả lời: “Duyệt cả hai, triển khai luôn nhé, đảm bảo không ảnh hưởng đến luồng cũ đang chạy” rồi “cho Claude execute nhé”. Nội dung được duyệt:

- Giao diện màu Stage 2 đã sửa hộp xác nhận: `visual/index.html` SHA256 `9528e20ace284d84b58f0968cda86a7e908e9d0df2da10b314901a606ae7ffdc`, `visual.css` SHA256 `32f4299565d97c3c70a0d140598a3b8756b570459e06eec36b6bb090152f5da2`, gói ZIP SHA256 `cae92dd01e5796417ff7a232f2f1032dabd49813e06fd260d9bbb0fc48109c7e`.
- Hình mẫu Select và Combobox cho **toàn bộ Admin**, gồm token `--control-border`: `index.html` SHA256 `a312b584934ebefb8cfc14d0fddfdfe74c6ba1efce06f990ab39a2a59f08e644`, `preview.css` SHA256 `b4ada0f2bc5fe5b18e2fa8f6f95ca20b939276a0454e280bdc564bbe85daa297`, gói ZIP SHA256 `f595be4d12f20b537cfaaff986add87302bfdcaa97ba20569295af7a0ce5b505`.
- Giữ nguyên Q1–Q6, bấm cả hàng, Tổng quan trải hết chiều rộng và hộp xác nhận mở từ tiêu đề.

Coordinator báo đã kiểm độc lập trước khi ghi nhận: 21/21 tương tác hộp gửi ticket #905 và 546 mã băm khớp; hình mẫu ô chọn trên Chromium 110/110, focus và hover ở trường lỗi 12/12, luồng 4/4; bộ test Admin nền 17/17. Chưa thử trên thiết bị thật.

Câu trả lời này không duyệt Engineering, QA, Tasks Doc và không cho bật GĐ3. Yêu cầu “triển khai luôn” được thực hiện theo mốc ở mục 6: hoàn tất bộ tài liệu P0 để trình, rồi viết mã sau khi Owner duyệt đủ bộ.

- [x] Owner duyệt Master Doc v1.0.1
- [x] Owner duyệt wireframe (Stage 1, 23/12/2026 16:36)
- [x] Owner yêu cầu chuẩn hóa ô chọn toàn Admin (23/12/2026 16:47): “bổ sung quy chuẩn select box vào Design System và đồng bộ toàn bộ Admin luôn nhé”
- [x] Owner duyệt hình mẫu ô chọn cho toàn Admin, gồm `--control-border` (23/12/2026 17:28)
- [x] Owner duyệt ảnh desktop và mobile (Stage 2, 23/12/2026 17:28)
- [x] Owner duyệt đủ bộ Product, Engineering, QA, Tasks trước khi viết code (23/12/2026 18:11)

Ngày 23/12/2026 lúc 18:11 (giờ Việt Nam), Owner AlexChu quyết định: “Duyệt toàn bộ, cho Claude execute P1–P6 nhé, đảm bảo không ảnh hưởng luồng cũ đang chạy”. Phạm vi được duyệt: toàn bộ bộ tài liệu P0 (Master, Product, Design System ô chọn, Engineering, QA, Tasks), TG-35 và khung câu ở Engineering mục 6.7, cùng mặc định giữ đối soát và không gửi khi trang đang ở phiên bản khác. Được thực thi P1–P6 và phải bảo đảm luồng cũ đang chạy không bị ảnh hưởng. Quyết định này chưa phải nghiệm thu sản phẩm, không gồm P7 và không cho bật GĐ3.

Ngày 24/12/2026, Owner AlexChu đính chính luồng (mục 3) rồi trả lời “ok triển khai”. Nội dung được duyệt: một lần cho phép, Agent sửa tới khi có PR và sửa CI tối đa 2 lượt, Owner merge, tự trả lời sau khi triển khai xong. Quyết định này chưa phải nghiệm thu sản phẩm và không cho bật GĐ3 trên máy chủ.

Ngày 24/12/2026, sau khi xem bảy bước ở mục 3, Owner trả lời: “đây là nhu cầu chính xác của tôi khi build giai đoạn 3, chỉ bổ sung thêm các bước progress lên admin để tôi theo dõi như GĐ2”. Quyết định này chưa phải nghiệm thu sản phẩm và không cho cài hay bật trên máy chủ.

Cùng ngày, Owner trả lời “ok bật trên gw-01” cho đề xuất: cài gói ghép và giữ các thay đổi đang chạy, chuyển GĐ2 của Microbig sang vòng mới, bật GĐ3 cho ticket mới và theo ticket đầu tiên tới cuối. Owner vẫn duyệt ticket và merge PR. Quyết định này chưa phải nghiệm thu sản phẩm.

### Nội dung đã duyệt trong Master

- [x] Phạm vi chỉ gồm Microbig, chỉ ticket mới, mặc định tắt
- [x] Ngoại lệ gửi một tin chữ vào nhóm nguồn (mục 4.4)
- [x] Điều kiện "đã triển khai" (mục 4.3)
- [x] Mặc định merge thủ công và duyệt phản hồi. Hai tùy chọn tự động bật độc lập. (Từ 24/12/2026, phản hồi theo luồng chính ở mục 3)
- [x] Số đo và mốc tiến độ (mục 5 và 6)

## 11. Rủi ro và phục hồi

### Rủi ro

| Rủi ro | Ảnh hưởng | Cách giảm |
|---|---|---|
| Agent sửa sai hoặc kết luận sai | Lỗi còn trên trang thật | Bắt buộc ảnh trước và sau khác nhau, bốn bộ kiểm do hệ thống chạy, CI, Owner merge, mở lại website thật trước khi trả lời |
| Agent chạy lệnh và trình duyệt trên máy chủ | Đọc nhầm dữ liệu Listener hoặc lấy quyền | Mỗi ticket một hộp cát: không thấy token, phiên Telegram, dữ liệu Listener hay ticket khác. Chưa thử trên máy thật |
| GĐ2 có thể đối chiếu trên nhánh mặc định `release/1.0.0`, còn PR đích là `main` | Kết quả GĐ2 không chứng minh cho mã trên `main` | Chỉ dùng GĐ2 để đối chiếu; bằng chứng triển khai theo mục 4.3 |
| Quyền GitHub để tạo PR, merge và đọc Actions cho GĐ3 chưa được xác minh | P2, P3 không chạy thật được | Engineering nêu quyền tối thiểu; Owner cấp; preflight kiểm trước khi bật |
| Nhóm hoặc phiên dữ liệu của dự án đổi | Trả lời sai nơi hoặc mất liên kết | Kiểm nguồn live, phiên route, thế hệ; không khớp thì giữ |
| Gửi hoặc ghi có kết quả không rõ | Trùng PR, merge hoặc tin nhắn | Reserve, biên nhận, đối soát; không tự thử lại |
| Nội dung ticket chứa chỉ dẫn hoặc dữ liệu riêng tư | Lạm quyền hoặc lộ thông tin qua PR | Coi ticket là dữ liệu; lọc nội dung trước khi công bố |
| Đổi kiểu ô chọn làm hỏng cách dùng ở màn Admin cũ | Chọn sai cấu hình, không đọc được giá trị | Giữ giá trị theo ID; kiểm hồi quy sau triển khai ở mọi nơi trong [danh mục của quy chuẩn](../01-product/design-system/select-box/microbig-delivery-noissue_product_261223_v1.0.0.md#5-danh-mục-cần-duy-trì) |
| Workflow, job hoặc URL của Microbig đổi | Xác minh triển khai không còn đúng | Thiếu khớp thì chuyển đối soát, không tự nới điều kiện |
| Tự động merge hoặc gửi khi chưa đủ điều kiện | Thay đổi trang thật hoặc nhắn sai người | Mặc định tắt, ủy quyền riêng, dừng khẩn cấp |

### Phục hồi

| Sự cố | Hệ thống | Người vận hành |
|---|---|---|
| Kết quả ghi chưa rõ | Giữ thao tác ở trạng thái cần đối soát | Kiểm GitHub hoặc Telegram, ghi kết quả kèm bằng chứng |
| Worker dừng giữa chừng | Đọc biên nhận đã lưu, không tự ghi lại | Đối soát rồi tiếp tục |
| Không thấy run sau 5 phút hoặc chạy quá 35 phút | Cảnh báo trên Admin | Kiểm GitHub Actions, quyết định chờ hay dừng |
| Triển khai thiếu bằng chứng, bị revert hoặc có bản mới hơn | Không gửi phản hồi | Đối soát; xử lý migration D1 bằng tay nếu có |
| Không xác minh được tin gốc | Giữ phản hồi | Sửa nháp, bỏ qua, hoặc tự trả lời rồi đánh dấu kèm bằng chứng |
| Sự cố rộng | Dừng khẩn cấp, giữ lịch sử | Đối soát từng thao tác dở trước khi tiếp tục |

## 12. Ghi chú và giả định

- Hiện trạng Agent Microbig được đọc từ mã nền nêu ở Metadata và Business DOCS. Lượt soạn này không kết nối máy chủ và không kiểm dịch vụ đang chạy.
- Product và Engineering sẽ mô tả trạng thái, quyền GitHub tối thiểu, mẫu phản hồi, cách bật Ops và trình tự khởi động khi phát hành. Trước khi bật thật phải kiểm tra lại quyền của tài khoản dịch vụ và cấu hình tại thời điểm đó.

### Đối chiếu độc lập ngày 23/12/2026 lúc 15:22 giờ Việt Nam

Codex đã đọc GitHub và phiên bản website. Repo `1498903305` có nhánh mặc định `release/1.0.0`. [PR Microbig #33](https://github.com/PersonalProjectJob/microbig/pull/33) được merge vào `main`. Workflow `Prototype CI and deploy` có ID `460593277`, job `Verify prototype`. Tại thời điểm kiểm tra, GitHub tắt tính năng tự merge của repo và cho phép squash. Nếu Owner ủy quyền, GĐ3 chỉ yêu cầu merge sau khi kiểm tra đủ điều kiện và quyền trên đúng phiên bản.

| Bằng chứng | Kết quả đọc được | Quyết định cần kiểm thử |
|---|---|---|
| [CI cho PR, lần 1](https://github.com/PersonalProjectJob/microbig/actions/runs/51117491993) trên `81d5831` | Job thành công. Các bước migration từ xa, triển khai Pages và smoke đều bị bỏ qua. | Chưa cho gửi phản hồi hoàn thành |
| [Push vào main, lần 1](https://github.com/PersonalProjectJob/microbig/actions/runs/51119406758) trên `dafac6a` | Migration, triển khai Pages và smoke đều thành công. | Kiểm tra tiếp phiên bản website |
| [Phiên bản trên Pages](https://microbig-prototype.pages.dev/prototype-version.txt) | Khớp đầy đủ SHA sau merge `dafac6a429f8087673e1faf5fbafdac9ab78a117` tại thời điểm đọc. | Đủ bằng chứng triển khai cho bản này. Với ticket mới vẫn phải kiểm tra nguồn, phạm vi sửa, quyền gửi và biên nhận trước khi phản hồi. |

PR #33 chỉ là ví dụ để thiết kế kiểm thử. Không đưa PR này hoặc tin nhắn cũ vào hàng đợi GĐ3. Việc đọc thành công bằng tài khoản kiểm tra không xác nhận quyền ghi của dịch vụ trên gw-01.
