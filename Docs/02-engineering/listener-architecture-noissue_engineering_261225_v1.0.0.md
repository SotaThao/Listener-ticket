---
type: doc
title: "Kiến trúc hiện tại của Listener-ticket và đề xuất"
status: draft
area: platform
created: 2026-12-25
owner: AlexChu
---

# Kiến trúc hiện tại của Listener-ticket và đề xuất

Khảo sát trên `main` tại commit `a012d63` (25/12/2026). Phần Admin ở mục 5 được phân tích thêm cùng ngày. Mục 6 và 7.6 đã cập nhật theo commit `7c669d2` cùng ngày, sau khi tách `rules_intake.py`. Bản có hình, bấm được: [listener-architecture-noissue_engineering_261225_v1.0.0.html](listener-architecture-noissue_engineering_261225_v1.0.0.html).

Khảo sát chỉ đọc mã, tài liệu và unit trong repo. Riêng phần Admin có đối chiếu đoạn chọn model của GĐ2 Nexora với bản đang chạy trên `gw-01`.

## 1. Tóm tắt

Hệ thống biến tin nhắn trong nhóm Telegram thành GitHub issue, cho Agent kiểm chứng issue đó, và với Microbig thì đi tiếp tới bản sửa đã lên website.

- **GĐ1 · Ghi ticket.** Listener đọc tin, phân loại, tạo hoặc bổ sung issue. Dùng cho mọi dự án.
- **GĐ2 · Tái hiện.** Agent mở website thật, chụp ảnh, tìm nguyên nhân rồi cập nhật chính issue đó. Có một vòng cho Nexora và một vòng cho Microbig.
- **GĐ3 · Sửa và giao.** Agent sửa mã, hệ thống tạo PR, xác minh bản đã lên và trả lời tin gốc. Chỉ có ở Microbig.

Phần chắc nhất là các lần ghi ra ngoài: giữ chỗ trước, ghi sau, lưu biên nhận, không tự thử lại khi chưa rõ kết quả.

