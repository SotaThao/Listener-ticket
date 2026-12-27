---
type: doc
title: "Engineering #119 · Hệ thống năm bot"
version: "1.10.0"
status: draft
area: platform
created: 2026-12-26
owner: AlexChu
---

# Engineering #119 · Hệ thống năm bot

- **Ticket:** #119 · **Nhánh tích hợp:** `staging`
- **Phiên bản** v1.10.0 · **Harness** AlexChu · **Thực hiện** Claude Code và Codex
- Năm phần đã có kiểm thử cục bộ với AI, GitHub và Telegram giả lập. Chưa cài lên máy vận hành.

## 1. Phạm vi

| Phần | Nội dung | Trạng thái |
|---|---|---|
| 1 | Hàng chờ ticket, quyền từng vai, tin chờ gửi | Xong |
| 2 | DEV và QA & Release, có nhật ký từng bước (#116) | Xong |
| 3 | Listener với bộ nối Telegram Bot, và BA | Xong |
| 4 | Điều phối (máy, quota) và trang **Agent system** trong Admin | Xong |
| 5 | Hợp đồng giữa các vai, mã tiêu chí, trả lại đồng đội, lưu ý và bộ tài liệu từng ticket | Xong |

Hệ này tách hai thứ:

- **Vai** (`roles/`, `bots/`): cách làm việc của từng bot. Không tệp nào ở đây nhắc tên một dự án; có test chặn việc đó.
- **Dự án** (`projects/<mã>.json` và `<mã>.md`): kho mã, website, tệp được sửa, lệnh kiểm tra, cách triển khai, và điều agent cần biết về dự án.

Một bộ bot phục vụ mọi dự án. Ticket mang mã dự án từ lúc giao việc: Owner chọn khi giao, hoặc lấy theo kênh đã gán. Bot nhận ticket nào thì đọc hồ sơ dự án của ticket đó. Dự án chưa có hồ sơ thì không giao việc và không gán kênh được.

Hệ này nằm trong `agent-team/`, có dữ liệu và tiến trình riêng. Nó gọi lại mã có sẵn của `listener/` mà không sửa. Ngoại lệ duy nhất là Admin: thêm một trang, và trang đó không hiện nếu không đặt `AGENT_TEAM_FILE`. Cần Node 22.13 trở lên, không cài thêm gói nào.

## 2. Dùng lại và viết mới

| Việc | Dùng lại từ `listener/` | Viết mới, vì chưa có |
|---|---|---|
| Chạy agent, đổi vendor, sandbox | `vendor-agent.mjs`, `sandboxed` của GĐ3 | Không có |
| Phân tích, tái hiện | Cách đọc `PLAN.json` của GĐ2 | Hướng dẫn theo vai trong `roles/` |
| Sửa, kiểm tra, kiểm trang thật | Bản sao mã nguồn, cách đọc kết quả và ảnh của GĐ3 | `bots/job.mjs`: GĐ3 viết cứng kho mã, lệnh và tệp của một dự án, nên phần đó viết lại theo hồ sơ dự án. Thêm nhật ký từng bước |
| Đọc PR, CI, bằng chứng triển khai | `delivery_worker.py`, `delivery_flow.py`, `delivery_github.py` | `bots/github_cli.py`: đưa bản sửa lên và merge theo kiểu hỏi lại được |
| Che bí mật trong issue | `issue_format.py`, `code_redact.py` | Thêm mẫu cho cách viết bằng lời |
| Model, quota | Bảng model và tệp quota của Admin | Đọc quota để hỏi Owner từ 95% |
| Admin | Đăng nhập, mật khẩu, hộp xác nhận, thanh tiến trình, khung theo dõi agent, giao diện | `team.js`, `agent_team_admin.py`, `core/owner.mjs` |
| Hàng chờ, phân vai, kênh, máy | Không có | `core/`, `bots/listener.mjs`, `bots/coordinator.mjs` |

### Kết quả rà mã Python

Chỉ dùng lại phần đọc GitHub. Phần ghi của GĐ3 không dùng lại vì gắn chặt với dữ liệu của tg-triage. Lúc rà thấy các điểm sau trong mã cũ. PR này **không sửa** chúng; hệ mới tự chặn những điểm có ảnh hưởng tới nó.

| Chỗ | Vấn đề |
|---|---|
| `github_issues.py`, `delivery_github.py` | Một số phản hồi HTTP hỏng thoát ra ngoài phần xử lý lỗi. Ở `github_issues.py`, nơi gọi không phân biệt được "chắc chắn chưa tạo" (401, 403, 422) với "chưa rõ" |
| `delivery_worker.py`, bước merge | `main` có thể đổi giữa lúc kiểm và lúc merge |
| `delivery_flow.py` | Kiểm tra khác ngoài CI chính bị lỗi thì không được tính |
| `admin.py` | Chỉ liệt kê 100 báo cáo mới nhất |

### Các tệp

| Tệp | Việc |
|---|---|
| `roles/TEAM.md`, `roles/*.md` | Quy tắc chung đứng trước hướng dẫn vai trong mọi lần gọi AI, kể cả khi Listener chưa có ticket |
| `projects/<mã>.json`, `.md`, `core/projects.mjs` | Hồ sơ dự án, và nơi đọc, kiểm hồ sơ |
| `bots/tg-triage.mjs` | Cửa duy nhất gọi mã Node của tg-triage. Một số tệp bên đó mang tên dự án đầu tiên; không đổi tên vì bản đang chạy dùng chúng (MM-108) |
| `core/contracts.mjs` | Hợp đồng, kiểu dữ liệu và phép kiểm độ phủ tiêu chí |
| `core/flow.mjs`, `core/team.mjs` | Trạng thái, quyền, hạn mức trả lại và lịch sử trong SQLite |
| `bots/context.mjs`, `bots/handoff.mjs` | Dựng thư mục ticket, tài liệu bàn giao và nội dung gửi từng vai từ hàng chờ |
| `core/owner.mjs` | Những gì Admin được hỏi và Owner được quyết |
| `core/status.mjs` | Lệnh chỉ đọc: xem hàng chờ hoặc lịch sử một ticket. Không nâng cấp hàng chờ cũ |
| `bots/run.mjs` | Chạy một bot. Mỗi bot là một tiến trình riêng |
| `bots/listener.mjs`, `channels/telegram-bot.mjs`, `ba.mjs` | Nhận tin, tạo ticket, gửi tin; làm rõ yêu cầu |
| `bots/dev.mjs`, `qa.mjs`, `job.mjs`, `journaled.mjs`, `png.mjs` | Đề xuất, sửa, tái hiện, nghiệm thu; làm trong bản sao riêng; nhật ký từng bước; kiểm ảnh PNG đọc được |
| `bots/release.mjs`, `github.mjs`, `github_cli.py` | Phần chương trình của QA & Release |
| `bots/coordinator.mjs`, `quota.mjs` | Giao máy, chuyển máy, báo Owner |
| `core/kpi.mjs`, `bots/summary.mjs` | Đếm số liệu từ lịch sử ticket; viết báo cáo ngày và tuần |

## 3. Trạng thái và bot

| Trạng thái | Bot nhận việc | Sự kiện → trạng thái kế |
|---|---|---|
| `dang-lam-ro` | BA | `hoi-khach` → `cho-khach`; `ro-loi` → `dang-tai-hien`; `ro-viec` → `dang-de-xuat` |
| `cho-khach` | — | Listener: `khach-tra-loi` → `dang-lam-ro`, thu hồi quyền tự merge; Owner trả lời thay: `tra-loi` |
| `dang-tai-hien` | QA | `tai-hien-duoc` → `dang-de-xuat`; `khong-tai-hien` → `dang-lam-ro` |
| `dang-de-xuat` | DEV | `tra-ba` → `dang-lam-ro`, `tra-qa` → `dang-tai-hien`, hết lượt → `cho-owner`, `de-xuat` → `cho-duyet` |
| `cho-duyet` | — | Owner: `duyet` → `san-sang`; `tra-lai` → `dang-de-xuat` |
| `san-sang` | Điều phối | `giao-may` → `dang-lam` |
| `dang-lam` | DEV trên máy được giao | `tra-ban-sua` → `dang-kiem`; Điều phối: `mat-may` → `dang-chuyen` |
| `dang-chuyen` | Điều phối | `giao-may` → `dang-lam` |
| `dang-kiem` | QA, phần AI | `nghiem-thu-dat` → `dang-giao`; `khong-dat` → `dang-lam`, hoặc `san-sang` nếu máy đang làm ticket khác |
| `dang-giao` | QA & Release, phần chương trình | `da-tao-pr` → `cho-merge`; `khong-dat` → `dang-lam` |
| `cho-merge` | — | Chương trình: `bat-dau-merge` (giữ nguyên trạng thái, cần ủy quyền); `da-merge` → `da-trien-khai`; `ci-loi` → `dang-lam`; `merge-loi` → `cho-owner`; `thieu-bang-chung` → `dang-kiem` |
| `da-trien-khai` | QA | `kiem-dat` → `hoan-thanh`; `kiem-khong-dat` → `cho-owner` |
| `cho-owner`, `da-dung` | — | Owner: `tra-loi`, chọn nơi ticket quay về |

`dang-giao` cũng hiện là "Đang kiểm". Nó tách riêng để AI báo đạt vẫn chưa đủ tạo PR. `da-dung` là trạng thái khi Owner dừng ticket. Bản sửa bị trả khi máy đang bận thì ticket chờ ở `san-sang` và vẫn giữ các tệp của nó. Mọi bot đang giữ ticket đều có `hoi-owner` → `cho-owner`, trừ lúc kiểm bản đã triển khai.

### 3.1. Hợp đồng bàn giao

`CONTRACTS` trong `core/contracts.mjs` quy định dữ liệu giao qua hàng chờ. Bot đọc tệp kết quả của vai mình và chuyển thành sự kiện. `team.create` kiểm đầu vào khi tạo ticket. Với ticket đã có, `flow.next` kiểm trạng thái, vai, trường bắt buộc và mã tiêu chí trước khi chuyển bước. Lỗi nêu tên trường sai hoặc thiếu. Trong bảng, mỗi trường là chuỗi không rỗng nếu không ghi kiểu khác.

| Bên giao → bên nhận | Sự kiện | Trường bắt buộc | Khi nào nhận | Có thể dựa vào | Bên nhận tự kiểm |
|---|---|---|---|---|---|
| Listener → BA | `tao` | `du_an` (mã), `so` (số nguyên dương), `tieu_de`, `noi_dung`, `nguon` | Có số ticket | Tin gốc và dự án | Yêu cầu và tiêu chí |
| BA → Listener | `hoi-khach` | `cau_hoi` | Có khách cần hỏi | Câu hỏi BA | Kênh, quyền gửi và tin gốc |
| Listener → BA | `khach-tra-loi` | `noi_dung` | Đang chờ khách | Phản hồi từ kênh | So với yêu cầu và quyết định của Owner |
| BA → QA | `ro-loi` | `tom_tat`, `hien_tuong`, `mong_doi`, `tieu_chi` (1–6 câu), `uu_tien` (1, 2, 3), `do_kho` (`de`, `vua`, `kho`) | Rõ hành vi mong đợi | Tiêu chí BA | Tái hiện và ghi quan sát |
| BA → DEV | `ro-viec` | Như `ro-loi`, thay `hien_tuong` và `mong_doi` bằng `pham_vi` | Việc mới đã rõ | Tiêu chí BA | Đối chiếu mã, phạm vi và cách kiểm |
| QA → DEV | `tai-hien-duoc` | `cach_tai_hien` | Đã ghi bước gây lỗi | Quan sát của QA | Nguyên nhân trong mã |
| QA → BA | `khong-tai-hien` | `ly_do` | Chưa thấy lỗi | Điều QA đã thử | Điều kiện còn thiếu |
| DEV → BA | `tra-ba` | `ly_do`, `cau_hoi` | Trước duyệt, còn lượt và tiêu chí mơ hồ | Vướng mắc của DEV | Tin gốc và tiêu chí |
| DEV → QA | `tra-qa` | `ly_do`, `cau_hoi` | Trước duyệt, còn lượt và ticket lỗi | Thông tin còn thiếu | Tái hiện lại, bổ sung bằng chứng |
| DEV → Owner | `de-xuat` | `main` (SHA lúc đề xuất), `nguyen_nhan`, `cach_sua`, `tep` (danh sách đường dẫn tương đối), `ke_hoach.checks` (danh sách phép kiểm) | Đã rà tệp được sửa | Phạm vi đề nghị | Tiêu chí, rủi ro và phạm vi |
| Điều phối → DEV | `giao-may` | `may`, `model`, thêm `ly_do` khi chuyển máy | Đã duyệt, máy rảnh, không tranh tệp | Máy, model và phạm vi | Phiên bản mã và bước đã lưu |
| DEV → QA | `tra-ban-sua` | `ban_sua`, `thay_doi`, `cac_buoc` (danh sách), `checks` (danh sách kết quả) | Có bản sửa sau duyệt | Mã tham chiếu bản sửa | Toàn vẹn và từng tiêu chí trên bản sao |
| QA → Giao | `nghiem-thu-dat` | `bang_chung`, `criteria` (danh sách quan sát), `ban_sua`, `anh`, `sha256` | Mọi tiêu chí đạt, có ảnh | Kết luận QA | Đúng bản sửa, chạy lại lệnh dự án |
| QA → DEV | `khong-dat` | `ly_do`, `cach_thu` (danh sách), `criteria` (danh sách quan sát) | Còn lượt sửa | Điều QA thấy | Tái hiện, sửa trong phạm vi duyệt |
| Giao → QA | `thieu-bang-chung` | `ly_do` | Ảnh nghiệm thu thiếu hoặc khác mã băm, trước khi tạo PR, cập nhật nhánh hoặc tự merge. Không trừ lượt sửa | Lý do Giao trả | Kiểm lại và chụp lại ảnh |
| Giao → DEV | `khong-dat` hoặc `ci-loi` | `ly_do` | Lệnh dự án hoặc CI lỗi, còn lượt sửa | Kết quả lệnh | Nguyên nhân và bản sửa |
| Giao → QA | `da-merge` | `commit`, `boi` (`owner` hoặc `chuong-trinh`) | Đã xác nhận triển khai | Commit đã lên | Kiểm lại trang thật |
| QA → Listener | `kiem-dat` | `bang_chung`, `criteria` (danh sách quan sát) | Trang thật đạt | Kết luận QA | Có khách và đúng kênh trước khi báo |
| QA → Owner | `kiem-khong-dat` | `ly_do`, `criteria` khi có kết luận | Còn lỗi hoặc chưa kiểm được | Lý do QA báo | Bằng chứng và bước tiếp theo |

Owner giao trực tiếp thì chương trình đặt `nguon` là `owner`, không tạo tin gửi khách. Trường `luu_y` tùy chọn ở mọi bước, là danh sách các câu không rỗng, mỗi câu một dòng. Khối nhiều dòng hoặc có tiêu đề bị từ chối, để nhật ký suy nghĩ của DEV không đi theo lưu ý (MM-75).

Các trường mới chỉ bắt buộc ở lần bàn giao mới. Ticket đang dở với đề xuất hoặc kết luận cũ vẫn đi tiếp đến hết. Khi DEV bắt đầu mà `main` đã đổi đúng tệp trong đề xuất, ticket chuyển Owner để đề xuất lại.

**Mã tiêu chí.** Vị trí trong `tieu_chi` xác định `TC-1`, `TC-2`… Cách lưu của BA giữ nguyên. Mỗi dòng `checks` trong `PLAN.json` và `RESULT.json` của DEV bắt đầu bằng `TC-n: nội dung`. Một mã có thể có nhiều phép kiểm. Nhắc mã khác ở giữa câu không tính là đã kiểm mã đó.

Trong `NGHIEM-THU.json` và kết luận kiểm trang thật, `criteria` có đúng một mục cho mỗi mã, thứ tự tùy ý. Mỗi mục gồm `id` (mã), `ok` (boolean) và `seen` (quan sát). Thiếu mã, thừa mã hoặc lặp mã đều bị từ chối. Chỉ báo đạt khi mọi `ok` đều đúng. Khi QA chọn `unsure`, Owner nhận lý do. Nếu chưa thể kết luận trên trang thật, chương trình ghi `chua_ket_luan: true` để phân biệt với xác nhận còn lỗi.

**Trả lại đồng đội.** Trong `PLAN.json`, DEV ghi `status` là `unclear`, `return_to` là `ba` hoặc `qa`, lý do ở `summary` và câu hỏi ở `questions`. Hàng chờ kiểm lần phân loại gần nhất của BA, đếm riêng từng chiều bằng lịch sử ticket. Lần trả thứ hai cùng chiều chuyển thành `hoi-owner`, giữ lý do và câu hỏi. Câu hỏi hoặc lý do chung chung như "chưa rõ" bị từ chối, không trừ lượt. Chỉ `tra-loi` có nội dung của Owner đặt lại cả hai lượt. Sau duyệt, đổi phạm vi hoặc tiêu chí phải qua Owner. Giới hạn một vòng sửa và hai lần chuyển máy giữ nguyên.

### 3.2. Tài liệu từng ticket

`ticketFolder` dựng lại `<home>/tickets/<mã>/ticket-<số>/context/ban-giao/` từ lịch sử, kể cả khi bot khởi động lại. Sau khi bot giao việc, chương trình cập nhật tài liệu cả khi phải chờ Owner hoặc đã kết thúc. Cả thư mục `context/` được dựng ở chỗ tạm rồi mới thay bản cũ. Lỗi xuất tệp được ghi lại, không làm lặp sự kiện đã lưu, và được dựng lại khi bot khởi động hoặc khi mở ticket trên Admin. Ticket, lịch sử và tin nhắn được đọc trong một giao dịch, nên tài liệu không trộn hai thời điểm. Trước khi gọi AI, chương trình phải dựng được tài liệu. Thư mục làm việc riêng của DEV và QA nhận bản sao.

| Tệp | Khi có dữ liệu |
|---|---|
| `so-ban-giao.md` | Thời điểm, bên giao và nhận, sự kiện kèm mã lượt, trạng thái, lý do, và lưu ý của từng lượt |
| `yeu-cau.md` | Tin gốc, bổ sung, tóm tắt, hiện tượng, mong đợi hoặc phạm vi, ưu tiên, độ khó và mã tiêu chí |
| `tai-hien.md` | Trang, các bước hoặc lý do chưa tái hiện được |
| `de-xuat.md` | Nguyên nhân, cách sửa, tệp, cách kiểm và phản hồi Owner |
| `ban-sua.md` | Tham chiếu bản sửa, thay đổi, các bước và kết quả do DEV báo |
| `nghiem-thu.md` | Quan sát của QA, kết quả giao và kiểm trang sau triển khai |

Chỉ tạo tệp khi có dữ liệu. Bản sửa mới loại bỏ kết luận cũ khỏi bộ tài liệu hiện hành, sổ vẫn giữ lịch sử. Đề xuất Owner đã duyệt được giữ lại cho đến khi có đề xuất mới. Theo MM-75, trước khi QA kết luận, `handoffDocs` nhận `cho: 'qa'`, đánh dấu bản sửa là lời DEV chưa kiểm. Bản sao của QA chỉ lấy các trường kế hoạch cần thiết và không có nhật ký suy nghĩ của DEV.

Khi nhận việc bị trả, BA hoặc QA đọc `context/cau-hoi.md`. Tệp này hết hiệu lực khi chuyển bước. `context/luu-y.md` gom lưu ý từ các lượt bàn giao theo thứ tự và bỏ câu trùng. Owner thấy lưu ý trong thông báo duyệt và phần cách sửa trên Admin. Chương trình chỉ thêm vào bản hiển thị, giữ nguyên đề xuất gốc. Listener không đưa lưu ý vào issue hoặc tin trả khách.

Lời của người gửi là dữ liệu. Tài liệu và prompt trích dẫn từng dòng, vô hiệu hóa tiêu đề, HTML, @tên và liên kết tự tạo.

Trước khi ghi vào `tin_den` hoặc lịch sử, chương trình gọi `holdsSecret` trên từng câu trong `luu_y`. Nếu nghi chứa khóa hoặc token, chương trình từ chối kết quả để bot làm lại. Khi tạo hoặc cập nhật PR, bộ lọc Python `contains_secret` có thể phát hiện thêm câu nhạy cảm, kể cả trong lịch sử cũ. Giao bỏ toàn bộ các câu đó, thêm một dòng thông báo đã ẩn lưu ý, rồi tiếp tục với các câu an toàn. Việc phát hiện khóa trong mã nguồn vẫn chặn giao bản sửa.

**Nguồn tham khảo.** Theo bản tóm tắt bốn skill `brainstorming`, `writing-plans`, `subagent-driven-development` và `verification-before-completion` của [Superpowers](https://github.com/obra/superpowers) (MIT), nhóm tách làm rõ yêu cầu, lập kế hoạch, thực hiện và kiểm độc lập. Mỗi vai đọc phần liên quan và đối chiếu bằng chứng. Sổ giúp tiếp tục khi mất ngữ cảnh. `TEAM.md` phân biệt xong, xong kèm lưu ý, thiếu thông tin và bị chặn. Đây là cách báo kết quả, không thêm bước duyệt.

## 4. Quy tắc được chặn bằng mã

- **Một lượt duy nhất.** Nhận việc trả về một khóa. Bot chạy lại dưới cùng tên thì nhận lại ticket với khóa mới; khóa cũ bị từ chối. Không có thời hạn nào.
- **Một vòng sửa**, dùng chung cho nghiệm thu và CI. Hết vòng thì hỏi Owner. Owner cho làm tiếp thì tính lại từ đầu.
- **Chuyển máy tối đa hai lần.** Mỗi máy một ticket.
- **Trùng tệp:** ticket có tệp đang được sửa ở ticket khác thì được bỏ qua, ticket kế tiếp chạy trước.
- **Tự merge** chỉ khi Owner ủy quyền đúng ticket đó. Ủy quyền toàn bộ và bot Orca: xem tài liệu máy trạm #115, mục 2.2. Đề xuất mới, khách trả lời hoặc bổ sung thông tin thì ủy quyền hết hiệu lực, và Owner được báo.
- **Một PR** cho mỗi ticket, kể cả khi sửa lại. Khi cập nhật, tiêu đề và ghi chú người duyệt tự viết được giữ nguyên.
- **Cùng một tin** chỉ tạo một ticket. Cùng việc từ hai kênh của một dự án thì gom vào một ticket và trả lời ở cả hai kênh. Không chắc thì Owner chọn trên Admin. Dự án còn issue đang tạo dở thì tin mới chờ, để cùng một việc không thành hai ticket. Tắt kênh lúc đó thì không tạo issue mới, nhưng vẫn hỏi GitHub xem issue đã có chưa: có thì thành ticket, chưa có thì nhóm tin chuyển cho Owner chọn. Owner đã tự nhập đúng số issue đó thì tin được gắn vào ticket của Owner.
- **Kênh còn ticket mở hoặc tin chờ** thì chưa đổi dự án được. Nhận hay không và thuộc dự án nào được quyết một lần khi tin tới và lưu trước khi tải ảnh, nên tắt kênh, đổi dự án hay tắt máy lúc đó không làm mất hoặc chuyển nhầm tin. Nếu kênh đã đổi dự án thì Owner quyết, và gắn được vào ticket của dự án cũ, dù danh sách người gửi mới không có người đó. Kênh đổi dự án khi đang chờ tin cũng vậy, kể cả sau đó đổi về hoặc đổi tiếp sang dự án khác. Khi đó Owner gắn được vào ticket của bất kỳ dự án nào kênh đã đi qua.
- **Khách trả lời muộn cho câu cũ** khi câu hỏi mới chưa gửi thì tính là bổ sung, kể cả khi câu mới đang chờ Owner chuyển hộ. Câu mới vẫn được gửi. Nếu câu mới chỉ chờ vì kênh đang tắt thì tin của khách tính là câu trả lời, vì câu đó có thể không bao giờ được gửi.
- **Owner trả lời thay khách** hoặc dừng ticket thì câu hỏi và yêu cầu chuyển hộ đang chờ bị hủy.
- **PR bị thêm tệp rồi merge tay:** chương trình so nội dung đã merge với bản đã nghiệm thu, lệch thì báo Owner.
- **GitHub từ chối cùng một yêu cầu ba lần liên tiếp (422)** thì chuyển Owner, việc sau chạy tiếp. Bản sửa mới hoặc nội dung mới được đếm lại từ đầu. Chỉ tính lần từ chối tạo, không tính lần GitHub không cho đọc danh sách issue. Lỗi tạm thời vẫn thử lại.
- **Khách bổ sung khi chưa duyệt:** bot đang giữ phải đọc lại rồi mới chuyển tiếp được.
- **Tin cho khách:** nếu chương trình tắt lúc đang gửi thì không tự gửi lại mà hỏi Owner. Tin cho Owner thì gửi lại đến khi có biên nhận. Mỗi lần gửi lại cho khách là một tin mới, nên trang cũ không quyết định nhầm cho lần sau. Cùng một thông báo chỉ gửi Owner một lần cho mỗi lần ticket vào một trạng thái.
- **Lịch sử** chỉ ghi thêm, không sửa và không xóa.
- **AI không giữ khóa GitHub.** Chỉ phần chương trình ghi lên GitHub, sau khi tự chạy lại build và test trên bản sao sạch.
- **Hỏi lại hàng chờ trước mỗi lần ghi GitHub.** Owner vừa dừng ticket, hoặc lượt đã đổi chủ, thì không ghi nữa. Quy tắc này gồm cả việc DEV tải ảnh lên, hỏi lại trước từng ảnh.
- **Kết quả xem PR** chỉ áp dụng cho đúng bước đã xem. Ticket đã chuyển bước thì xem lại.
- **Ghi GitHub lặp lại được.** Mất phản hồi thì lần sau nhìn GitHub trước, nên không tạo hai PR hay hai issue. Bot tắt thì tiến trình đang gọi GitHub cũng dừng. Không bao giờ ép đẩy nhánh.
- **Merge lần lượt.** PR trước lên trang thật rồi mới merge PR sau. Chưa rõ PR trước đã merge hay chưa thì tính là đang triển khai, dù ticket của nó đã dừng, đang chờ Owner, được làm lại với PR khác, hay Owner tự merge sau khi dừng. Ngay trước mỗi lần merge, chương trình xem lại cả PR đã đóng, vì có thể có người mở lại rồi merge. GitHub không cho xem một PR thì các PR sau chờ và Owner được báo. Triển khai lỗi thì chờ Owner quyết. Ticket của PR lỗi đã kết thúc thì Owner được báo một lần và các PR sau đi tiếp; nếu lần triển khai đó được chạy lại thì các PR sau lại chờ. Trang thật đã đi qua commit đó thì tính là đã lên. `main` đổi thì cập nhật nhánh và chờ CI chạy lại.
- **`main` đã đổi đúng tệp đang sửa** thì hỏi Owner, không ghi đè. Kiểm khi DEV bắt đầu, khi giao và ngay trước khi merge.
- **Quyền thực thi của tệp** được so trước khi merge.
- **Một dự án lỗi GitHub** không giữ việc giao của dự án khác.
- **Bước đã lưu và ảnh** gắn với từng lần duyệt. Đề xuất mới không dùng lại mã hay ảnh của lần trước. Merge lỗi rồi làm tiếp thì bắt đầu từ `main` mới.
- **Ảnh bằng chứng** của DEV và QA phải là PNG đọc được. Tên ảnh nghiệm thu chứa mã băm, nên lượt QA đã mất quyền không ghi đè được.
- **Owner duyệt đúng bản đang xem.** Đề xuất đã đổi sau khi mở trang thì phải xem lại.
- **Địa chỉ web trong issue** bị bỏ phần tham số, kể cả địa chỉ thiếu `https://`, có dấu nháy, hoặc chỉ có phần tham số. Mật khẩu và mã OTP trong tin được ẩn, có hay không có dấu hai chấm hoặc chữ "là", kể cả mật khẩu nằm trong địa chỉ web và mã viết tách nhóm. Khi không chắc thì ẩn, nên đôi khi một chữ thường đứng sau "mật khẩu" cũng bị ẩn.
- **Quota từ 95%** thì hỏi Owner trước khi giao, một lần cho mỗi lần duyệt.
- **Mất kết nối 60 giây** thì chuyển máy, trừ khi mọi máy đều mất kết nối. Máy quay lại phải ổn định 10 phút mới được nhận việc.
- **Listener:** AI chỉ phân loại tin. Phân loại sai ba lần thì Owner đọc trực tiếp, chọn từng tin để tạo ticket, gắn vào ticket có sẵn hoặc bỏ qua. Ảnh tải lỗi được thử ba lần. Ảnh chỉ được lưu khi người gửi nằm trong danh sách được nhận.

## 5. Chạy

**Dữ liệu hàng chờ.** Lần mở đầu tiên với mã mới, `openTeam` nâng SQLite từ phiên bản 1 hoặc 2 lên 3 trong một giao dịch. Phiên bản 3 thêm `tin.nguon` (trả lời kênh nào), `tin.hoi` (thuộc lượt hỏi hoặc lượt trạng thái nào) và `tin_den.du_an` (chỉ có khi kênh đổi dự án lúc đang nhận tin). Cột `tin_den.luu_y` kiểu `TEXT` cho phép giá trị rỗng và lưu danh sách dưới dạng JSON. Nhờ đó, Listener dừng sau khi phân loại vẫn giữ được lưu ý đến lúc tạo ticket. Lịch sử và cách lưu tiêu chí giữ nguyên. Trước khi nâng cấp cần sao lưu hàng chờ và đồng bộ mã cho mọi tiến trình dùng chung tệp này. Chương trình cũ không mở được hàng chờ phiên bản 3.

```
# Cách khuyến nghị: chạy bộ chạy quản lý toàn bộ các bot và nhận yêu cầu từ Admin
node agent-team/bots/run.mjs <cài đặt.json> tat-ca

# Chạy lẻ từng bot (tương thích ngược khi không dùng bộ chạy)
node agent-team/bots/run.mjs <cài đặt.json> listener|ba|dev|qa|giao|dieu-phoi
node agent-team/bots/run.mjs <cài đặt.json> dev <tên máy>
```

`tat-ca` tự tạo `home` và `team.sqlite` khi chưa có, chạy mỗi bot một tiến trình riêng (thêm `cong-may` khi có cấu hình cổng máy), tự khởi động lại bot lỗi theo mức chờ tăng dần và nhận các yêu cầu cần mạng từ trang Admin (xem thêm `admin-setup-140_engineering_261227_v1.0.0.md`). `dev` không kèm tên máy thì viết đề xuất, có tên máy thì sửa. Tắt lúc nào cũng được: chạy lại thì làm tiếp từ bước cuối.

Cài đặt được tách hai tệp: tệp máy chủ `<cài đặt.json>` giữ `home`, `models`, `routes`, `sandbox`, `quota`, `cong_may`; tệp của Owner `<home>/cai-dat.json` (do Admin ghi nguyên tử, quyền `0600`) giữ `ket_noi`, `bao_cao`, `nhat_ky`, `bot_orca`. Mục nào có trong `cai-dat.json` thì thay cả mục đó của tệp máy chủ; không có `cai-dat.json` thì chạy như tệp đơn cũ:

```json
{
  "home": "<thư mục riêng>",
  "models": "<tệp model của Admin>", "routes": "<tệp khóa của hệ này>", "sandbox": "<đường dẫn script sandbox của tg-triage>",
  "quota": { "codex": "<tệp>", "vendors": "<tệp>" }, "nhat_ky": { "<mã dự án>": "<địa chỉ repo nhật ký>" },
  "ket_noi": { "tg-thu": { "loai": "telegram-bot", "khoa": "<tệp chứa token>" } },
  "bao_cao": { "ket_noi": "tg-thu", "den": "<mã chat của Owner>", "gio": 18 }
}
```

### Báo cáo và số liệu

Bot Điều phối gửi một báo cáo mỗi ngày và một báo cáo mỗi Chủ nhật, lúc `bao_cao.gio` theo giờ Việt Nam (mặc định 18). Báo cáo ngày ghi việc đã xong, việc chờ Owner, số ticket chờ khách, sự cố và tình trạng máy. Báo cáo sau nối đúng mốc báo cáo trước, nên đổi giờ gửi hay chạy lại bot cũng không đếm sót hoặc đếm hai lần. Bot dừng qua giờ gửi thì gửi ngay khi chạy lại, gộp các ngày bị lỡ, tối đa bảy ngày. Không có việc gì thì không gửi. Mất biên nhận thì Owner có thể nhận lại đúng tin đó (MM-64). Tin bị từ chối ở lại hàng gửi, các tin sau được gửi trước.

Admin, thẻ **Số liệu**, đếm 7, 30 hoặc 90 ngày khi Owner bấm. Cách đếm:

- Chỉ dùng thao tác của Owner, CI, kết nối máy và kết quả trên trang thật. Bot không tự chấm điểm (MM-60).
- Thời gian là giá trị giữa. Lúc ticket chờ Owner được tách riêng, không tính cho máy hay model (MM-62).
- "Đạt ngay lần đầu" tính cho bản sửa đầu tiên sau mỗi lần duyệt, chốt khi merge hoặc khi bị trả lại. Merge đúng bản đã nghiệm thu là đạt, kể cả khi triển khai lỗi sau đó. Owner cho làm tiếp theo đề xuất cũ thì không tính là lần duyệt mới. Độ khó lấy theo lúc duyệt.
- Chờ Owner merge chỉ tính lúc ticket chưa được ủy quyền.
- Dưới 10 lượt thì chỉ hiện số, kèm nhãn chưa đủ để so sánh (MM-61).
- Lỗi lặp ở từ ba ticket trở lên được nêu ra. Tạo ticket cải tiến là việc của Owner (MM-63).
- Token lấy từ `usage.jsonl`. Một việc tính vào kỳ mà nó kết thúc.

### Thêm một dự án

1. **Tạo hồ sơ dự án ngay trên Admin** (thẻ **Dự án** → **Thêm dự án**): nhập mã, tên, kho GitHub rồi bấm **Đọc từ GitHub** để điền sẵn `ma_repo`, danh sách workflow và job/bước triển khai; phần kỹ thuật (mẫu tệp, lệnh, phát hành) được điền sẵn từ dự án mẫu. Admin kiểm hợp lệ theo đúng luật `readProject` trước khi lưu `<mã>.json` và `<mã>.md` vào `<home>/projects/` và ghi `nhat_ky` vào `<home>/cai-dat.json`. Vẫn có thể đặt tệp thủ công vào `agent-team/projects/` hoặc `<home>/projects/` (trùng mã thì bản trong `home` được dùng).
2. **Thêm khóa GitHub:** mở trang **Agent system** trong Admin, thẻ **GitHub**, bấm **Kết nối GitHub** để đăng nhập qua trình duyệt (hoặc dán khóa giới hạn quyền fine-grained). Yêu cầu được gửi qua bộ chạy `tat-ca` (Admin không tự gọi mạng). Một tài khoản phục vụ mọi dự án mà nó có quyền ghi; có thể thêm nhiều tài khoản cùng lúc. Cách cũ dùng tệp `routes` (`{ "id": <ma_repo>, "repo": "<repo>", "mode": "live", "token": "…" }`) vẫn được ưu tiên nếu có, còn không thì có thể bỏ trống `routes`. Lưu ý giới hạn: phiên trình duyệt dùng để tải ảnh bằng chứng (`GD2_GITHUB_SESSION`) vẫn dùng chung một phiên cho mọi dự án.
3. **Kết nối Telegram & gán kênh:** thêm kết nối ở thẻ **Telegram & Báo cáo** (bộ chạy kiểm token, webhook, chế độ riêng tư và tự chạy lại `listener`, `dieu-phoi`). Nhắn vào nhóm để bot nhìn thấy rồi bấm **Gán cho dự án** ngay ở danh sách nhóm chưa gán (có sẵn mã người gửi). Nếu nhập địa chỉ repo nhật ký ở bước 1, bộ chạy tự phát hiện thay đổi `nhat_ky` và chạy lại bot DEV.

| Trong `<mã>.json` | Ý nghĩa |
|---|---|
| `ten`, `repo`, `ma_repo`, `trang_that` | Tên, kho GitHub và mã số của kho, website đang chạy |
| `tep` | Mẫu đường dẫn: `duoc_sua`, `khong_tu_sua`, `kiem_thu_moi`, `bo_qua`, `tu_sinh` |
| `cai_dat`, `chuan_bi` | Cách cài thư viện và lệnh chuẩn bị. Bỏ trống nếu không cần |
| `kiem_tra` | Lệnh phải đạt trước khi tạo PR. `chay_lai`: cho chạy lại một lần |
| `phat_hanh` | Workflow, job, hai bước triển khai và tệp phiên bản dùng làm bằng chứng đã lên trang thật. `repo` khác kho của dự án thì hồ sơ bị từ chối |

Trong `home`, mỗi dự án có `projects/<mã>/` riêng cho bản sao mã nguồn, nhật ký, tiến độ và ảnh. Hai dự án có cùng số ticket không lẫn nhau.

`run.mjs` tự báo cho sandbox thư mục dữ liệu và ticket của hệ này. Những thứ sau vẫn lấy theo mặc định của tg-triage, đổi bằng biến môi trường: Codex và phiên đăng nhập (`MICROBIG_CODEX`, `CODEX_LOGIN`), vendor khác (`MICROBIG_VENDORS`), phiên tải ảnh bằng chứng (`GD2_GITHUB_SESSION`), Node và trình duyệt (`GD2_NODE`, `PLAYWRIGHT_BROWSERS_PATH`), Python (`AGENT_TEAM_PYTHON`).

Admin cần `AGENT_TEAM_FILE` (tệp `team.sqlite` trong `home`), và `AGENT_TEAM_PROGRAM` nếu mã không ở `/opt/agent-team`. Dịch vụ Admin đang chạy với `ProtectSystem=strict` và `MemoryMax=256M`. Khi cài phải thêm `ReadWritePaths` cho `home` và xem lại mức bộ nhớ, vì mỗi lần hỏi khởi động một tiến trình Node.

## 6. Giới hạn

- **Loại dự án:** hồ sơ hiện hợp với dự án có website, nhánh chính tên `main`, và triển khai bằng GitHub Actions có tệp phiên bản. Dự án không có website, ví dụ thư viện hay app di động, cần thêm mã. Sandbox chỉ có sẵn Node, trình duyệt và công cụ hệ thống; ngôn ngữ khác phải cài thêm.
- **Chuyển ticket sang dự án khác** chưa có. Giao nhầm thì dừng ticket và giao lại.
- **Quyền vào tệp dữ liệu.** Lõi chặn sai vai nhưng không xác thực người gọi. Ai ghi được tệp dữ liệu thì làm được mọi việc, nên agent không được có quyền vào đó. Admin chạy bằng tài khoản `tglistener`, vì vậy khi cài cần quyết định tài khoản và quyền của `home`.
- **Máy trạm ở xa** chạy qua cổng máy của #115, xem `worker-machines-115_engineering`. Chưa thử trên máy thật.
- **Báo cáo cho Owner** gửi qua một kết nối bot, chưa qua tài khoản Telegram của trợ lý.
- **Telegram:** bot trong nhóm phải tắt chế độ riêng tư mới đọc được tin. Mỗi token chỉ một hệ thống dùng.
- **Issue GitHub** không tự đóng và không tự bình luận.
- **Số liệu chưa đo được:** tin bị Listener bỏ sót, lỗi bị mở lại trong 14 ngày, thời gian máy kết nối, tiêu chí bị Owner sửa. Hàng chờ chưa ghi các dữ kiện này; Admin nói rõ thay vì hiện số 0.
- **Chưa có:** bộ nối kênh thứ hai.
- **Merge:** giữa lần xem cuối và lúc GitHub merge còn một khoảng rất ngắn. GitHub từ chối nếu nhánh của PR đã đổi, nhưng không từ chối nếu chỉ `main` đổi.

## 7. Kiểm thử

Chạy từ gốc kho trên PowerShell. Đặt `MICROBIG_GIT` trỏ đến Git khi cần. Thay `<AgentBuilder>` bằng thư mục chứa thư viện dùng chung của Admin và `<Chromium>` bằng tệp thực thi Chromium đã cài. Nếu thiếu biến `TG_TRIAGE_TEST_HEADLESS`, bộ Admin bỏ qua 22 bài trình duyệt. Dùng Chromium headless shell. Với Edge, 4 phép kiểm độ rộng màn hình báo trượt dù trang đúng.

```powershell
node --test "agent-team/core/test/*.test.mjs" "agent-team/bots/test/*.test.mjs" "agent-team/step-journal/test/*.test.mjs"
$env:PYTHONUTF8 = '1'
python -B -m unittest discover -s agent-team/bots/test -p test_github_cli.py
$env:PYTHONPATH = 'listener;listener/src;<AgentBuilder>/common/src'
$env:TG_TRIAGE_TEST_HEADLESS = '<Chromium>'
python -B -m unittest tests.test_agent_team_admin tests.test_admin_static
```

### Kiểm thử v1.8.0

| Bộ kiểm thử trên Windows | Đạt | Trượt | Bỏ qua |
|---|---:|---:|---:|
| Node, gồm lõi, bot và nhật ký từng bước | 263 | 0 | 1 |
| Python, phần giao GitHub giả lập | 57 | 0 | 0 |
| Admin, gồm Chromium ngoại tuyến | 45 | 0 | 0 |

Bài bỏ qua kiểm quyền tệp của chủ sở hữu trên hệ POSIX.

Dùng SQLite, kho Git tạm và tiến trình thật. AI, GitHub, Telegram và website triển khai được giả lập. Kiểm thử lần lượt bỏ hoặc đổi kiểu từng trường bắt buộc trong hợp đồng, kiểm giới hạn trả lại sau khi Owner trả lời và từ chối mã thiếu, thừa hoặc trùng. Một ticket dùng trực tiếp chín ví dụ JSON từ bảy hướng dẫn vai, từ lúc phân loại tin đến lúc Listener trả kết quả. Bài này kiểm cả hai chiều trả lại, sáu tệp trong thư mục thật của ticket và lưu ý chuyển đến PR.

Các bài khác kiểm việc mở lại hàng chờ cũ, thay bản sửa, lọc nhật ký DEV khỏi thư mục và prompt QA, xử lý lỗi ghi tài liệu, từ chối lưu ý chứa khóa và ẩn câu nhạy cảm khi giao lại. Bài kiểm thử Admin dùng mẫu đề xuất có mã tiêu chí, giữ nguyên các phép kiểm.

Kiểm thêm trên Chromium ngoại tuyến ở chiều rộng 390 và 1440 px. Dùng đề xuất do `core/owner.mjs` đọc từ SQLite tạm trong phản hồi HTTP giả lập, mỗi lưu ý hiện đúng một lần trước khi duyệt. Thẻ Đề xuất hiện `ke_hoach.checks` ở mục "DEV sẽ kiểm" để Owner xem trước khi duyệt. Màn hình xử lý tin chưa rõ và ô nhập mã tin đã tới được bấm thử ở cả hai chiều rộng.

Đã tạo hàng chờ bằng mã cũ (phiên bản 2) có ticket chờ khách, chờ duyệt và đang giao, rồi mở bằng mã mới. Trạng thái giữ nguyên, câu hỏi cũ gửi đúng kênh, đề xuất và kết luận cũ đi tiếp được.

### Các phần trước

Đã cố tình làm hỏng 42 chỗ trong mã phần 2 đến 4. Lần đầu test bắt được 31 chỗ. Trong 11 chỗ còn lại, chín chỗ đã bổ sung test, một chỗ là điều kiện thừa đã bỏ, một chỗ có hai lớp kiểm khác chặn (quyền merge). Ở lần kiểm trước, trang Admin đã được bấm thử bằng Edge ở cỡ máy tính và điện thoại, nền sáng và nền tối.

Dự án thứ hai được thử bằng một kho giả có thư mục, lệnh và cách đặt kiểm thử khác hẳn, chạy chung bot và trùng số ticket với dự án thứ nhất. Hồ sơ Microbig được so với các hằng số trong mã tg-triage.

### Rà chéo độc lập

Một agent không tham gia viết đã đọc toàn bộ thay đổi và dựng lại lỗi bằng SQLite tạm và dịch vụ giả.

**Đã sửa, có kiểm thử:**

- BA đổi tiêu chí sau khi duyệt thì lượt duyệt và quyền tự merge hết hiệu lực.
- Quyết định cho cả nhóm tin, và sự kiện cùng các tin tạo ra nó, được lưu trong một giao dịch. Dừng giữa chừng không tách ticket hay dùng lại câu trả lời.
- Một kênh không phân loại được không giữ lại ticket đã quyết định ở kênh khác.
- QA nhận ảnh của bản sửa mới nhất, và chỉ nhận báo cáo, ảnh do chính QA để lại khi tái hiện. Kết quả bị hàng chờ từ chối, hoặc lần sau không tái hiện được, thì không đưa cho DEV.
- Báo cáo tái hiện trống bị từ chối. Thiếu bằng chứng thì báo đúng chỗ, ví dụ `criteria.TC-2.seen`.
- Tiêu đề, commit, nguyên nhân và thay đổi trên PR đi qua cùng bộ lọc với issue. Ẩn cả mật khẩu có khoảng trắng, số điện thoại và liên kết `www`.
- PR đã đóng sau khi mất phản hồi được dùng lại, không tạo PR thứ hai. Tệp đổi tên bị tính là khác nội dung. Nội dung PR và issue có giới hạn kích thước.
- Trước khi tạo issue, tìm qua mọi trang, cả issue đã đóng. Trang nào không đọc được thì thử lại sau, không tạo issue.
- Các lỗi còn lại của Listener, GitHub, hợp đồng và tài liệu, theo quy tắc ở mục 3.1, 3.2 và 4.

### Kiểm tra chéo bằng Codex (v1.5.0)

Một phiên Codex độc lập đọc bản v1.4.0 và viết mã dựng lại lỗi. Kết quả là 32 lỗi: 9 lỗi chặn merge, 22 lỗi nên sửa và 1 lỗi nhỏ. Cả 32 đã sửa. Quy tắc mới nằm ở mục 3 và 4. Chín lỗi chặn merge:

| Mã | Lỗi ở v1.4.0 | Nay |
|---|---|---|
| C01 | Khách trả lời sau khi duyệt mà quyền tự merge vẫn còn | Thu hồi quyền và báo Owner |
| C02 | Tự merge đè tệp mà `main` đã đổi sau khi duyệt | Kiểm lại ngay trước merge, có đổi thì hỏi Owner |
| C03 | Vẫn ghi GitHub sau khi Owner dừng ticket | Hỏi lại hàng chờ trước mỗi lần ghi |
| C04 | Merge PR sau khi chưa rõ PR trước đã lên trang thật chưa | Tính là đang triển khai, dự án đó chờ |
| C05 | Tạo issue lỗi một lần thì cùng phản ánh thành hai ticket | Tin mới chờ và nhập vào nhóm đang tạo |
| C06 | Tin nhận ở dự án cũ lên kho của dự án mới | Tin giữ dự án lúc nhận |
| C07 | Lệnh xem trạng thái tự nâng cấp hàng chờ | Mở chỉ đọc |
| C08 | Tham số riêng tư trong địa chỉ web hiện ở issue | Bỏ tham số ở tiêu đề và nội dung |
| C09 | Owner có thể duyệt đề xuất khác với bản đang hiện | Đọc trong một giao dịch và so phiên bản khi duyệt |

### Kiểm tra chéo lần 2 bằng Codex (v1.6.0)

Phiên Codex thứ hai đọc bản v1.5.0. 25 trong 32 lỗi cũ đã hết, 7 lỗi còn sót ở một nhánh. Báo cáo có 20 mục, gồm cả 7 lỗi còn sót: 8 mục chặn merge và 12 mục nên sửa. Cả 20 đã sửa và có kiểm thử. Tám mục chặn merge:

| Mã | Lỗi ở v1.5.0 | Nay |
|---|---|---|
| B01 | Tắt rồi bật kênh khi issue tạo dở thì thành hai ticket | Nhóm tin chuyển cho Owner khi tắt kênh |
| B02 | PR trước chuyển cho Owner hoặc bị dừng thì PR sau merge ngay | Vẫn chờ PR trước |
| B03 | Dấu nháy trong địa chỉ web làm lộ tham số | Bỏ đến hết địa chỉ |
| B04 | DEV tải ảnh lên GitHub sau lệnh dừng | Hỏi lại ngay trước khi tải |
| B05 | Tắt kênh giữa hai lần tải ảnh thì mất tin | Tin đã nhận vẫn được lưu |
| B06 | Lưu lỗi rồi đổi dự án thì tin sang kho mới | Nhớ dự án của lần nhận đầu |
| B07 | Bật kênh trong lúc chờ Telegram thì mất tin đầu | Đọc lại danh sách kênh khi có tin |
| B08 | Lượt QA cũ ghi đè ảnh đã nghiệm thu | Mỗi ảnh một tên theo mã băm |

### Kiểm tra chéo lần 3 bằng Codex (v1.7.0)

Phiên Codex thứ ba đọc bản v1.6.0. 13 trong 20 mục đã hết, 7 mục còn sót ở một nhánh. Sáu mục chặn merge:

| Mã | Lỗi ở v1.6.0 | Nay |
|---|---|---|
| R01 | GitHub đã tạo issue, kênh bị tắt trước khi ghi số thì kênh khác tạo issue trùng | Tìm lại issue đó, không chuyển nhóm tin ngay lúc tắt kênh |
| R02 | Nhóm tạo dở trên kênh đã tắt từ bản cũ chặn cả dự án | Kênh tắt cũng được xử lý cho tới khi hết nhóm tạo dở |
| R03 | Tắt kênh lúc đang tải ảnh thì mất cả lô tin | Quyết định nhận một lần khi tin tới |
| R04 | Đổi dự án lúc đang tải ảnh, hoặc tắt chương trình lúc đó, thì tin sang kho khác | Lưu dự án của từng tin trước khi tải ảnh |
| R05 | Cờ đứng trước tham số làm lộ tham số phía sau | Có dấu `=`, `&` hoặc `%` là bỏ cả phần tham số |
| R10 | Tắt, bật kênh rồi chọn lại nhóm tin lúc đang tạo issue thì gửi cả tin vừa bỏ | Nhóm đang tạo không chọn lại được cho tới khi có kết quả |

Sáu mục nên sửa cũng đã sửa: chờ PR trước khi ticket của nó được làm lại (R06), hỏi lại trước từng ảnh (R07), gắn được tin chờ từ bản cũ (R08, đã bỏ ở v1.8.0), giữ bước DEV lưu sau nâng cấp (R09), bộ đếm 422 riêng cho từng yêu cầu (R11), không nhầm commit của #71 với #7 (R12).

### Kiểm tra chéo lần 4 bằng Codex (v1.8.0)

Phiên Codex thứ tư đọc bản v1.7.0. 6 trong 12 mục đã hết, 6 mục còn sót ở một nhánh. Báo cáo có 13 mục. Năm mục chặn merge:

| Mã | Lỗi ở v1.7.0 | Nay |
|---|---|---|
| L01 | Đổi dự án kèm danh sách người gửi lúc đang tải ảnh thì mất tin | Tin chuyển cho Owner |
| L02 | Mật khẩu và OTP viết không có dấu hai chấm hiện ở issue | Ẩn |
| L03 | Hàng chờ từng chạy v1.6.0 có thể tạo issue trùng | Không sửa, xem giới hạn |
| L04 | GitHub không cho đọc danh sách ba lần thì tạo issue trùng | Hỏi lại, không tính là bị từ chối |
| L05 | Kênh đổi dự án rồi đổi về thì tin của dự án kia vào nhầm kho | Tin chuyển cho Owner |

Sáu mục đã sửa trong số còn lại: bỏ cách đoán dự án cũ từ lời ghi chú (L06), chờ PR đã đóng rồi mở lại và PR của lần làm trước (L08), trả lời muộn không hủy câu hỏi mới (L10), bộ đếm 422 chỉ tính lần liên tiếp (L11), không đưa báo cáo QA cũ cho DEV (L12), kiểm thử tệp tĩnh đọc cả `team.js` (L13). L07 và L09 nằm ở giới hạn.

### Kiểm tra chéo lần 5 bằng Codex (v1.9.0)

Phiên Codex thứ năm đọc bản v1.8.0 và tìm ra 15 mục, đều đã sửa. Năm mục chặn merge:

| Mã | Lỗi ở v1.8.0 | Nay |
|---|---|---|
| K01 | Mật khẩu nằm trong địa chỉ web còn hiện ở issue | Ẩn |
| K02 | Một lần triển khai lỗi đã rời khỏi lịch sử GitHub làm cả dự án chờ mãi | Trang thật đã đi qua commit đó thì tính là đã lên |
| K03 | OTP viết tách nhóm, đứng trước chữ "mã OTP", hoặc mật khẩu có thêm chữ ở giữa không bị ẩn | Ẩn |
| K04 | Kênh đổi dự án rồi đổi về trước khi đọc xong thì tin vào nhầm kho | Lưu mỗi lần kênh rời dự án, tin chuyển cho Owner |
| K05 | Đổi danh sách người gửi lúc đang nhận thì mất tin chữ cùng lô | Quyết định nhận một lần khi tin tới |

Mười mục còn lại: gắn được vào mọi dự án kênh đã đi qua (K06), nhận lại PR đã merge khi mất biên nhận (K07), báo Owner về triển khai lỗi của ticket đã kết thúc và chờ khi nó được chạy lại (K08), khách trả lời được khi kênh gốc tắt (K09), trả lời muộn không hủy câu đang chờ Owner chuyển hộ (K10), mỗi lượt QA một thư mục báo cáo (K11), báo cáo tái hiện không đi theo yêu cầu đã đổi (K12), tham số có dấu nháy lồng (K13), ảnh khác là yêu cầu khác khi đếm lỗi 422 (K14), không ẩn nhầm số PR và câu tả lỗi (K15).

Phiên kiểm tra khác chưa xem lại bản sửa này.

**Giới hạn đã biết:**

- GitHub từ chối đúng câu hỏi đang gửi trong lúc khách trả lời muộn cho câu cũ thì câu đang gửi bị hủy. BA nhận lại ticket cùng câu trả lời đó và hỏi lại nếu cần.

- **Hàng chờ tạo bằng bản trước v1.8.0:** tin chưa rõ của kênh đã đổi dự án không gắn được vào ticket của dự án cũ, Owner tạo mới hoặc bỏ qua (L07). Nhóm tin mà v1.6.0 đã chuyển cho Owner lúc tắt kênh có thể đã có issue, cần xem GitHub trước khi tạo mới (L03). Chưa bản nào được cài nên chưa có hàng chờ như vậy.
- Bộ lọc nhận mật khẩu không có dấu hai chấm khi nó có chữ số, ký hiệu hoặc chữ hoa ở giữa. Mật khẩu toàn chữ thường, và đường dẫn cụt như `orders?abc` hay `orders#abc`, trông giống câu chat nên không bị ẩn.

- Owner dừng đúng lúc trình duyệt đang mở trang hoặc đang tải một ảnh của DEV thì ảnh đó vẫn có thể lên GitHub. Ảnh không được đăng vào issue. Phần tải ảnh là mã của tg-triage nên không sửa ở đây.
- Admin hiện số ảnh và mã tin của tin chưa rõ, chưa hiện ảnh. Owner mở kênh để xem.
- DEV vẫn có thể viết lại suy nghĩ của mình thành từng câu ngắn trong lưu ý. Chương trình chỉ chặn được việc chép cả khối.
- Số lần GitHub từ chối được đếm trong bộ nhớ, nên đếm lại từ đầu khi bot khởi động lại.

### Chưa kiểm

- Linux, macOS, mất điện giữa lúc ghi và chuyển việc giữa các máy thật.
- Tài khoản AI, GitHub, Telegram, triển khai và website thật. Chưa nâng cấp hàng chờ đang vận hành.
- Chưa chạy trình duyệt với dịch vụ Admin đang vận hành. Kiểm giao diện ngoại tuyến và kiểm API cục bộ là hai phép thử riêng.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-26 | Bản đầu, phần 1 |
| v1.1.0 | 2026-12-26 | Phần 2 đến 4: các bot, GitHub, Listener, Điều phối, trang Năm bot; bảng dùng lại và kết quả rà mã Python |
| v1.1.1 | 2026-12-26 | Listener phân loại tin trong thư mục mà sandbox cho phép; `run.mjs` báo thư mục của hệ này cho sandbox |
| v1.2.0 | 2026-12-26 | Tách vai khỏi dự án: `roles/`, `projects/`, `bots/job.mjs`, `bots/tg-triage.mjs`; một bộ bot cho mọi dự án; Admin hiện và chọn dự án |
| v1.3.0 | 2026-12-26 | Hợp đồng bàn giao, mã tiêu chí, trả lại BA và QA, lưu ý, tài liệu trên từng ticket, quy tắc chung của nhóm và kiểm thử liên vai |
| v1.3.1 | 2026-12-26 | Sửa lỗi từ lượt rà chéo độc lập, thêm mục "DEV sẽ kiểm" trên Admin và danh sách lỗi đã biết |
| v1.4.0 | 2026-12-26 | Sửa các lỗi còn lại từ lượt rà chéo: hợp đồng đủ trường, ảnh nghiệm thu có mã băm, gom việc từ nhiều kênh, SQLite phiên bản 3, xử lý tin chưa rõ trên Admin |
| v1.5.0 | 2026-12-26 | Sửa 32 lỗi từ lượt kiểm tra chéo bằng Codex; chọn từng tin và bỏ qua tin trò chuyện trên Admin |
| v1.6.0 | 2026-12-27 | Sửa 20 mục từ lượt kiểm tra chéo thứ hai; mỗi thông báo cho Owner chỉ gửi một lần |
| v1.7.0 | 2026-12-27 | Sửa 12 mục từ lượt kiểm tra chéo thứ ba |
| v1.8.0 | 2026-12-27 | Sửa 10 trong 13 mục từ lượt kiểm tra chéo thứ tư, 3 mục còn lại ghi ở giới hạn |
| v1.9.0 | 2026-12-27 | Sửa 15 mục từ lượt kiểm tra chéo thứ năm |
| v1.10.0 | 2026-12-27 | Báo cáo ngày, báo cáo tuần và thẻ Số liệu trên Admin |
| v1.11.0 | 2026-12-27 | Cập nhật bước thêm khóa GitHub qua thẻ GitHub trong Admin (#135 phần 2) và giới hạn phiên tải ảnh `GD2_GITHUB_SESSION` |
