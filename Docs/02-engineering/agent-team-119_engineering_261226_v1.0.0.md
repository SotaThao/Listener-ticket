---
type: doc
title: "Engineering #119 · Hệ thống năm bot"
status: draft
area: platform
created: 2026-12-26
owner: AlexChu
---

# Engineering #119 · Hệ thống năm bot

- **Ticket:** #119 · **Nhánh tích hợp:** `staging`
- **Executor:** Claude Code (harness AlexChu)
- **Trạng thái:** bốn phần đã viết và có test với AI, GitHub và Telegram giả. Chưa chạy với agent, GitHub hay kênh thật. Chưa cài lên máy nào.

## 1. Phạm vi

| Phần | Nội dung | Trạng thái |
|---|---|---|
| 1 | Hàng chờ ticket, quyền từng vai, tin chờ gửi | Xong |
| 2 | DEV và QA & Release, có nhật ký từng bước (#116) | Xong |
| 3 | Listener với bộ nối Telegram Bot, và BA | Xong |
| 4 | Điều phối (máy, quota) và trang **Năm bot** trong Admin | Xong |

Hệ này nằm trong `agent-team/`, có dữ liệu và tiến trình riêng. Nó gọi lại mã có sẵn của `listener/` mà không sửa. Ngoại lệ duy nhất là Admin: thêm một trang, và trang đó không hiện nếu không đặt `AGENT_TEAM_FILE`. Cần Node 22.13 trở lên, không cài thêm gói nào.

## 2. Dùng lại và viết mới

| Việc | Dùng lại từ `listener/` | Viết mới, vì chưa có |
|---|---|---|
| Chạy agent, đổi vendor, sandbox | `gd2-native/vendor-agent.mjs`, `microbig-gd3.mjs` | Không có |
| Phân tích, tái hiện | Hướng dẫn và cách đọc `PLAN.json` của GĐ2 | Hướng dẫn riêng cho vai QA và vai DEV |
| Sửa, chạy build và test | `processJob` của GĐ3 | Làm tiếp từ bước đang dở, nhật ký từng bước |
| Kiểm trang thật sau merge | Bước kiểm trang thật của GĐ3 | Không có |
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
| `core/flow.mjs`, `core/team.mjs` | Bảng trạng thái, và nơi lưu (một tệp SQLite) |
| `core/owner.mjs` | Những gì Admin được hỏi và Owner được quyết |
| `core/status.mjs` | Lệnh chỉ đọc: xem hàng chờ hoặc lịch sử một ticket |
| `bots/run.mjs` | Chạy một bot. Mỗi bot là một tiến trình riêng |
| `bots/listener.mjs`, `channels/telegram-bot.mjs`, `ba.mjs` | Nhận tin, tạo ticket, gửi tin; làm rõ yêu cầu |
| `bots/dev.mjs`, `qa.mjs`, `journaled.mjs` | Đề xuất, sửa, tái hiện, nghiệm thu; nhật ký từng bước |
| `bots/release.mjs`, `github.mjs`, `github_cli.py` | Phần chương trình của QA & Release |
| `bots/coordinator.mjs`, `quota.mjs` | Giao máy, chuyển máy, báo Owner |

## 3. Trạng thái và bot

| Trạng thái | Bot nhận việc | Sự kiện → trạng thái kế |
|---|---|---|
| `dang-lam-ro` | BA | `hoi-khach` → `cho-khach`; `ro-loi` → `dang-tai-hien`; `ro-viec` → `dang-de-xuat` |
| `cho-khach` | — | Listener: `khach-tra-loi` → `dang-lam-ro`; Owner trả lời thay: `tra-loi` |
| `dang-tai-hien` | QA | `tai-hien-duoc` → `dang-de-xuat`; `khong-tai-hien` → `dang-lam-ro` |
| `dang-de-xuat` | DEV | `de-xuat` → `cho-duyet` |
| `cho-duyet` | — | Owner: `duyet` → `san-sang`; `tra-lai` → `dang-de-xuat` |
| `san-sang` | Điều phối | `giao-may` → `dang-lam` |
| `dang-lam` | DEV trên máy được giao | `tra-ban-sua` → `dang-kiem`; Điều phối: `mat-may` → `dang-chuyen` |
| `dang-chuyen` | Điều phối | `giao-may` → `dang-lam` |
| `dang-kiem` | QA, phần AI | `nghiem-thu-dat` → `dang-giao`; `khong-dat` → `dang-lam` |
| `dang-giao` | QA & Release, phần chương trình | `da-tao-pr` → `cho-merge`; `khong-dat` → `dang-lam` |
| `cho-merge` | — | Chương trình: `bat-dau-merge` (giữ nguyên trạng thái, cần ủy quyền); `da-merge` → `da-trien-khai`; `ci-loi` → `dang-lam`; `merge-loi` → `cho-owner` |
| `da-trien-khai` | QA | `kiem-dat` → `hoan-thanh`; `kiem-khong-dat` → `cho-owner` |
| `cho-owner`, `da-dung` | — | Owner: `tra-loi`, chọn nơi ticket quay về |

`dang-giao` cũng hiện là "Đang kiểm". Nó tách riêng để AI báo đạt vẫn chưa đủ tạo PR. `da-dung` là trạng thái khi Owner dừng ticket. Mọi bot đang giữ ticket đều có `hoi-owner` → `cho-owner`, trừ lúc kiểm bản đã triển khai.

## 4. Quy tắc được chặn bằng mã

- **Một lượt duy nhất.** Nhận việc trả về một khóa. Bot chạy lại dưới cùng tên thì nhận lại ticket với khóa mới; khóa cũ bị từ chối. Không có thời hạn nào.
- **Một vòng sửa**, dùng chung cho nghiệm thu và CI. Hết vòng thì hỏi Owner. Owner cho làm tiếp thì tính lại từ đầu.
- **Chuyển máy tối đa hai lần.** Mỗi máy một ticket.
- **Trùng tệp:** ticket có tệp đang được sửa ở ticket khác thì được bỏ qua, ticket kế tiếp chạy trước.
- **Tự merge** chỉ khi Owner ủy quyền đúng ticket đó. Đề xuất mới hoặc khách bổ sung thông tin thì ủy quyền hết hiệu lực.
- **Một PR** cho mỗi ticket, kể cả khi sửa lại.
- **Cùng một tin** chỉ tạo một ticket.
- **Khách bổ sung khi chưa duyệt:** bot đang giữ phải đọc lại rồi mới chuyển tiếp được.
- **Tin cho khách:** nếu chương trình tắt lúc đang gửi thì không tự gửi lại mà hỏi Owner. Tin cho Owner thì gửi lại đến khi có biên nhận.
- **Lịch sử** chỉ ghi thêm, không sửa và không xóa.
- **AI không giữ khóa GitHub.** Chỉ phần chương trình ghi lên GitHub, sau khi tự chạy lại build và test trên bản sao sạch.
- **Ghi GitHub lặp lại được.** Mất phản hồi thì lần sau nhìn GitHub trước, nên không tạo hai PR hay hai issue. Không bao giờ ép đẩy nhánh.
- **Merge lần lượt.** PR trước lên trang thật rồi mới merge PR sau. `main` đổi thì cập nhật nhánh và chờ CI chạy lại.
- **`main` đã đổi đúng tệp đang sửa** thì hỏi Owner, không ghi đè.
- **Quota từ 95%** thì hỏi Owner trước khi giao, một lần cho mỗi lần duyệt.
- **Mất kết nối 60 giây** thì chuyển máy, trừ khi mọi máy đều mất kết nối. Máy quay lại phải ổn định 10 phút mới được nhận việc.
- **Listener:** AI chỉ phân loại tin. Phân loại sai ba lần thì Owner đọc trực tiếp.

## 5. Chạy

```
node agent-team/bots/run.mjs <cài đặt.json> listener|ba|dev|qa|giao|dieu-phoi
node agent-team/bots/run.mjs <cài đặt.json> dev <tên máy>
```

`dev` không kèm tên máy thì viết đề xuất, có tên máy thì sửa. Tắt lúc nào cũng được: chạy lại thì làm tiếp từ bước cuối.

```json
{
  "home": "<thư mục riêng>", "du_an": "microbig",
  "models": "<tệp model của Admin>", "routes": "<tệp khóa của hệ này>", "sandbox": "<đường dẫn microbig-sandbox.sh>",
  "quota": { "codex": "<tệp>", "vendors": "<tệp>" }, "nhat_ky": "<địa chỉ repo nhật ký>",
  "ket_noi": { "tg-thu": { "loai": "telegram-bot", "khoa": "<tệp chứa token>" } },
  "bao_cao": { "ket_noi": "tg-thu", "den": "<mã chat của Owner>" }
}
```

`run.mjs` tự báo cho sandbox thư mục dữ liệu và ticket của hệ này. Những thứ sau vẫn lấy theo mặc định của tg-triage, đổi bằng biến môi trường: Codex và phiên đăng nhập (`MICROBIG_CODEX`, `CODEX_LOGIN`), vendor khác (`MICROBIG_VENDORS`), phiên tải ảnh bằng chứng (`GD2_GITHUB_SESSION`), Node và trình duyệt (`GD2_NODE`, `PLAYWRIGHT_BROWSERS_PATH`), Python (`AGENT_TEAM_PYTHON`).

Admin cần `AGENT_TEAM_FILE` (tệp `team.sqlite` trong `home`), và `AGENT_TEAM_PROGRAM` nếu mã không ở `/opt/agent-team`. Dịch vụ Admin đang chạy với `ProtectSystem=strict` và `MemoryMax=256M`. Khi cài phải thêm `ReadWritePaths` cho `home` và xem lại mức bộ nhớ, vì mỗi lần hỏi khởi động một tiến trình Node.

## 6. Giới hạn

- **Quyền vào tệp dữ liệu.** Lõi chặn sai vai nhưng không xác thực người gọi. Ai ghi được tệp dữ liệu thì làm được mọi việc, nên agent không được có quyền vào đó. Admin chạy bằng tài khoản `tglistener`, vì vậy khi cài cần quyết định tài khoản và quyền của `home`.
- **Máy trạm ở xa chưa chạy được.** DEV phải chạy trên máy giữ tệp dữ liệu. Nối qua Orca hoặc SSH chưa viết.
- **Báo cáo cho Owner** gửi qua một kết nối bot, chưa qua tài khoản Telegram của trợ lý.
- **Telegram:** bot trong nhóm phải tắt chế độ riêng tư mới đọc được tin. Mỗi token chỉ một hệ thống dùng.
- **Issue GitHub** không tự đóng và không tự bình luận.
- **Chưa có:** báo cáo hằng ngày, KPI, trang thêm máy có hướng dẫn (#115), bộ nối kênh thứ hai.
- **Merge:** giữa lần xem cuối và lúc GitHub merge còn một khoảng rất ngắn. GitHub từ chối nếu nhánh của PR đã đổi, nhưng không từ chối nếu chỉ `main` đổi.

## 7. Kiểm thử

```
node --test "agent-team/core/test/*.test.mjs" "agent-team/bots/test/*.test.mjs" "agent-team/step-journal/test/*.test.mjs"
PYTHONPATH=listener/src python -B agent-team/bots/test/test_github_cli.py
cd listener && python -m unittest tests.test_agent_team_admin tests.test_admin_static
```

Dữ liệu SQLite, kho Git và tiến trình là thật; AI, GitHub và Telegram là giả. Đã cố tình làm hỏng 42 chỗ trong mã phần 2 đến 4. Lần đầu test bắt được 31 chỗ. Trong 11 chỗ còn lại, chín chỗ đã bổ sung test, một chỗ là điều kiện thừa đã bỏ, một chỗ có hai lớp kiểm khác chặn (quyền merge). Trang Admin đã bấm thử bằng Edge ở cỡ máy tính và điện thoại, nền sáng và nền tối.

**Chưa kiểm:** Linux, macOS, mất điện giữa lúc ghi, agent thật, GitHub thật, Telegram thật, nhiều máy.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-26 | Bản đầu, phần 1 |
| v1.1.0 | 2026-12-26 | Phần 2 đến 4: các bot, GitHub, Listener, Điều phối, trang Năm bot; bảng dùng lại và kết quả rà mã Python |
| v1.1.1 | 2026-12-26 | Listener phân loại tin trong thư mục mà sandbox cho phép; `run.mjs` báo thư mục của hệ này cho sandbox |
