---
type: doc
title: "Engineering #115 · Máy trạm"
version: "1.5.0"
status: draft
area: platform
created: 2026-12-27
owner: AlexChu
---

# Engineering #115 · Máy trạm

- **Ticket:** #115 · **Nhánh tích hợp:** `staging` · dựa trên hệ năm bot (#119)
- **Phiên bản** v1.5.0 · **Harness** AlexChu · **Thực hiện** Claude Code
- Đã kiểm trên một máy Windows, gồm việc mẫu với Orca, Codex và Antigravity thật. Trên Linux và macOS mới chạy bộ kiểm thử trên GitHub (#135). Chưa chạy trên máy trạm thật.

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
- Mã đang sửa, ghi chú từng bước và ảnh được gửi về khi có thay đổi. Mã về cùng hoặc trước ghi chú, nên mỗi bước được lưu đúng với mã của bước đó. Gói chưa được cổng xác nhận thì gửi lại y nguyên trước khi gửi gói mới. Mỗi gói có số thứ tự, nên gói đến muộn không ghi đè bản mới hơn.
- Việc gắn với đúng lần đăng ký của máy. Máy thay thế dùng lại tên cũ không đọc và không nộp được việc của máy trước.
- Máy trạm tắt giữa chừng rồi bật lại thì làm tiếp từ những gì đã gửi về. Quá 60 giây không liên lạc thì Điều phối chuyển việc theo quy tắc của #119.

**Ai ra lệnh cho Orca:** chương trình trên máy trạm, không phải bot. Nhờ vậy cổng máy vẫn nhận từng bước kèm mã và dừng được Agent ngay khi Owner dừng ticket. Bot Orca giúp Owner xem và quyết định, và chỉ tự quyết khi được ủy quyền ([mục 2.2](#22-bot-orca-và-ủy-quyền-toàn-bộ)).

### 2.1. Việc chạy trong Orca

1. **Worktree:** mỗi dự án có một kho riêng trên máy trạm, mỗi ticket một worktree do Orca tạo. Kho chỉ chứa mã gốc của việc, không có khóa và không có remote.
2. **Tài khoản:** chương trình đọc `orca account list`, bỏ tài khoản đã tắt trong Admin và tài khoản đã dùng từ 95%, rồi lấy tài khoản dùng ít nhất của đúng hãng.
3. **Chạy:** chọn tài khoản, gọi `worker-start`, rồi trả ngay lựa chọn cũ cho người dùng máy.
4. **Hết hạn mức giữa chừng:** đổi sang tài khoản kế tiếp và làm tiếp trong cùng worktree. Hết mọi tài khoản thì ticket chờ và báo giờ làm mới sớm nhất.
5. **Agent cần người trả lời:** hiện câu hỏi trong tiến độ của ticket. Trả lời trong Orca trên máy đó.
6. **Dọn:** xong việc, bị dừng hoặc chương trình mở lại sau khi tắt ngang, worktree và nhánh đều được gỡ. Mỗi worktree có dấu riêng, không khớp dấu thì không xóa.
7. **Một Agent mỗi lúc:** Agent cũ chưa xác nhận đã dừng thì chưa mở Agent mới.

Hãng chạy được: Codex, Claude, Antigravity, Copilot, Cursor và OpenCode. Đổi được tài khoản: Codex, Claude, OpenCode và Antigravity. Mới chạy thật với Codex và Antigravity.

Thẻ Máy trạm trong Admin hiện từng tài khoản (đã che địa chỉ), phần trăm đã dùng, và nút Tắt hoặc Cho dùng. Máy trạm không gửi khóa hay token về máy chủ.

### 2.2. Bot Orca và ủy quyền toàn bộ

Owner ủy quyền theo từng ticket, bằng ba cách: nút trong ticket, nút **Ủy quyền nhanh** cho nhiều ticket cùng lúc, hoặc nói trực tiếp với bot. Ủy quyền nhanh gắn với đúng bản Owner đang xem. Một ticket trong nhóm vừa đổi thì cả nhóm chưa được cấp quyền, danh sách tải lại để Owner chọn lại.

| | Chưa ủy quyền | Tự merge | Toàn bộ |
|---|---|---|---|
| Duyệt đề xuất, chọn máy, trả lời câu hỏi của bot khác | Owner | Owner | Bot Orca |
| Merge và triển khai khi QA và CI đạt | Owner | Chương trình | Chương trình |
| Hết lượt sửa hoặc chuyển máy, merge có vấn đề | Owner | Owner | Owner |

- **Giới hạn vẫn giữ:** một lượt sửa, hai lần chuyển máy, đủ QA và CI. Bot trả lại đề xuất tối đa hai lần và trả lời mỗi bot một lần cho mỗi lần được ủy quyền. Câu trả lời của bot không mở lại lượt sửa hay lượt chuyển máy.
- **Cách tính lượt chuyển máy:** trong cùng một lần duyệt, đổi sang máy khác luôn tính là một lần, kể cả khi ticket đã trở lại bước sẵn sàng. Giao lại đúng máy cũ thì không tính. Hết lượt, ticket chờ máy cũ nếu máy đó chỉ đang bận. Máy cũ mất kết nối, đang nghỉ, đã gỡ hoặc chưa sẵn sàng thì Owner quyết, và Owner cho làm tiếp là mở lại lượt.
- **Quyền tự hết** khi dừng ticket, khi merge xong hoặc merge có vấn đề, khi PR có nội dung khác bản đã nghiệm thu, và khi tiêu chí đổi hoặc người gửi bổ sung sau một lần duyệt thuộc cùng lần ủy quyền, kể cả khi đề xuất đã được lập lại. Mở lại ticket không khôi phục quyền cũ. Nâng cấp hàng chờ từ bản trước v1.2.0 xóa mọi quyền đang có. Từ v1.2.0 chỉ giữ quyền còn đúng theo lịch sử của ticket.
- **Lệnh nói trực tiếp:** bot chép nguyên văn lời Owner vào `--lenh`. Lệnh có hiệu lực cho đúng một thao tác. Riêng ủy quyền và dừng ticket luôn cần lệnh trực tiếp.
- **Báo ngay:** Owner nhận tin về mỗi quyết định của bot, kèm câu được chép. Lấy lại và giao sang máy khác gộp thành một tin. Lời Owner luôn được chép đủ: phần khác rút gọn trước, còn dài thì gửi tiếp tin sau.
- **Câu hỏi đang ở chỗ bot thì chưa gửi cho Owner.** Bot trả lời xong thì Owner chỉ nhận tin về quyết định. Bot im lặng thì câu hỏi được gửi.
- **Mỗi yêu cầu gửi bot có một số.** Thư gửi lại giữ nguyên số để bot nhận ra bản lặp. Chuyển bước hoặc ủy quyền lại thì có số mới. Lời mời chọn máy không còn làm được, hoặc bot bị tạm dừng, thì khi làm được sẽ gửi lại với số có thêm đuôi, như `10-2`.
- **Bot không trả lời:** không gửi được thư cho bot, hoặc 10 phút không có dấu hiệu trên đúng ticket đó, thì chương trình tự chọn máy và báo Owner. Đề xuất cần duyệt quay lại danh sách của Owner. Mốc này được lưu và dùng chung cho Admin, báo cáo ngày và Số liệu.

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
| Đang gỡ | Không nhận việc mới, chờ lưu xong bước đang làm rồi chuyển việc. Không có việc thì gỡ ngay | Đã gỡ |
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

Trên máy trạm, làm theo nút "i" trong Admin. Chương trình được đặt ở `~/.agent-team` và tự chạy khi mở máy: systemd của người dùng trên Linux, launchd trên macOS, thư mục Startup trên Windows. Mỗi thư mục cài chỉ chạy một chương trình; mở thêm thì bản sau chờ đến khi bản trước dừng.

Khi máy chủ có bản mới, máy trạm tải lúc rảnh vào thư mục riêng `ban/<mã bản>`, kiểm mã băm rồi mới chuyển sang. Bản mới không khởi động được thì máy quay về bản trước và không thử lại bản đó. Cần Node 22.13 trở lên.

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

Ngoài thư mục này: `bots/orca-bot.mjs` (lệnh và thư của bot Orca), `roles/BOT-ORCA.md` (hướng dẫn cho bot), quy tắc ủy quyền trong `core/flow.mjs`, độ dài tin gửi Owner trong `core/owner-mail.mjs`, mốc cho báo cáo ngày trong `core/day-state.mjs`.

Dùng lại: vòng DEV và nhật ký của #119, hộp xác nhận, ô sao chép lệnh và kiểu dáng sẵn có của Admin. Không thêm thư viện.

## 7. Giới hạn

- **Không đo được token** của lượt sửa chạy qua Orca, vì Orca không báo. Thẻ Số liệu ghi rõ điều này.
- **Orca phải đang mở** trên máy trạm. Orca tắt giữa chừng thì chương trình chờ và thử lại.
- **Mức suy luận và model** được chuyển nguyên cho Orca. Hãng không nhận mức đó thì việc dừng và nêu lý do.
- **Chỉ DEV làm được trên máy trạm.** Đề xuất, tái hiện và nghiệm thu vẫn chạy ở máy chủ.
- **Liên kết (symlink) trong kho** không được gửi sang máy trạm.
- **Một gói tối đa 256 MB** sau giải nén.
- **Hai tên tệp chỉ khác chữ hoa và chữ thường** trong cùng thư mục bị từ chối, vì Windows và macOS coi là một tệp.
- **Quyền chạy của tệp:** việc đổi quyền chạy bị từ chối, kèm lý do. Máy Windows không đọc được quyền này nên giữ nguyên như bản gốc.
- **Hãng AI không trả lời giữa chừng:** chương trình không bấm giờ nên chờ đến khi Agent tự gọi lại hoặc dừng. Owner thấy dòng tiến độ cuối và dừng được ticket.
- **Orca tạo Agent xong nhưng mất phản hồi:** chương trình chưa biết mã của Agent đó, nên chỉ dọn được qua worktree đã ghi lại. Trường hợp này mới thử với Orca giả.
- **Máy tự kiểm hỏng** hiện trong Admin nhưng chưa có tin riêng cho Owner (EC-58).
- **Windows:** chương trình chạy sau khi tài khoản agent đăng nhập, không chạy khi máy mới bật.
- **Thời gian máy kết nối** đã có trong lịch sử máy nhưng thẻ Số liệu chưa đếm.

## 8. Kiểm thử

```powershell
node --test "agent-team/machines/test/*.test.mjs"
```

| Bộ kiểm thử trên Windows | Đạt | Trượt | Bỏ qua |
|---|---:|---:|---:|
| Lõi: hàng chờ, hợp đồng, số liệu, lệnh Owner, ủy quyền | 154 | 0 | 0 |
| Máy trạm | 113 | 0 | 0 |
| Các bot | 45 | 0 | 0 |
| QA & Release | 49 | 0 | 0 |
| Nhận tin và nhật ký | 72 | 0 | 1 |
| Bot Orca, dự án và bàn giao | 40 | 0 | 0 |
| GitHub giả lập (Python) | 59 | 0 | 0 |
| Admin qua HTTP (Python) | 11 | 0 | 0 |
| Trang Admin (Python) | 37 | 0 | 0 |

Bài bỏ qua kiểm quyền tệp của chủ sở hữu trên hệ POSIX. Các bộ Node cũng chạy trên Linux và macOS bằng quy trình của #135; kết quả từng lần nằm ở pull request.

113 bài của máy trạm dùng tiến trình, HTTP, Git và SQLite thật; Orca và Agent là giả. Các bài gồm: tải và chạy chương trình như một máy mới, sửa một ticket trên "máy khác" từ đầu đến bước lưu, tắt máy giữa chừng, Owner dừng ticket, gỡ máy khi đang có việc, tệp độc hại, đổi tài khoản khi hết hạn mức, dọn worktree còn sót, mất phản hồi giữa chừng, đổi tên tệp, tắt ngang lúc cập nhật và chạy hai chương trình cùng lúc.

### Chạy thật với Orca

Ngày 27/12/2026, trên một máy Windows: cổng máy, chương trình máy trạm, Orca 1.4.322 và Codex (`gpt-6-luna`, mức thấp) làm trọn việc mẫu trong 29 giây. Worktree được gỡ và tài khoản đang chọn trở về như cũ. Hai lần chạy đầu không đạt và lộ ba lỗi, đều đã sửa:

| Lỗi | Sửa |
|---|---|
| Chương trình dừng Agent ngay khi có `RESULT.json`, dù Agent còn đang sửa. Orca trả dạng rút gọn khi thiếu `--full` | Gọi `worker-show --full`; Orca giả trong bài kiểm thử nay trả đúng dạng này |
| Windows PowerShell đọc sai tiếng Việt, nên Agent không tìm ra chỗ cần sửa | Hướng dẫn Agent cách đọc và ghi UTF-8 |
| `Set-Content` thêm BOM vào đầu tệp mã | Như trên; việc mẫu nêu đúng lý do này |

**Chạy lại ở v1.2.0**, cùng máy và cùng model:

1. Lần đầu Codex sửa xong, chụp ảnh rồi không nhận được trả lời từ máy chủ của hãng trong hơn 5 phút. Tôi tắt ngang chương trình.
2. Lần sau chương trình dừng Agent cũ, gỡ worktree cũ và làm trọn việc mẫu trong 23 giây.
3. Sau đó Orca không còn worktree hay dự án của việc mẫu, và tài khoản đang chọn vẫn như cũ.

**Chạy ở v1.3.0 bằng Antigravity** (`gemini-4-neon`, mức thấp), cùng máy: việc mẫu đạt sau 52 giây tính cả lúc tạo worktree. Worktree và dự án của việc mẫu đã được gỡ, tài khoản đang chọn không đổi. Bản này chưa chạy lại với Codex thật.

Trang Admin được bấm thử trên Chromium ngoại tuyến ở 390 và 1440 px: hướng dẫn, thêm, duyệt, gỡ máy, bật và tắt tài khoản, ủy quyền nhanh.

**Chưa kiểm:** máy Linux và macOS thật, Tailscale, máy trạm ở xa, một ticket thật, đổi giữa các tài khoản thật, hãng khác Codex và Antigravity, một bot Orca thật, tự chạy sau khi khởi động lại máy.

### Kiểm tra chéo bằng Codex (v1.2.0)

Phiên Codex không viết bản v1.1.0 đã đọc bản đó và tìm ra 28 mục: 2 chặn merge, 25 nên sửa, 1 nhỏ. Cả 28 mục đã sửa và có bài kiểm thử. Hai mục chặn merge:

| Mục | Lỗi ở v1.1.0 | Nay |
|---|---|---|
| 01 | Mất phản hồi của cổng đúng lúc Agent hoàn tác một tệp thì máy chủ giữ bản tạm mà vẫn báo thành công | Gửi lại gói chưa xác nhận trước khi tính thay đổi tiếp |
| 02 | Đổi tên tệp chỉ khác chữ hoa và chữ thường làm mất tệp trên Windows | Xóa tên cũ trước rồi mới ghi tên mới |

Các mục còn lại:

- **Ủy quyền (03 đến 06, 27):** bot trả lời không mở lại lượt sửa; ủy quyền nhanh gắn với bản đang xem; quyền hết khi PR có nội dung lạ hoặc merge lỗi; câu trả lời của bot mở lại lượt hỏi của BA như Owner trả lời.
- **Thư và tin (07 đến 10, 28):** tính giờ chờ bot theo từng ticket; thư không mất và nhận ra được bản lặp; ủy quyền lại thì gửi yêu cầu mới; báo đủ mọi quyết định; Số liệu đếm cả lúc chờ Owner sau khi thu hồi quyền.
- **Đồng bộ và việc đang giao (11 đến 13, 15, 23 đến 25):** một chương trình cho mỗi máy; mã việc ngẫu nhiên; gửi lại dấu lưu bước bị mất; việc đã dừng không sống lại; bản gốc không lẫn tệp vừa thêm; nhận ra sửa cùng kích thước; đọc được tệp kết quả có BOM.
- **Máy và tài khoản (14, 16 đến 22, 26):** gỡ máy lúc đang thử hoặc lúc DEV tạm dừng không bị kẹt; máy mất kết nối không được chọn; kết quả cũ không che lỗi hết hạn mức; trả lại tài khoản sau khi tắt ngang; nhớ việc chưa dọn được để dọn tiếp; cài đè và cập nhật dở không làm hỏng máy; báo giờ chạy lại khi hết hạn mức.

### Kiểm tra chéo lần 2 bằng Codex (v1.3.0)

Hai phiên Codex đọc bản v1.2.0 với hai phạm vi riêng: máy trạm và ủy quyền. Kết quả có 30 mục cần sửa, trong đó 4 mục chặn merge. Cả 30 mục đã sửa và có bài kiểm thử. Bốn mục chặn merge:

| Lỗi ở v1.2.0 | Nay |
|---|---|
| Gói đến muộn trong cùng lượt ghi đè bản sửa cuối | Mỗi lần gửi có số tăng dần; cổng bỏ qua gói cũ |
| Máy thay thế còn chờ duyệt nhận được việc của máy cũ cùng tên | Việc gắn với đúng lần đăng ký của máy |
| Nâng cấp hàng chờ giữ quyền cũ của ticket đã dừng hoặc gặp sự cố | Nâng cấp từ bản trước v1.2.0 thu hồi mọi quyền một lần, có ghi lịch sử. Từ v1.2.0 xem lượt lần 3 |
| Lập lại đề xuất rồi thì khách bổ sung không còn làm hết quyền | Ticket nhớ đã có lần duyệt trong cùng lần ủy quyền |

Các mục còn lại:

- **Đồng bộ:** băm lại mã khi có ghi chú bước; dấu lưu bước lấy từ đĩa; kiểm toàn bộ gói rồi mới ghi, lỗi giữa chừng thì khôi phục; giới hạn số byte nhận vào trước khi giải nén; chỉ bỏ qua tệp tạm do chương trình tạo.
- **Cài, gỡ và cập nhật:** cấu hình mới nằm ở tệp riêng cho đến khi cổng xác nhận; gỡ máy rồi vẫn dọn tiếp phần còn sót; bản đã quay lui không tải lại.
- **Orca:** worktree có dấu riêng, không khớp thì không xóa; chưa xác nhận Agent cũ đã dừng thì chưa mở Agent mới; `RESULT.json` phải đọc được mới tính là xong; tìm lại terminal và dự án khi mất phản hồi lúc tạo; việc bị đổi thì hủy ngay.
- **Quyền của bot:** đổi sang máy khác luôn tính một lượt; Điều phối nhường bot cả khi lấy lại việc cũ; mời lại khi có máy; tạo ticket từ Admin không kèm quyền; bot thấy lời Owner đã trả lời, tách khỏi lời khách.
- **Tin báo và số liệu:** câu hỏi đã có trả lời thì không gửi cho Owner; lời Owner được chép đủ; mỗi yêu cầu chỉ báo bot im lặng một lần; Admin, báo cáo ngày và Số liệu dùng chung mốc chờ Owner; bot chủ động đổi máy không tính là mất máy.

Người viết và phiên Codex đã sửa chung các bản này.

### Kiểm tra chéo lần 3 bằng Gemini (v1.4.0)

Một phiên Gemini độc lập đọc bản v1.3.0 và chứng minh 7 mục bằng chương trình chạy được, 1 mục chặn merge. Đã sửa 6 mục, mỗi mục có bài kiểm thử:

| Lỗi ở v1.3.0 | Nay |
|---|---|
| **Chặn merge:** nâng cấp hàng chờ v1.2.0 giữ quyền toàn bộ dù phạm vi đã đổi hoặc ticket đã dừng | Chỉ giữ quyền còn đúng theo lịch sử của ticket, phần còn lại bị thu hồi và có ghi lịch sử |
| Máy đang nghỉ hoặc đã gỡ vẫn nhận lượt sửa, hoặc ticket được chọn từ trước | Lượt sửa về hàng chờ để máy khác nhận; lệnh giao cho máy đó bị từ chối |
| Ticket chỉ đang chờ máy chặn câu hỏi cho Owner của ticket khác | Ticket chỉ có thể chờ được xét sau cùng |
| Vài giây trước khi bot Orca nhận thư bị tính là chờ Owner | Không tính, nếu bot giữ việc đến lúc quyết |
| Cài lại máy đời cũ hỏng mãi khi lần cập nhật trước để lại thư mục dở | Thư mục không chạy được thì thay bằng bản vừa tải |
| Máy trạm nhận đường dẫn của máy chủ; máy chủ Windows giao cho Linux thì đường dẫn sai dấu | Gửi một tên thay thế, máy trạm tự điền thư mục của nó |

Mục thứ 7 giữ nguyên có chủ ý: Orca không trả lời thì máy trạm vẫn xóa thư mục việc, để dữ liệu của khách không nằm lại.

Trong đợt này còn sửa ba lỗi do lần chạy trên Linux và macOS và người viết tìm ra:

- Chương trình không chạy, hoặc khởi động lại liên tục, khi thư mục của nó được mở qua liên kết (thư mục tạm của macOS là như vậy).
- Nhật ký bước trên Linux và macOS có thể bỏ sót một sửa đổi cùng độ dài ngay sau một lệnh Git.
- Bản đã chạy tốt có thể tự lùi về bản cũ khi máy tắt giữa lúc khởi động.

### Kiểm tra chéo lần 4 bằng Gemini (v1.5.0)

Phiên Gemini thứ hai đọc phần sửa của v1.4.0 và kết luận không còn lỗi chặn merge. Hai lỗi còn lại đã sửa, mỗi lỗi có bài kiểm thử:

| Lỗi ở v1.4.0 | Nay |
|---|---|
| Lượt sửa sau QA hoặc CI vẫn về máy đã mất kết nối hay vừa nối lại chưa đủ 10 phút | Về hàng chờ để máy đang ổn định nhận; lệnh giao cho máy đó bị từ chối |
| Khách bổ sung hoặc đổi mức ưu tiên lúc bot Orca đang giữ việc thì vài giây bị tính là chờ Owner | Thời gian của bot tính liền một mạch, không cắt theo từng sự kiện |

Phiên thứ ba đọc lại hai bản sửa này: không còn lỗi chặn merge. Một lỗi nhỏ còn lại cũng đã sửa: đồng hồ nhảy một mili giây lúc bot Orca quyết thì việc đó bị đếm là chờ Owner.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-27 | Bản đầu |
| v1.1.0 | 2026-12-27 | Việc trên máy trạm chạy qua Orca, nhiều tài khoản AI, bot Orca và ủy quyền toàn bộ |
| v1.2.0 | 2026-12-27 | Sửa 28 mục từ lượt kiểm tra chéo bằng Codex; mỗi bản cập nhật một thư mục, quyền hết khi dừng hoặc merge |
| v1.3.0 | 2026-12-27 | Sửa 30 mục từ lượt kiểm tra chéo lần 2: đồng bộ, đăng ký máy, dọn trong Orca, quyền của bot, tin báo và số liệu |
| v1.4.0 | 2026-12-27 | Sửa 6 mục từ lượt kiểm tra chéo lần 3 và 3 lỗi gặp khi chạy trên Linux và macOS |
| v1.5.0 | 2026-12-27 | Sửa 2 mục từ lượt kiểm tra chéo lần 4: máy chưa ổn định không nhận lượt sửa, số liệu chờ Owner |
