---
type: doc
title: "Engineering #115 · Máy trạm"
version: "1.0.0"
status: draft
area: platform
created: 2026-12-27
owner: AlexChu
---

# Engineering #115 · Máy trạm

- **Ticket:** #115 · **Nhánh tích hợp:** `staging` · dựa trên hệ năm bot (#119)
- **Phiên bản** v1.0.0 · **Harness** AlexChu · **Thực hiện** Claude Code
- Đã kiểm trên một máy Windows, với AI giả lập. Chưa chạy trên Linux, macOS hay máy trạm thật.

## 1. Phạm vi

Owner tự thêm máy trạm trong Admin, có nút "i" hướng dẫn cài (MM-85 đến MM-90). Máy đã duyệt nhận phần sửa code của bot DEV. Các phần khác vẫn ở máy chủ: hàng chờ, nhật ký, khóa GitHub, chạy lại lệnh kiểm, QA & Release.

## 2. Cách hoạt động

```
Admin ──ghi──> machines.sqlite <──> cổng máy ──tạo──> DEV của từng máy ──> hàng chờ, nhật ký, GitHub
                                        ▲
                                        │ máy trạm luôn là bên gọi
                                    máy trạm: Codex sửa trong bản sao của việc
```

- **Cổng máy** là một tiến trình riêng. Nó dừng thì Listener, BA, QA và việc trên máy chủ vẫn chạy.
- **Máy trạm luôn gọi vào cổng**, 10 giây một nhịp. Không cần mở cổng nào trên máy trạm.
- Với mỗi máy sẵn sàng, cổng mở một DEV trên máy chủ. Khi DEV gọi Agent, thư mục của việc được gửi sang máy trạm và Agent chạy ở đó.
- Mã đang sửa, ghi chú từng bước và ảnh được gửi về khi có thay đổi. Mã về cùng hoặc trước ghi chú, nên mỗi bước được lưu đúng với mã của bước đó.
- Máy trạm tắt giữa chừng rồi bật lại thì làm tiếp từ những gì đã gửi về. Quá 60 giây không liên lạc thì Điều phối chuyển việc theo quy tắc của #119.

**Khác với tài liệu nghiệp vụ:** MM-48 ghi Orca chạy việc trên máy trạm, MM-88 ghi link ghép Orca. Bản này không giao việc qua Orca và không có link ghép. Máy trạm nối bằng khóa riêng của nó, và Orca chỉ để Owner xem máy. Lý do: DEV cần nhận từng bước kèm mã và dừng Agent ngay khi Owner dừng ticket. Owner cần xác nhận lựa chọn này.

## 3. Trạng thái của một máy

| Trạng thái | Nghĩa | Đi tiếp |
|---|---|---|
| Chờ cài | Đã tạo lệnh cài, máy chưa chạy | Máy chạy lệnh → Chờ duyệt. Hủy lệnh → Đã gỡ |
| Chờ duyệt | Owner xem tên thật, hệ điều hành, tài khoản và kết quả tự kiểm | Đủ điều kiện mới duyệt được → Đang thử |
| Đang thử | Máy làm một việc mẫu bằng AI | Đạt → Sẵn sàng. Không đạt → Chưa đạt |
| Chưa đạt | Tự kiểm hoặc việc mẫu không đạt, kèm lý do | Sửa rồi thử lại hoặc kiểm lại |
| Sẵn sàng | Được giao ticket | Tự kiểm hỏng → Chưa đạt |
| Đang gỡ | Không nhận việc mới, chờ lưu xong bước đang làm rồi chuyển việc | Đã gỡ |
| Đã gỡ | Khóa hết hiệu lực. Lịch sử và số liệu được giữ | Thêm lại bằng cùng tên |

Việc mẫu được chấm bằng tệp thật: mã đã đổi đúng, tệp kết quả đúng, ảnh chụp đọc được. Lời của Agent không được tính.

Máy rảnh tự kiểm lại mỗi 10 phút, mỗi phút khi chờ duyệt hoặc chưa đạt. Các mục bắt buộc: còn trống 10 GB, tới được cổng, tài khoản không có quyền quản trị, có Git, trình duyệt chụp được ảnh, Codex đã đăng nhập. Chế độ ngủ và Orca chỉ là mục nên có.

## 4. An toàn

- **Lệnh cài** dùng một lần, cho một máy, trong 15 phút (MM-87). Admin hiện một lần, không lưu và không ghi log.
- **Khóa của máy** do chính máy tạo. Máy chủ chỉ giữ mã băm. Gỡ máy thì khóa hết hiệu lực ngay, và máy tự xóa khóa cùng dữ liệu việc ở lần gọi sau.
- **Cổng chỉ nghe** ở `127.0.0.1` hoặc địa chỉ Tailscale. Cổng dùng HTTP thường, đường truyền được Tailscale mã hóa. Mạng khác phải đi qua một địa chỉ `https`.
- **Máy trạm không nhận** khóa GitHub, hàng chờ hay phiên Telegram (MM-52). Thư mục của việc bị xóa khi việc kết thúc.
- **Tệp máy gửi về không được tin.** Chỉ nhận tệp thường trong `repo/`, `evidence/`, `logs/`, các ghi chú và tệp kết quả. Từ chối `.git`, đường dẫn ra ngoài và liên kết. Lệnh kiểm chạy lại trên máy chủ, như khi DEV làm tại chỗ.
- **Mật khẩu Admin** luôn được hỏi khi thêm, duyệt và gỡ máy.

