---
type: doc
title: "Engineering #115 · Máy trạm"
version: "1.1.0"
status: draft
area: platform
created: 2026-12-27
owner: AlexChu
---

# Engineering #115 · Máy trạm

- **Ticket:** #115 · **Nhánh tích hợp:** `staging` · dựa trên hệ năm bot (#119)
- **Phiên bản** v1.1.0 · **Harness** AlexChu · **Thực hiện** Claude Code
- Đã kiểm trên một máy Windows, gồm một việc mẫu với Orca và Codex thật. Chưa chạy trên Linux, macOS hay máy trạm thật.

## 1. Phạm vi

Owner tự thêm máy trạm trong Admin, có nút "i" hướng dẫn cài (MM-85 đến MM-90). Máy đã duyệt nhận phần sửa code của bot DEV. Các phần khác vẫn ở máy chủ: hàng chờ, nhật ký, khóa GitHub, chạy lại lệnh kiểm, QA & Release.

## 2. Cách hoạt động

```
Admin ──ghi──> machines.sqlite <──> cổng máy ──tạo──> DEV của từng máy ──> hàng chờ, nhật ký, GitHub
                                        ▲
                                        │ máy trạm luôn là bên gọi
                                    máy trạm: chương trình ra lệnh cho Orca,
                                    Agent sửa trong worktree của ticket
```

- **Cổng máy** là một tiến trình riêng. Nó dừng thì Listener, BA, QA và việc trên máy chủ vẫn chạy.
- **Máy trạm luôn gọi vào cổng**, 10 giây một nhịp. Không cần mở cổng nào trên máy trạm.
- Với mỗi máy sẵn sàng, cổng mở một DEV trên máy chủ. Khi DEV gọi Agent, thư mục của việc được gửi sang máy trạm và Agent chạy ở đó.
- Mã đang sửa, ghi chú từng bước và ảnh được gửi về khi có thay đổi. Mã về cùng hoặc trước ghi chú, nên mỗi bước được lưu đúng với mã của bước đó.
- Máy trạm tắt giữa chừng rồi bật lại thì làm tiếp từ những gì đã gửi về. Quá 60 giây không liên lạc thì Điều phối chuyển việc theo quy tắc của #119.