Phần cần sửa trước là GĐ2 của Nexora: Agent chạy lệnh shell không có hộp cát, trong khi Microbig đã có. Chi tiết ở [mục 7](#7-đề-xuất).

## 2. Đường đi của một yêu cầu

```mermaid
flowchart LR
    A["Người báo việc nhắn trong nhóm"] --> B["GĐ1: đọc và phân loại"]
    B --> C["GĐ1: tạo issue"]
    C --> D["GĐ2: tái hiện, chụp ảnh"]
    D --> E{"Owner duyệt"}
    E --> F["GĐ3: Agent sửa và kiểm"]
    F --> G["GĐ3: tạo PR, chờ CI"]
    G -->|"CI lỗi, tối đa 2 lượt"| F
    G --> H{"Owner merge"}
    H --> I["GĐ3: xác minh bản đã lên"]
    I --> J["GĐ3: trả lời tin gốc"]
```

Nexora dừng sau bước tái hiện. Các bước từ Owner duyệt trở đi chỉ có ở Microbig, nơi Owner làm đúng hai việc: duyệt đề xuất và merge PR.

Hệ thống chỉ coi là đã triển khai khi đủ năm bằng chứng: commit nằm trên `main`, đúng lượt chạy workflow, job kiểm đạt, bước triển khai và bước smoke đều chạy đạt, phiên bản trên website khớp commit.

## 3. Các tiến trình trên máy chủ

| Tiến trình | Tài khoản | Việc | Gọi ra ngoài |
|---|---|---|---|
| `tg-triage` | `tglistener` | Listener: giữ phiên Telegram duy nhất, phân loại, ghi issue, gửi câu trả lời GĐ3 | Telegram, GitHub, model |
| `tg-triage-admin` | `tglistener` | Trang Admin, chỉ mở qua loopback hoặc Tailscale | Không |
| `tg-triage-secretd` | root | Nơi duy nhất Admin nhờ để đổi key | Dịch vụ cần kiểm key |
| `tg-triage-codex-app@` | `codexapp` | Chuyển tiếp câu hỏi của GĐ1 tới Codex App Server, có lọc | Codex |
| `tg-vendor-chat@` | `tglistener` | Hỏi vendor đã chọn cho GĐ1 và Code Repro, làm model chính hoặc dự phòng | Vendor đã kết nối |
| `tg-gd2-native` | `tglistener` | GĐ2 của Nexora | GitHub, website Nexora, model |
| `microbig-gd2` | `tglistener` | GĐ2 của Microbig, trong hộp cát | GitHub, website Microbig, model |
| `microbig-review` | `tglistener` | Ghép kết quả GĐ2, quyết định của Owner và việc giao cho GĐ3. Chạy theo timer | GitHub, chỉ đọc |
| `microbig-gd3` | `tglistener` | Agent sửa mã, sửa theo CI, kiểm lại website thật, trong hộp cát | GitHub, website Microbig, model |
| `tg-triage-delivery-intake` | `tglistener` | Chép dữ kiện cần thiết sang GĐ3, mỗi phút | Không có mạng |
| `tg-triage-delivery` | `tgdelivery` | Commit, tạo PR, merge, theo dõi Actions, cấp phép trả lời. Không gọi AI | GitHub, website Microbig |
| `tg-triage-code-sync`, `tg-triage-codegraph-index` | `startechai`, `codegraphindex` | Cập nhật mã Nexora mỗi 8 giờ và dựng chỉ mục mã | GitHub (chỉ code-sync) |

Tiến trình phụ: `tg-gd2-codex-auth` cấp cho GĐ2 và GĐ3 bản đăng nhập Codex đã bỏ refresh token. `microbig-vendors` xử lý việc kết nối vendor từ Admin.

Các tiến trình trao đổi qua tệp, SQLite và socket cục bộ. Không có hàng đợi riêng như Redis hay RabbitMQ.

## 4. Bên trong GĐ1

1. **Gom tin.** Chờ nhóm ngừng nhắn 60 giây, tối đa 120 giây (giá trị trong cấu hình mẫu).
2. **Lọc bằng mã.** Tin xã giao, tin chỉ có link, nhờ review PR và tin đùa bị loại trước khi gọi model.
3. **Hỏi model.** Có hai chế độ. `propose` (mặc định): model chỉ trích dữ kiện, mã áp bảng luật. `decide`: model đề xuất quyết định, mã kiểm bằng chứng và quyền.
4. **Ra một trong sáu trạng thái.** Bảng luật nằm trong [listener/rules/](../../listener/rules/README.md), nạp một lần lúc khởi động. Thiếu hoặc sai một file thì bot không chạy.
5. **Ghi và báo.** Tạo issue, gửi link vào nhóm xử lý, tạo thư mục ticket cho GĐ2.

| Trạng thái | Nghĩa | Bot làm gì |
|---|---|---|
| `READY` | Việc đủ rõ | Tạo issue |
| `APPEND` | Reply vào ticket đang mở | Bổ sung vào ticket đó |
| `NEED_INFO` | Là việc nhưng thiếu thông tin | Hỏi trong nhóm xử lý |
| `MEDIA_ONLY` | Chỉ có ảnh hoặc tệp | Im lặng, chờ thêm chữ |
| `CHAT` | Không phải việc | Bỏ qua |
| `HOLD` | Model lỗi hoặc hết hạn mức | Giữ lại, thử lại tối đa 3 lần rồi báo Owner |

Mỗi dự án thêm vào có repo, hàng đợi và CSDL riêng, nhưng dùng chung một phiên Telegram.

### Khi model chính không trả lời được

| Nơi dùng | Hành vi |
|---|---|
| GĐ1 | Hết hạn mức thì chuyển sang lựa chọn dự phòng trên Admin: một hãng khác hãng chính |
| GĐ2, mọi dự án | Mọi lỗi của model chính đều chuyển sang model dự phòng trên Admin. Cả hai hết hạn mức thì chờ và tự chạy lại, không trừ lượt |
| GĐ3 | Lỗi hoặc hết hạn mức thì model dự phòng làm lại trên bản mã sạch. Hết giờ thì dừng |

GĐ2 và GĐ3 dùng một bộ model cho mọi dự án. Bật, tắt từng giai đoạn theo dự án nằm ở menu **Dự án**. GĐ2 của Nexora chuyển sang bộ chung khi Owner lưu bộ này lần đầu.

Mọi giai đoạn chọn được model của Codex, Claude, Antigravity hoặc một trong 280 nhà cung cấp trong danh mục, kết nối bằng khóa API.

## 5. Dữ liệu và quyền

| Nơi lưu | Nội dung | Ai ghi |
|---|---|---|
| `/var/lib/agentfleet/tg/triage.sqlite3` | Tin, quyết định, issue, chi phí của luồng chính | Listener |
| `…/tg/projects/<mã>/triage.sqlite3` | Như trên, riêng từng dự án thêm vào. Admin đọc gộp với luồng chính | Listener |
| `/data/agentfleet/gd2/` | Thư mục ticket: yêu cầu, ảnh gốc, bằng chứng, `RESULT.md` | Listener, các vòng GĐ2 |
| `/var/lib/microbig-review/` | Báo cáo, quyết định của Owner, việc giao cho Agent, token GĐ2 và GĐ3 | `microbig-review`, `microbig-gd2`, `microbig-gd3`, Admin |
| `/var/lib/microbig-delivery/` | Lệnh, quyền, CSDL giao hàng, giấy phép gửi, biên nhận | Mỗi thư mục con có một bên ghi |
| `/etc/tg-triage/secrets/` | Key GitHub, Telegram, model | `secretd` hoặc CLI của root |

**Token GitHub ở ba nơi:** key chính của Listener (GĐ2 Nexora dùng chung), token của Microbig trong hồ sơ dự án, và token của tiến trình giao hàng. Tài liệu ghi hai token sau dùng chung một giá trị từ 24/12/2026.

`tg-triage-delivery.service` tự mô tả là nơi duy nhất ghi GitHub. Điều đó đúng với commit, PR và merge. Issue, comment và ảnh bằng chứng vẫn do GĐ1, GĐ2 và `microbig-gd3` ghi.

### Hộp cát của Agent

| | GĐ2 Nexora | GĐ2 và GĐ3 Microbig |
|---|---|---|
| Hộp cát | Không | `bwrap`, xóa sạch biến môi trường |
| Agent thấy key và phiên Telegram | Không có gì trong repo chặn | Không |
| Thư mục được ghi | Theo quyền của `tglistener` | Chỉ thư mục việc đang làm |

### Admin: nhóm trang Tài nguyên & Cài đặt

Sáu mục trong menu là một trang `#secrets`, lọc theo nhóm. Khi bấm lưu, thay đổi đi theo một trong bốn đường, mỗi đường có người ghi và nơi lưu riêng.

| Đường ghi | Mục trên trang | Ai ghi | Nơi lưu | Vào Lịch sử thay đổi |
|---|---|---|---|---|
| 1. `secretd` | Key & Secrets, Tài khoản Codex, và ba thẻ ở AI & Model: Assistant, Dự phòng, Code Repro | Tiến trình root | `/etc/tg-triage/secrets/`; đăng nhập Codex ở `/var/lib/tg-triage-codex` | Có, kèm thông báo Telegram |
| 2. Listener | Dự án | Bot, qua `projects.sock`. Bot dừng thì không sửa được | `…/tg/project-routes.json` | Không |
| 3. Admin tự ghi | AI & Model: Agent Microbig | Trang Admin | `/var/lib/microbig-review/decisions/microbig-models.json` | Không, chỉ giữ một bản trước |
| 4. `microbig-vendors` | AI & Model: Kết nối vendor | Tiến trình root, chạy khi được gọi | `/data/agent-vendors/` | Không, chỉ có trong journal của máy chủ |

**Điểm tốt nên giữ**

- Admin không có Internet và không tự ghi được key. Lưu thay đổi phải nhập lại mật khẩu.
- Key và model được kiểm tra trước khi ghi, ghi lỗi thì trả bản cũ.
- Không gỡ được vendor khi phần Dự phòng hoặc Agent Microbig còn dùng nó.

**Mỗi lựa chọn model áp dụng cho đâu**

| Thẻ trên trang | GĐ1 | GĐ2 Nexora | GĐ2 và GĐ3 Microbig |
|---|---|---|---|
| Assistant | Có | **Có, trang không ghi** | Không |
| Dự phòng khi App Server hết hạn mức | Có | **Không** | Không |
| Agent Microbig | Không | Không | Có |
| Code Repro | Chỉ tính năng Code Repro của bot | Không, trừ worker Python cũ | Không |

**Điểm lệch**

1. **Model của Nexora bị ẩn.** `gd2-runner.mjs` đọc `assistant-models`, nên đổi model Assistant cũng đổi model GĐ2 Nexora. Phần Dự phòng thì nó không đọc: dù Owner chọn "Chờ App Server", mọi lỗi Codex vẫn chuyển ticket sang DeepSeek. Bản đang chạy trên `gw-01` cũng vậy (kiểm 25/12/2026).
2. **Lịch sử thiếu ba trong bốn đường.** Chuyển dự án sang Ghi ticket thật, đổi token dự án, đổi model Microbig, kết nối và gỡ vendor đều không hiện. Trang chỉ cho xem 10 dòng mới nhất. Cột "Người thay" là mã phiên đăng nhập, vì cả hệ thống dùng chung một mật khẩu.
3. **Token GitHub nằm ngoài trang Key.** Token riêng của dự án ở `project-routes.json`, token giao hàng ở `/etc/tg-delivery/github-token`. Cả hai không hiện ở Key & Secrets, nên không ai được nhắc khi sắp hết hạn.
4. **Một câu đã sai.** Trang ghi đăng nhập vendor "chỉ Agent Microbig dùng", nhưng từ PR #102 phần Dự phòng của GĐ1 cũng dùng được.
5. **Tổng quan mới có năm ô:** GitHub, tài khoản Codex, Code Repro, mật khẩu Admin, phiên Telegram. Chưa có dự án, vendor và Agent Microbig.

### Admin: cách chia menu Tài nguyên & Cài đặt

Menu đang chia theo loại kỹ thuật (tài khoản, model, key). Owner lại nghĩ theo việc, nên một việc thường nằm ở nhiều nơi.

| Việc của Owner | Phải vào |
|---|---|
| Thêm đăng nhập AI | Codex: "Tài khoản Codex". Claude, Antigravity và hãng khác: "AI & Model" |
| Đổi AI cho Microbig | "AI & Model" cho model và vendor, "Tài khoản Codex" cho đăng nhập Codex |
| Thay token GitHub của Microbig | "Dự án" cho token riêng, và máy chủ cho token giao hàng. "Key & Secrets" chỉ có token của bot |
| Bật, tắt GĐ3 hay tự merge | Không có trong nhóm này. Nằm ở Báo cáo Agent, khu "Cấu hình & lịch sử" |
| Xem ai đã đổi gì | "Lịch sử thay đổi" và lịch sử riêng của GĐ3 |

**Từng mục**

| Mục | Đang chứa | Nhận xét |
|---|---|---|
| Tổng quan | Năm ô tình trạng, rồi **toàn bộ thẻ của năm mục kia** | Trùng lặp. Dài 3,9 màn hình trên máy tính, 7,4 trên điện thoại |
| Dự án | Repo, nhóm Telegram, nhóm Ops, token riêng, chế độ | Rõ nhất. Chưa cho biết dự án dùng model nào và GĐ3 đang bật hay tắt |
| Tài khoản Codex | Đăng nhập Codex, dùng chung cho mọi giai đoạn | Cùng loại với vendor nhưng tách trang |
| AI & Model | Đăng nhập vendor và bốn nhóm chọn model | Lẫn hai việc: kết nối hãng, và chọn ai dùng model nào |
| Key & Secrets | GitHub, mật khẩu Admin, phiên Telegram; các key còn lại nằm trong mục thu gọn "Key khác" | Mật khẩu và phiên Telegram chỉ xem, đổi bằng lệnh trên máy chủ |
| Lịch sử thay đổi | 10 dòng mới nhất từ `secretd` | Thiếu ba đường ghi còn lại và GĐ3 |

**Ba điểm dễ gây nhầm**

1. **Cảnh báo dẫn sai chỗ.** Dải "key sắp hết hạn" mở Tổng quan, không mở đúng key cần thay.
2. **Nhãn dự án không có tác dụng ở đây.** Chọn Microbig thì nhãn vẫn hiện trên các trang cài đặt, nhưng tài khoản Codex, key và model GĐ1 áp dụng cho cả hệ thống.
3. **Tên chồng nhau.** Có hai trang "Tổng quan" (ở đây và ở Báo cáo Agent). "Key & cấu hình", "Key & Secrets" và "Key & tài khoản" cùng xuất hiện trong một nhóm.

### Admin: liên kết giữa các trang

Khảo sát ngày 25/12/2026 bằng cách bấm trên giao diện thật: chạy `admin.py` ở commit `7c669d2` với dữ liệu mẫu, mở bằng Edge ở bề ngang 1440 và 390 px. Không đăng nhập vào bản đang chạy trên `gw-01`.

| Đang xem | Có địa chỉ riêng | Tải lại trang thì | Đi tiếp được tới |
|---|---|---|---|
| Một batch | Không | Về batch đầu danh sách | Lượt, ticket GitHub |
| Một lượt | Có, `#run-<số>` | Giữ đúng lượt, mất bộ lọc | Ticket GitHub |
| Chi phí | Chỉ có trang | Về 7 ngày, tất cả giai đoạn | Lượt, ticket GitHub |
| Một báo cáo Agent, một khu vực GĐ3 | Không | Về khu Tổng quan | Ticket GitHub |
| Một mục cài đặt | Có, `#secrets/<mục>` | Giữ đúng mục | Tài khoản Codex, từ thẻ vendor |
| Dự án đang xem | Không | Về "Tất cả dự án" | Batch, qua nút Theo dõi |

**Đang tốt.** Cả mười mục menu mở đúng trang và sáng đúng mục. Link sâu vẫn giữ sau khi đăng nhập. Nút lùi và tiến chạy đúng giữa batch, lượt và chi phí. Lượt không tồn tại có báo rõ. Không có lỗi JavaScript trong lúc bấm.

**Điểm lệch, nặng trước**

1. **Chi phí không theo dự án đang chọn.** Chọn Microbig, trang vẫn hiện nhãn "Microbig" nhưng số tiền và bảng ticket là của mọi dự án. Trong mẫu thử, menu đếm 8 lượt, còn trang Chi phí cộng 16 lượt. Báo cáo Agent cũng vậy: chọn Nexora vẫn thấy ticket Microbig dưới nhãn dự án Nexora.
2. **Báo cáo Agent không có địa chỉ.** Không gửi được link "duyệt ticket này". Mở một ticket rồi bấm lùi thì rời luôn trang Báo cáo Agent thay vì về danh sách. Điều này dễ gặp nhất trên điện thoại.
3. **Các trang nối nhau bằng GitHub.** Batch, lượt, chi phí và báo cáo cùng nói về một ticket, nhưng không trang nào mở thẳng báo cáo Agent của ticket đó, và báo cáo không dẫn về batch hay lượt.
4. **Trang cài đặt mở ra ở giữa.** Các mục dùng chung một vùng cuộn. Cuộn xuống ở Tổng quan rồi bấm AI & Model thì tiêu đề nằm ngoài màn hình.
5. **Địa chỉ sai không báo gì.** `#secrets/foo` hay `#agent-reports/47` đều hiện trang batch, còn thanh địa chỉ giữ nguyên.
6. **Lệch nhỏ.** Menu ghi "Tổng quan", trang ghi "Key & cấu hình". Tab trình duyệt luôn là "Listener Admin". Link ticket mở tab mới ở Chi phí và Báo cáo, nhưng thay luôn trang Admin ở batch và lượt.

### Admin: trải nghiệm sử dụng

Cũng thử trên bản dựng với dữ liệu mẫu (30 batch, 90 lượt, 6 báo cáo): đi theo việc thật và đo mười trang ở máy tính, điện thoại, giao diện sáng và tối.

| Việc của Owner | Kết quả thử | Đánh giá |
|---|---|---|
| Biết có ticket đang chờ mình | Đăng nhập xong vào trang batch. Menu Báo cáo Agent không có số đếm, màn hình không nhắc gì | Yếu |
| Trả lời một ticket | Ba lần bấm tới ô trả lời, có câu soạn sẵn. Chữ đang gõ còn nguyên khi tự làm mới, đổi trang, hết phiên | Tốt |
| Tìm batch bị lỗi | Mỗi dòng chỉ có tên nhóm, mã và số tin. Không có giờ, kết quả, nội dung, bộ lọc hay ô tìm | Yếu |
| Đổi model | Trang có bốn ô mật khẩu và mười nút kiểm tra, lưu, quay về. Rời trang thì mất lựa chọn, không báo | Yếu |
| Xem chi phí trên điện thoại | Dài 19 màn hình, vì 90 lượt xếp thành thẻ | Yếu |
| Dừng khẩn cấp | Luôn hiện ở Báo cáo Agent, nói rõ hậu quả, cần mật khẩu | Tốt |
| Mất kết nối | Báo rõ và giữ dữ liệu cũ. Ô "Bot: Đang chạy" vẫn xanh | Khá |

**Số đo**

- Tương phản chữ đạt chuẩn AA ở phần nhìn thấy đầu tiên của cả mười trang, sáng và tối. Bộ đo đã được thử với chữ cố tình làm mờ.
- Không trang nào tràn ngang ở 390 px. Mọi nút và ô nhập đều có tên cho trình đọc màn hình, viền focus luôn hiện.
- Link trong bảng Chi phí chỉ cao 16 px, khó bấm trên điện thoại. Các nút khác trên điện thoại hầu hết cao từ 44 px.
- Dùng bàn phím phải bấm Tab 14 đến 15 lần mới vào nội dung, chưa có link bỏ qua menu.

**Điểm nhỏ**

- Không có nút Đăng xuất, dù máy chủ đã có `/api/logout`. Phiên mặc định kéo dài 12 giờ.
- Số cạnh "Nhật ký lượt" là số lượt đã tải, tối đa 50 ở trang đầu, không phải tổng.
- Ô "Cảnh báo Admin" tô đỏ cả khi bằng 0.
- READY, NEED_INFO và HOLD để nguyên tiếng Anh, trong khi phần còn lại là tiếng Việt.

## 6. Quy mô mã

| Phần | Số đo |
|---|---|
| Gói Python `tg_triage` | 155 module, 68.696 dòng |
| Vòng Agent Node (`listener/gd2-native`) | 2.855 dòng `.mjs`, chưa tính test |
| Test Python | 204 file trong `listener/tests` |
| File lớn nhất | `admin_static/app.js` 9.316 dòng, `admin.py` 3.057, `rules_pending_store.py` 2.692 |
| Hàm dài nhất | `_process_batch_inner` trong `rules_batch.py`, 648 dòng |
| Vòng phụ thuộc | 97 module nằm trong một vòng nếu tính cả import đặt trong hàm. Ở cấp đầu file chỉ có một vòng: `rules_effects` với `rules_lifecycle` |

### Admin: từng thao tác trong Tài nguyên & Cài đặt

Làm các thao tác chính trên giao diện thật của `7c669d2`, phần cài đặt trả lời bằng dữ liệu giả lập, gồm cả nhập sai mật khẩu, lỗi và lúc đang chờ. Chưa thử hết: chuyển và đăng nhập lại tài khoản, khôi phục key và model, bật ghi ticket thật. Dự án, Tài khoản Codex, Key và AI & Model được thử thêm ở khổ điện thoại 390 px.

| Trang | Làm tốt | Vướng |
|---|---|---|
| Tổng quan | Ô "Sắp hết hạn" đổi màu, bấm vào tới đúng thẻ key | Dải cảnh báo mở Tổng quan, không mở key |
| Dự án | Sai mật khẩu vẫn giữ cả form. Lỗi repo nói rõ nguyên nhân | Bấm Làm mới thì mất form. Form sửa nằm dưới dự án khác |
| Tài khoản Codex | Rời trang lúc chờ mã thiết bị, quay lại vẫn còn mã | Sai mật khẩu thì form đóng, mất tên vừa gõ |
| AI & Model | Sai mật khẩu vẫn giữ lựa chọn và form vendor | Bị khóa khi form key đang mở. Trên điện thoại, nút đăng nhập vendor bị che |
| Key & Secrets | Báo từng bước. Rời trang lúc đang thay, quay lại vẫn theo dõi được | Sai mật khẩu thì mất key vừa dán |
| Lịch sử thay đổi | Kết quả viết bằng câu dễ hiểu | Không cho biết đổi sang tài khoản hay model nào |

**Lỗi nên sửa, xếp theo mức ảnh hưởng**

1. **Sai mật khẩu thì mất key vừa dán.** Trang xóa ô key trước khi gửi, nên phải đi lấy lại key từ GitHub. Có thể đây là chủ ý để key không nằm lại trên trang. Ngày hết hạn thì vẫn còn.
2. **Form key đang mở làm khóa trang khác.** Mở "Thay key" rồi sang Tài khoản Codex: mọi nút bị khóa, không có lời giải thích. Ở AI & Model, thẻ Assistant cũng khóa mà không nói lý do; chỉ thẻ Code Repro ở cuối trang ghi "Đang có thao tác khác trong Key & cấu hình", dù chưa có thao tác nào chạy.
3. **Làm mới xóa form dự án đang điền.** Không hỏi lại. Sang trang ngoài nhóm cài đặt cũng mất. Đổi qua lại giữa các mục cài đặt thì không mất.
4. **Form sửa dự án nằm sai chỗ.** Bấm Cấu hình ở Microbig, form hiện dưới dự án cuối danh sách. Trong mẫu thử nó nằm ngay dưới "Shop A", dễ sửa nhầm.
5. **Nút đăng nhập vendor bị che trên điện thoại.** Sau khi nhập mật khẩu, trang tự cuộn làm nút "Mở trang đăng nhập" nằm dưới thanh đầu trang. Người dùng chỉ thấy ô dán mã.
6. **Sai mật khẩu ở Tài khoản Codex thì form đóng.** Phải bấm Thêm tài khoản và gõ lại tên.

**Điểm nhỏ**

- Dự án đã ghi ticket thật, chỉ sửa tên thì nút lưu vẫn là "Bật ghi ticket thật".
- Nút xác nhận Gỡ tài khoản có màu xanh như nút Thêm, trong khi nút Gỡ trong bảng màu đỏ.
- Sai mật khẩu có bốn câu báo khác nhau trong nhóm trang này và Báo cáo Agent.
- Thẻ Assistant dùng từ nội bộ như "relay riêng", "hồ sơ OAuth", "Socket của Listener".
- Khi đang thay key, trang Chi phí không cho biết bot sắp khởi động lại.

Trên điện thoại, bốn trang được thử không tràn ngang. Phép đo nút nhỏ không thấy nút nào dưới 44 px ở form dự án, form key và AI & Model.

## 7. Đề xuất

Xếp theo thứ tự nên làm. Việc 2 quan trọng nhất; việc 1 nhỏ và mở đường cho nó.

| # | Việc | Cỡ | Khi nào |
|---|---|---|---|
| 1 | Đưa unit thiếu vào repo, gom cách cài về một bảng kê | Nhỏ | Ngay |
| 2 | Cho GĐ2 Nexora chạy trong hộp cát | Vừa | Ngay sau việc 1 |
| 3 | Chạy kiểm tự động trên mỗi PR | Vừa | Tiếp theo |
| 4 | Gỡ GĐ2 Python cũ | Vừa | Sau khi có việc 3 |
| 5 | Gom cấu hình Microbig về một file dự án | Vừa | Khi có dự án thứ hai cần GĐ3 |
| 6 | Chia nhỏ `rules_intake.py` | Lớn | **Đã xong** 25/12/2026, PR #105 |
| 7 | Hiện đúng model của GĐ2 Nexora | Nhỏ | Ngay, làm được độc lập |
| 8 | Một lịch sử cho cả bốn đường ghi của Admin | Vừa | Sau việc 7 |
| 9 | Hiện đủ token GitHub ở trang Key | Nhỏ | Cùng việc 8 |
| 10 | Sửa Chi phí theo dự án và các lỗi điều hướng nhỏ | Nhỏ | Ngay, làm được độc lập |
| 11 | Mỗi batch, báo cáo và bộ lọc có địa chỉ riêng, nối chéo theo ticket | Vừa | Sau việc 10 |
| 12 | Đưa việc cần Owner làm lên trước | Vừa | Cùng việc 10 |
| 13 | Một cách lưu cho mọi cài đặt | Vừa | Sau việc 12 |
| 14 | Xếp lại menu Tài nguyên & Cài đặt | Vừa | Trước việc 13, cùng việc 7 |
| 15 | Sửa sáu lỗi thao tác ở trang cài đặt | Nhỏ | Ngay, làm được độc lập |

### 7.1 Đưa unit thiếu vào repo

- **Hiện trạng.** `main` chỉ có drop-in `systemd/tg-gd2-native.service.d/50-codex-exec.conf`. File gốc `tg-gd2-native.service` chỉ nằm trên nhánh của PR #79 và #81 (`b0cebd1`, `a44679b`). Dựng lại máy từ `main` sẽ thiếu GĐ2 của Nexora.
- **Thêm vào đó** có ba cách cài: `agentfleet_deploy.py` cho gói Python của Listener, `install-microbig.sh` cho Microbig, và GĐ2 Nexora không có script cài trong repo.
- **Đề xuất.** Lấy unit đang chạy trên `gw-01` đưa vào `main`. Thêm một bảng kê file, nơi cài và mã băm, cùng một lệnh chỉ đọc để so máy chủ với bảng kê.
- **Làm kèm.** README còn ghi PR #5 và #6 chưa merge; lịch sử Git cho thấy cả hai đã vào `main`.

### 7.2 Cho GĐ2 Nexora chạy trong hộp cát

- **Hiện trạng.** `gd2-runner.mjs` gọi Codex với `--dangerously-bypass-approvals-and-sandbox` (`codex-agent.mjs:491`) và truyền nguyên biến môi trường. Phương án dự phòng DeepSeek chạy `/bin/bash` ngay trong tiến trình runner (`flash-agent.mjs:100`).
- **Vì sao đáng lo.** Nội dung ticket đến từ Telegram. Một tin có chỉ dẫn độc hại có thể khiến Agent chạy lệnh dưới tài khoản `tglistener`, cũng là tài khoản của Listener. Runner đọc `gh-token` trong `/etc/tg-triage/secrets`, nên tiến trình con cũng đọc được. Unit trên nhánh PR #81 không che thư mục nào.
- **Đề xuất.** Dùng lại cách của `microbig-sandbox.sh`: chỉ cho thấy thư mục ticket, mã Nexora chỉ đọc và phiên đăng nhập QA. Script hiện viết riêng cho Microbig nên cần thêm phần cho Nexora. Đưa DeepSeek vào cùng hộp cát, hoặc bỏ dự phòng và chờ hạn mức như Microbig.
- **Cần kiểm trước.** Xem unit thật trên `gw-01` có giới hạn nào không nằm trong repo hay không.

### 7.3 Chạy kiểm tự động trên mỗi PR

- **Hiện trạng.** Repo không có `.github/workflows`. `listener/README.md` nói CI kiểm rule pack, nhưng repo không có CI nào. Việc kiểm dựa vào người hoặc Agent nhớ chạy.
- **Đề xuất.** Bước đầu chạy `check-telegram-triage-policy.py`, `build-assistant-pack.py --check` và test Node. Bước sau chạy test Python.
- **Vướng.** Test Python cần gói `agentfleet-common` ở repo khác, nên CI cần được cấp gói này.

### 7.4 Gỡ GĐ2 Python cũ

- **Hiện trạng.** Vòng Node đã thay worker Python, nhưng sáu module (1.766 dòng) chỉ còn phục vụ vòng cũ, cùng các unit `tg-gd2-worker`, `tg-gd2-play`, `tg-gd2-store` và `deploy/gd2/`.
- **Chưa xóa thẳng được.** `gd2_intake.py:103`, đang dùng trong Listener, vẫn lấy `module_hints` từ `gd2_worker`. Cần chuyển hàm đó ra trước.
- **Cần Owner quyết.** Còn muốn giữ worker cũ của Nexora làm đường lùi hay không.

### 7.5 Gom cấu hình Microbig về một file dự án

- **Hiện trạng.** ID repo của Microbig ghi cứng trong `admin.py`, `delivery_flow.py`, `review.py`, `microbig-workspace.mjs`, và cùng mã thế hệ dữ liệu trong nhiều unit.
- **Đề xuất.** Một file mô tả dự án: repo, nhóm, workflow, địa chỉ website, đường dẫn được sửa. Chưa cần làm khi GĐ3 chỉ có Microbig.

### 7.6 Chia nhỏ `rules_intake.py`

**Đã xong** trong PR #105. File 4.114 dòng được tách thành 7 module, `rules_intake.py` còn 311 dòng. Chỉ chuyển chỗ, không đổi hành vi.

| Module | Dòng | Việc |
|---|---|---|
| `rules_evaluation` | 419 | Lọc trước, đánh giá tin |
| `rules_ops` | 267 | Thông báo và câu hỏi ở nhóm xử lý |
| `rules_lifecycle` | 763 | Ticket liên quan, tái diễn, reply vào ticket cũ |
| `rules_parent_pull` | 387 | Kéo tin gốc vào nhóm |
| `rules_effects` | 341 | Tạo ticket, nối bình luận |
| `rules_batch` | 946 | Xử lý một nhóm tin |
| `rules_replies` | 718 | Tin đơn, reply, bổ sung |
| `rules_intake` | 311 | `process`, `sweep` và phần chạy lại |

- **Còn lại.** `_process_batch_inner` (648 dòng) được chuyển nguyên, chưa chia nhỏ. Chia hàm này là sửa logic, nên làm riêng khi có việc cần sửa ở đó.

### 7.7 Hiện đúng model của GĐ2 Nexora

- **Hiện trạng.** Xem điểm lệch 1 và 4 ở [mục 5](#admin-nhóm-trang-tài-nguyên--cài-đặt).
- **Đề xuất.** Ghi rõ trên thẻ Assistant là áp dụng cho GĐ1 và GĐ2 Nexora, sửa câu về vendor. Cho `gd2-runner.mjs` chờ khi hết hạn mức như Microbig, hoặc đọc đúng lựa chọn Dự phòng.
- **Cần Owner quyết.** Khi Codex hết hạn mức, GĐ2 Nexora nên chờ hay chuyển sang DeepSeek.

### 7.8 Một lịch sử cho cả bốn đường ghi

- **Đề xuất.** Đường 2, 3 và 4 ghi thêm một dòng cho mỗi thay đổi: lúc nào, mục nào, từ đâu sang đâu, kết quả. Không ghi giá trị key. Trang Lịch sử gộp các nguồn, có lọc theo mục và xem trang cũ hơn.
- **Làm trước.** Dự án, vì chuyển sang Ghi ticket thật có tác động lớn nhất.

### 7.9 Hiện đủ token GitHub ở trang Key

- **Đề xuất.** Liệt kê cả token dự án và token giao hàng ở Key & Secrets: có hay chưa, thay lần cuối, ngày hết hạn. Chỉ xem, chưa cần chuyển nơi lưu.
- **Lợi ích.** Khi thay token Microbig, Owner thấy ngay còn nơi nào giữ token cũ.

### 7.10 Sửa Chi phí theo dự án và các lỗi điều hướng nhỏ

- **Hiện trạng.** Xem điểm lệch 1, 4, 5 và 6 ở [phần liên kết](#admin-liên-kết-giữa-các-trang).
- **Đề xuất.** `/api/costs` nhận thêm nhóm chat để lọc GĐ1, và repo của ticket để lọc GĐ2. Trước khi có bộ lọc, ẩn nhãn dự án ở trang Chi phí. Đổi mục thì cuộn về đầu, trừ khi mở đúng một thẻ. Địa chỉ lạ thì báo và sửa lại thanh địa chỉ. Tên menu, tiêu đề trang và tab trình duyệt dùng chung một nguồn. Link ticket luôn mở tab mới.

### 7.11 Địa chỉ riêng và nối chéo theo ticket

- **Đề xuất.** Thêm `#batch-<mã>` và `#agent-reports/<khu vực>/<số ticket>`. Dự án và bộ lọc nằm trong địa chỉ, ví dụ `#costs?project=…&days=30`. Các link cũ vẫn chạy.
- **Nối chéo.** Ở batch, lượt và chi phí, ticket Microbig có thêm link "Báo cáo Agent". Báo cáo có link về batch và lượt đã tạo ticket.
- **Lợi ích.** Thông báo Telegram có thể dẫn Owner tới đúng ticket cần duyệt.

### 7.12 Đưa việc cần Owner làm lên trước

- **Hiện trạng.** Xem [phần trải nghiệm](#admin-trải-nghiệm-sử-dụng).
- **Đề xuất.** Menu Báo cáo Agent có số ticket đang chờ Owner. Dòng batch hiện giờ, câu đầu của tin và kết quả nặng nhất, ví dụ Lỗi hoặc Cần người xử lý. Thêm bộ lọc "Cần xem". Trạng thái dùng chữ tiếng Việt, giữ mã gốc trong chi tiết.
- **Điện thoại.** Bảng lượt ở Chi phí chỉ hiện 10 dòng, có nút xem thêm. Link trong bảng cao tối thiểu 24 px.

### 7.13 Một cách lưu cho mọi cài đặt

- **Đề xuất.** Bỏ các ô mật khẩu nằm sẵn. Mọi nút lưu mở cùng một hộp xác nhận như phần GĐ3: đổi từ đâu sang đâu, áp dụng cho đâu, rồi nhập mật khẩu. Dùng một tên nút là "Kiểm tra và lưu". Rời trang khi chưa lưu thì giữ lại lựa chọn và báo.
- **Kèm theo.** Thêm nút Đăng xuất và link bỏ qua menu.

### 7.14 Xếp lại menu Tài nguyên & Cài đặt

Vẫn sáu mục, đổi tên bốn mục và chuyển một thẻ.

| Bây giờ | Đề xuất | Thay đổi |
|---|---|---|
| Tổng quan | **Tình trạng** | Chỉ còn các ô tình trạng, ô cần xử lý lên đầu. Thêm ô dự án, vendor, GĐ3. Bấm ô nào mở đúng mục đó |
| Dự án | **Dự án** | Mỗi dự án hiện thêm model đang dùng và trạng thái GĐ3, có link tới chỗ đổi |
| Tài khoản Codex | **Kết nối AI** | Nhận thêm thẻ Kết nối vendor. Mọi đăng nhập AI ở một nơi |
| AI & Model | **Model** | Chỉ còn chọn model, xếp theo nơi dùng: GĐ1, GĐ2 Nexora, GĐ2 và GĐ3 Microbig |
| Key & Secrets | **Key hệ thống** | Thêm token dự án và token giao hàng, chỉ xem (việc 9) |
| Lịch sử thay đổi | **Lịch sử thay đổi** | Gộp mọi nguồn, kể cả GĐ3 (việc 8) |

- **Giữ nguyên.** Công tắc GĐ3 vẫn ở Báo cáo Agent, cạnh nút Dừng khẩn cấp. Trang Dự án chỉ hiện trạng thái và dẫn tới đó.
- **Nhãn dự án.** Ẩn ở các trang cài đặt, thay bằng dòng "Áp dụng cho" trên từng thẻ.
- **Cần lưu ý khi làm.** `design-system/listener-admin/MASTER.md` mục 8 đang quy định Tổng quan giữ đủ thẻ để link `#secret-card-*` và test chạy được. Phải sửa quy định đó trước, rồi cho link cũ mở đúng mục mới. Địa chỉ `#secrets/accounts` và các địa chỉ khác giữ nguyên.

### 7.15 Sửa sáu lỗi thao tác ở trang cài đặt

Làm được ngay, không cần chờ việc 13 hay 14.

- **Key.** Chỉ xóa ô key khi máy chủ đã nhận. Sai mật khẩu thì giữ key, xóa ô mật khẩu. Key vẫn bị xóa khi đóng form hoặc rời trang.
- **Khóa chéo.** Chỉ khóa trang khác khi có thao tác đang chạy thật, không khóa vì một form đang mở. Khi khóa thì ghi lý do ở đầu trang, kèm link tới thao tác đó.
- **Làm mới.** Cập nhật danh sách dự án nhưng giữ form đang điền. Rời nhóm cài đặt khi form có thay đổi thì hỏi lại.
- **Form dự án.** Mở ngay dưới dòng của dự án đang sửa. Dự án đã ghi thật thì nút là "Lưu thay đổi".
- **Vendor trên điện thoại.** Chừa khoảng trống bằng thanh đầu trang khi tự cuộn tới nút.
- **Tài khoản Codex.** Giữ form và tên khi sai mật khẩu. Nút xác nhận Gỡ dùng màu đỏ.

## 8. Chưa xác minh

- `gd2-runner.mjs` trên `gw-01` khác bản trong `main`. Chưa rà phần khác nhau ngoài đoạn chọn model.
- Tính năng Code Repro của bot đang bật hay tắt trên `gw-01`.
- Trạng thái dịch vụ, unit thật và cấu hình đang dùng trên `gw-01`, gồm chế độ `propose` hay `decide` và các cổng của GĐ3.
- Test Node của `listener/gd2-native` chưa chạy trong lượt này. Bộ test Python (4.973 test), kiểm chính sách và kiểm rule pack đã chạy tại `7c669d2`, đều đạt.
- Liên kết và trải nghiệm giao diện mới thử với dữ liệu mẫu, chưa quan sát Owner dùng thật. Phần trả lời của dịch vụ ghi key, vendor và dự án là giả lập, nên thời gian chờ và lỗi thật từ GitHub, OpenAI hay Telegram chưa được thử. Với dữ liệu thật, số lượng và tình huống hiếm có thể khác.
- Con số 1.766 dòng ở mục 7.4 tính bằng phân tích import, nên cần rà lại trước khi xóa.
