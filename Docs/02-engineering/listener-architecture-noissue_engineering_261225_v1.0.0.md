---
type: doc
title: "Kiến trúc hiện tại của Listener-ticket và đề xuất"
status: draft
area: platform
created: 2026-12-25
owner: AlexChu
---

# Kiến trúc hiện tại của Listener-ticket và đề xuất

Khảo sát trên `main` tại commit `a012d63` (25/12/2026). Bản có hình, bấm được: [listener-architecture-noissue_engineering_261225_v1.0.0.html](listener-architecture-noissue_engineering_261225_v1.0.0.html).

Khảo sát chỉ đọc mã, tài liệu và unit trong repo. Không truy cập máy chủ `gw-01`, không chạy bộ test đầy đủ.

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
| `tg-triage-secretd` | root | Ghi key và cài đặt của Chủ, gồm giá model và gói tháng | Dịch vụ cần kiểm key |
| `tg-model-prices` | Tài khoản tạm do systemd tạo | Đọc toàn bộ hai danh mục công khai mỗi ngày và khi Chủ yêu cầu | LiteLLM trên GitHub, models.dev |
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
| `/var/lib/tg-triage-secretd/jobs.sqlite3` | Nhật ký giá, gói tháng và quyết định đề xuất trong bảng `price_audit` | `secretd` |
| `/run/tg-model-prices/prices.json` | Hai danh mục rút gọn, giờ kiểm tra và nguồn lỗi | `tg-model-prices` |

**Chi phí.** Admin nạp lịch sử một lần cho mỗi yêu cầu có tính tiền. Mức có sẵn là mốc gốc. Khi đọc, bỏ qua mức đã thu hồi rồi tìm ngày bắt đầu gần nhất không sau lượt chạy. Cùng mốc thì lần lưu sau thắng. Tính bù chỉ lấp khoảng trống trước lần lưu đầu. Múi giờ là `Asia/Ho_Chi_Minh`. Giá mới của Gemini cộng suy luận vào đầu ra. DeepSeek giữ hệ số giờ thấp điểm của từng model có sẵn, model DeepSeek mới dùng 0,5. Nhật ký GĐ1 có thêm `auth_kind` ở lượt và lần gọi. Nhật ký GĐ2 và GĐ3 ghi `auth`. Giá trị `login` là quy đổi API, `key` là API trực tiếp. Với lượt cũ chỉ dùng loại kết nối nếu xác định được từ đường gọi. Không đọc đăng nhập hiện tại để suy ra cách trả của lần trước.

**Thay đổi giá.** Admin kiểm phiên Chủ, Origin, CSRF, mật khẩu và kết quả xem trước. `secretd` kiểm cấu trúc và phiên bản, dùng chung khóa và giới hạn ghi với cài đặt khác, thêm đúng một bản ghi trong giao dịch SQLite. Nhật ký riêng giới hạn 320 KiB và chứa cả người thao tác. Lịch sử chung chỉ hiện thông tin thao tác. Nếu không đọc được hoặc chuỗi phiên bản sai, Admin báo đang dùng giá có sẵn và khóa ghi. Danh mục công khai lỗi chỉ ảnh hưởng đề xuất.

**Ghép tên.** Giữ nguyên chữ hoa thường, ngày, hậu tố và biến thể như `:batch`. Chỉ bỏ khoảng trắng ở hai đầu, tiền tố `vendor:` của đúng kết nối và các tiền tố định tuyến đã biết (`antigravity:`, `openai:`, `google:`, `deepseek:`, `codex:`, `cx/`, `ag/`, `openai/`, `google/`, `gemini/`, `deepseek/`). LiteLLM chỉ lấy nhà cung cấp trực tiếp `openai`, `gemini`, `deepseek`, bỏ đúng tiền tố nhà cung cấp và nhân giá với một triệu. models.dev chỉ lấy `openai`, `google`, `deepseek`. Hai mức cao điểm và thấp điểm tương ứng của DeepSeek được đối chiếu trước khi đề xuất. [Hướng dẫn vận hành](../../deploy/README.md#giá-model-và-gói-tháng).

**Token GitHub ở ba nơi:** key chính của Listener (GĐ2 Nexora dùng chung), token của Microbig trong hồ sơ dự án, và token của tiến trình giao hàng. Tài liệu ghi hai token sau dùng chung một giá trị từ 24/12/2026.

`tg-triage-delivery.service` tự mô tả là nơi duy nhất ghi GitHub. Điều đó đúng với commit, PR và merge. Issue, comment và ảnh bằng chứng vẫn do GĐ1, GĐ2 và `microbig-gd3` ghi.

### Hộp cát của Agent

| | GĐ2 Nexora | GĐ2 và GĐ3 Microbig |
|---|---|---|
| Hộp cát | Không | `bwrap`, xóa sạch biến môi trường |
| Agent thấy key và phiên Telegram | Không có gì trong repo chặn | Không |
| Thư mục được ghi | Theo quyền của `tglistener` | Chỉ thư mục việc đang làm |

## 6. Quy mô mã

| Phần | Số đo |
|---|---|
| Gói Python `tg_triage` | 148 module, 68.656 dòng |
| Vòng Agent Node (`listener/gd2-native`) | 2.855 dòng `.mjs`, chưa tính test |
| Test Python | 204 file trong `listener/tests` |
| File lớn nhất | `admin_static/app.js` 9.316 dòng, `rules_intake.py` 4.114, `admin.py` 3.057 |
| Hàm dài nhất | `_process_batch_inner` trong `rules_intake.py`, 648 dòng |
| Vòng phụ thuộc | 90 module nằm trong một vòng nếu tính cả import đặt trong hàm; không có vòng ở cấp đầu file |

## 7. Đề xuất

Xếp theo thứ tự nên làm. Việc 2 quan trọng nhất; việc 1 nhỏ và mở đường cho nó.

| # | Việc | Cỡ | Khi nào |
|---|---|---|---|
| 1 | Đưa unit thiếu vào repo, gom cách cài về một bảng kê | Nhỏ | Ngay |
| 2 | Cho GĐ2 Nexora chạy trong hộp cát | Vừa | Ngay sau việc 1 |
| 3 | Chạy kiểm tự động trên mỗi PR | Vừa | Tiếp theo |
| 4 | Gỡ GĐ2 Python cũ | Vừa | Sau khi có việc 3 |
| 5 | Gom cấu hình Microbig về một file dự án | Vừa | Khi có dự án thứ hai cần GĐ3 |
| 6 | Chia nhỏ `rules_intake.py` | Lớn | Làm dần, mỗi lần sửa tới |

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

- **Hiện trạng.** File 4.114 dòng gộp lọc trước, đánh giá, vòng đời ticket, kéo tin cha và ghi issue. Đây cũng là một trong các file Python được sửa nhiều nhất từ 01/12.
- **Đề xuất.** Tách dần theo năm phần đó, mỗi lần một phần, chỉ khi có việc cần sửa ở đấy. Không viết lại một lượt.

## 8. Chưa xác minh

- Trạng thái dịch vụ, unit thật và cấu hình đang dùng trên `gw-01`, gồm chế độ `propose` hay `decide` và các cổng của GĐ3.
- Bộ test đầy đủ chưa chạy trong lượt này. Hai lệnh đã chạy và đạt: kiểm chính sách (35 luật, 237 file) và kiểm rule pack.
- Con số 1.766 dòng ở mục 7.4 tính bằng phân tích import, nên cần rà lại trước khi xóa.