**Ai ra lệnh cho Orca:** chương trình trên máy trạm, không phải bot. Nhờ vậy cổng máy vẫn nhận từng bước kèm mã và dừng được Agent ngay khi Owner dừng ticket. Bot Orca giúp Owner xem và quyết định, và chỉ tự quyết khi được ủy quyền ([mục 2.2](#22-bot-orca-và-ủy-quyền-toàn-bộ)).

### 2.1. Việc chạy trong Orca

1. **Worktree:** mỗi dự án có một kho riêng trên máy trạm, mỗi ticket một worktree do Orca tạo. Kho chỉ chứa mã gốc của việc, không có khóa và không có remote.
2. **Tài khoản:** chương trình đọc `orca account list`, bỏ tài khoản đã tắt trong Admin và tài khoản đã dùng từ 95%, rồi lấy tài khoản dùng ít nhất của đúng hãng.
3. **Chạy:** chọn tài khoản, gọi `worker-start`, rồi trả ngay lựa chọn cũ cho người dùng máy.
4. **Hết hạn mức giữa chừng:** đổi sang tài khoản kế tiếp và làm tiếp trong cùng worktree. Hết mọi tài khoản thì ticket chờ và báo giờ làm mới sớm nhất.
5. **Agent cần người trả lời:** hiện câu hỏi trong tiến độ của ticket. Trả lời trong Orca trên máy đó.
6. **Dọn:** xong việc, bị dừng hoặc chương trình mở lại sau khi tắt ngang, worktree và nhánh đều được gỡ.

Hãng chạy được: Codex, Claude, Antigravity, Copilot, Cursor và OpenCode. Đổi được tài khoản: Codex, Claude, OpenCode và Antigravity. Mới chạy thật với Codex.

Thẻ Máy trạm trong Admin hiện từng tài khoản (đã che địa chỉ), phần trăm đã dùng, và nút Tắt hoặc Cho dùng. Máy trạm không gửi khóa hay token về máy chủ.

### 2.2. Bot Orca và ủy quyền toàn bộ

Owner ủy quyền theo từng ticket, bằng ba cách: nút trong ticket, nút **Ủy quyền nhanh** cho nhiều ticket cùng lúc, hoặc nói trực tiếp với bot.

| | Chưa ủy quyền | Tự merge | Toàn bộ |
|---|---|---|---|
| Duyệt đề xuất, chọn máy, trả lời câu hỏi của bot khác | Owner | Owner | Bot Orca |
| Merge và triển khai khi QA và CI đạt | Owner | Chương trình | Chương trình |
| Hết lượt sửa hoặc chuyển máy, merge có vấn đề | Owner | Owner | Owner |

- **Giới hạn vẫn giữ:** một lượt sửa, hai lần chuyển máy, đủ QA và CI. Bot trả lại đề xuất tối đa hai lần và trả lời mỗi bot một lần cho mỗi lần được ủy quyền.
- **Quyền tự hết** khi người gửi bổ sung hoặc tiêu chí đổi sau lúc duyệt, và khi ticket phải làm lại sau merge.
- **Lệnh nói trực tiếp:** bot chép nguyên văn lời Owner vào `--lenh`. Lệnh có hiệu lực cho đúng một thao tác. Riêng ủy quyền và dừng ticket luôn cần lệnh trực tiếp.
- **Báo ngay:** Owner nhận tin về mỗi quyết định của bot, kèm câu được chép.
- **Bot không trả lời:** không gửi được thư cho bot, hoặc 10 phút không có dấu hiệu, thì chương trình tự chọn máy và báo Owner. Đề xuất cần duyệt quay lại danh sách của Owner.

**Đây là kiểm quy tắc, không phải hàng rào bảo mật.** Chương trình không tự kiểm được Owner có thật sự nói câu đó hay không, nên ghi lại và báo ngay. Ai dùng được tài khoản máy chủ thì chạy được lệnh của bot.

Bật bot: tạo bot trong Orca, giao cho bot tệp `agent-team/roles/BOT-ORCA.md`, rồi thêm vào tệp cài đặt `"bot_orca": { "ten": "<tên bot>" }`. Không có mục này thì Owner quyết như trước.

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

Máy rảnh tự kiểm lại mỗi 10 phút, mỗi phút khi chờ duyệt hoặc chưa đạt. Các mục bắt buộc: còn trống 10 GB, tới được cổng, tài khoản không có quyền quản trị, có Git, trình duyệt chụp được ảnh, Orca đang chạy và có ít nhất một tài khoản AI. Chế độ ngủ chỉ là mục nên có.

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
| `orca.mjs`, `orca-cli.mjs` | Ra lệnh cho Orca: worktree, Agent, theo dõi, đổi tài khoản, dọn |
| `accounts.mjs` | Đọc tài khoản AI trong Orca và chọn tài khoản cho việc |
| `browser.mjs` | Chụp ảnh và điều khiển trình duyệt cho Agent chạy trong Orca |
| `sample.mjs` | Việc mẫu và cách chấm |
| `guide.mjs` | Nội dung nút "i" và lệnh cài |
| `install.mjs`, `worker.mjs`, `checks.mjs`, `autostart.mjs` | Phần chạy trên máy trạm |

Ngoài thư mục này: `bots/orca-bot.mjs` (lệnh và thư của bot Orca), `roles/BOT-ORCA.md` (hướng dẫn cho bot), quy tắc ủy quyền trong `core/flow.mjs`.

Dùng lại: vòng DEV và nhật ký của #119, hộp xác nhận, ô sao chép lệnh và kiểu dáng sẵn có của Admin. Không thêm thư viện.

## 7. Giới hạn

- **Không đo được token** của lượt sửa chạy qua Orca, vì Orca không báo. Thẻ Số liệu ghi rõ điều này.
- **Orca phải đang mở** trên máy trạm. Orca tắt giữa chừng thì chương trình chờ và thử lại.
- **Mức suy luận và model** được chuyển nguyên cho Orca. Hãng không nhận mức đó thì việc dừng và nêu lý do.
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
@@BANG@@

Bài bỏ qua kiểm quyền tệp của chủ sở hữu trên hệ POSIX.

24 bài của máy trạm dùng tiến trình, HTTP, Git và SQLite thật; Orca và Agent là giả. Các bài gồm: tải và chạy chương trình như một máy mới, sửa một ticket trên "máy khác" từ đầu đến bước lưu, tắt máy giữa chừng, Owner dừng ticket, gỡ máy khi đang có việc, tệp độc hại, đổi tài khoản khi hết hạn mức, và dọn worktree còn sót.

### Chạy thật với Orca

Ngày 27/12/2026, trên một máy Windows: cổng máy, chương trình máy trạm, Orca 1.4.322 và Codex (`gpt-6-luna`, mức thấp) làm trọn việc mẫu trong 29 giây. Worktree được gỡ và tài khoản đang chọn trở về như cũ. Hai lần chạy đầu không đạt và lộ ba lỗi, đều đã sửa:

| Lỗi | Sửa |
|---|---|
| Chương trình dừng Agent ngay khi có `RESULT.json`, dù Agent còn đang sửa. Orca trả dạng rút gọn khi thiếu `--full` | Gọi `worker-show --full`; Orca giả trong bài kiểm thử nay trả đúng dạng này |
| Windows PowerShell đọc sai tiếng Việt, nên Agent không tìm ra chỗ cần sửa | Hướng dẫn Agent cách đọc và ghi UTF-8 |
| `Set-Content` thêm BOM vào đầu tệp mã | Như trên; việc mẫu nêu đúng lý do này |

Trang Admin được bấm thử trên Chromium ngoại tuyến ở 390 và 1440 px: hướng dẫn, thêm, duyệt, gỡ máy, bật và tắt tài khoản, ủy quyền nhanh.

**Chưa kiểm:** Linux, macOS, Tailscale, máy trạm ở xa, một ticket thật, đổi giữa các tài khoản thật, hãng khác Codex, một bot Orca thật, tự chạy sau khi khởi động lại máy.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-27 | Bản đầu |
| v1.1.0 | 2026-12-27 | Việc trên máy trạm chạy qua Orca, nhiều tài khoản AI, bot Orca và ủy quyền toàn bộ |