**Trên máy trạm, Agent không chạy trong sandbox của tg-triage.** Nó có mọi quyền của tài khoản đang chạy. Vì vậy phải dùng tài khoản hệ điều hành riêng, không có quyền quản trị và không có dữ liệu cá nhân. Chương trình chỉ kiểm được quyền quản trị; Owner tự bảo đảm phần còn lại.

## 5. Chạy

Trên máy chủ, thêm vào tệp cài đặt của hệ năm bot:

```json
"cong_may": { "dia_chi": "<địa chỉ Tailscale của máy chủ>", "cong": 8790 }
```

Dùng proxy https thì thêm `"url": "https://<tên miền>"`; máy trạm sẽ gọi địa chỉ này.

```
node agent-team/bots/run.mjs <cài đặt.json> cong-may
```

Chỉ chạy một cổng cho mỗi hệ. Dữ liệu máy nằm ở `machines.sqlite`, cạnh tệp hàng chờ. Tệp này hỏng thì chỉ thẻ Máy trạm báo lỗi.

Trên máy trạm, làm theo nút "i" trong Admin. Chương trình được đặt ở `~/.agent-team` và tự chạy khi mở máy: systemd của người dùng trên Linux, launchd trên macOS, thư mục Startup trên Windows. Khi máy chủ có bản mới, máy trạm tự tải lúc rảnh.

```
node ~/.agent-team/app/agent-team/machines/worker.mjs kiem | chay | tu-chay | thoi-tu-chay
```

## 6. Các tệp

| Tệp trong `agent-team/machines/` | Việc |
|---|---|
| `registry.mjs` | Danh sách máy, trạng thái, khóa và lịch sử trong `machines.sqlite` |
| `gate.mjs`, `main.mjs` | Cổng HTTP, việc đang giao, vòng theo dõi máy, tạo và dừng DEV của từng máy |
| `hands.mjs` | Thay `runAgent` cho DEV: nhận cùng tham số nhưng chạy trên máy trạm |
| `pack.mjs` | Đóng gói và kiểm đường dẫn của tệp qua lại |
| `sample.mjs` | Việc mẫu và cách chấm |
| `guide.mjs` | Nội dung nút "i" và lệnh cài |
| `install.mjs`, `worker.mjs`, `checks.mjs`, `autostart.mjs` | Phần chạy trên máy trạm |

Dùng lại: phần chạy Codex của tg-triage, vòng DEV và nhật ký của #119, hộp xác nhận, ô sao chép lệnh và kiểu dáng sẵn có của Admin. Không thêm thư viện.

## 7. Giới hạn

- **Máy trạm chỉ chạy model của Codex.** Model của bước sửa là vendor khác thì việc mẫu không đạt và nêu lý do.
- **Chỉ DEV làm được trên máy trạm.** Đề xuất, tái hiện và nghiệm thu vẫn chạy ở máy chủ.
- **Liên kết (symlink) trong kho** không được gửi sang máy trạm.
- **Một gói tối đa 256 MB** sau giải nén.
- **Máy tự kiểm hỏng** hiện trong Admin nhưng chưa có tin riêng cho Owner (EC-58).
- **Windows:** chương trình chạy sau khi tài khoản agent đăng nhập, không chạy khi máy mới bật.
- **Thời gian máy kết nối** đã có trong lịch sử máy nhưng thẻ Số liệu chưa đếm.

## 8. Kiểm thử

```powershell
node --test "agent-team/machines/test/*.test.mjs"
```

| Bộ kiểm thử trên Windows | Đạt | Trượt | Bỏ qua |
|---|---:|---:|---:|
| Node: lõi, bot, nhật ký và máy trạm | 291 | 0 | 1 |
| Python, phần giao GitHub giả lập | 57 | 0 | 0 |
| Admin, gồm Chromium ngoại tuyến | 47 | 0 | 0 |

Bài bỏ qua kiểm quyền tệp của chủ sở hữu trên hệ POSIX.

19 bài của máy trạm dùng tiến trình, HTTP, Git và SQLite thật; chỉ Agent là giả. Các bài gồm: tải và chạy chương trình như một máy mới, sửa một ticket trên "máy khác" từ đầu đến bước lưu, tắt máy giữa chừng, Owner dừng ticket, gỡ máy khi đang có việc, tệp độc hại, và tiến trình cổng thật tạo DEV thật.

Trang Máy trạm được bấm thử trên Chromium ngoại tuyến ở 390 và 1440 px: mở hướng dẫn, thêm, duyệt, gỡ máy. Bài này đã bắt được lỗi lệnh cài biến mất ngay sau khi tạo; đã sửa.

**Chưa kiểm:** Linux, macOS, Tailscale, máy trạm thật, việc mẫu với Codex thật, tự chạy khi mở máy sau khi khởi động lại.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-27 | Bản đầu |
