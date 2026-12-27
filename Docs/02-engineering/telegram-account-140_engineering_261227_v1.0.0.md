---
type: doc
title: "Engineering #140 · Kết nối Telegram bằng tài khoản thật"
version: "1.0.0"
status: draft
area: platform
created: 2026-12-27
owner: AlexChu
---

# Engineering #140 · Kết nối Telegram bằng tài khoản thật

- **Ticket:** #140 · Yêu cầu: `Docs/04-tasks/telegram-account-140_tasks_261227_v1.0.0.md` · Phần chung của trang và bộ chạy: `admin-setup-140_engineering_261227_v1.0.0.md`.
- Loại `telegram-user` đứng cạnh `telegram-bot`. Bot chạy như cũ.

## 1. Các phần

| Phần | Tệp | Việc |
|---|---|---|
| Chương trình Python | `agent-team/bots/channels/telegram_user.py` | Dùng Telethon. Một dòng JSON một lệnh qua stdin/stdout |
| Cổng Telegram | `agent-team/bots/telegram-gate.mjs` | Tiến trình `telegram` của bộ chạy. Giữ chương trình Python, mở cổng nội bộ, kiểm nơi được gửi |
| Bộ nối | `agent-team/bots/channels/telegram-user.mjs` | `receive`/`send` cho Listener và Điều phối, gọi qua cổng |
| Tệp dùng chung | `agent-team/core/telegram-user.mjs` | Đường dẫn, bước đăng nhập đang chờ, tình trạng, dọn dẹp |

Mỗi tệp phiên chỉ có một tiến trình mở. Bộ chạy chỉ bật cổng khi có tài khoản thật hoặc đang đăng nhập. Cổng là Unix socket `<home>/telegram.sock` (`0600`); trên Windows là named pipe tên ngẫu nhiên. Không mở cổng TCP. Đường dẫn socket dài hơn 100 byte bị từ chối kèm lý do.

Python dừng thì cổng dừng theo, bộ chạy bật lại. Cổng chết thì stdin của Python đóng và nó tự thoát. Khóa `<home>/telegram.khoa` ngăn hai chương trình cùng mở phiên.

## 2. Nhận tin

- Tin của kênh đã gán được ghi vào `hop-thu.sqlite` của kết nối ngay trong lúc Telethon báo tin, trước khi Telethon lưu là đã xem. Ghi hỏng thì chương trình thoát, lần sau nhận lại. `cursor` là số dòng; lần gọi sau xóa các dòng đã xong. Trùng (chat, mã tin) thì bỏ.
- Khởi động lại hoặc mất mạng thì Telethon bắt kịp tin lỡ (`catch_up`).
- Cổng đọc lại danh sách kênh mỗi giây.

| Nguồn | Ghi nội dung | Báo cho trang |
|---|---|---|
| Kênh đã gán | Có | Như bot |
| Nhóm chưa gán | Không | Mã, tên nhóm, người gửi |
| Chat riêng chưa gán | Không | Không |
| Kênh phát | Không | Không |
| Tin do chính tài khoản gửi, tin của bot | Không | Không |

Tệp phiên của Telethon vốn lưu tên, username và số điện thoại của mọi người đã gặp. Chương trình thay phần đó: chỉ giữ mã của kênh được phép, không giữ tên.

Chat riêng chỉ được so với mã nhận báo cáo khi đang có mã chờ. Không khớp thì bỏ.

## 3. Gửi tin

Cổng tự kiểm mỗi lần gửi: chỉ tới kênh đã gán mà không phải chỉ đọc, hoặc nơi nhận báo cáo. Văn bản thuần, không xem trước liên kết, tối đa 4096 ký tự. Không tìm người mới, không vào nhóm, không đánh dấu đã đọc.

Gửi xong mà mất trả lời là "chưa rõ" (không có `sent`), không gửi lại. `FloodWait`: không gửi trước giờ Telegram cho phép, trang hiện giờ đó.

## 4. Đăng nhập và gỡ

| Lệnh | Hỏi mật khẩu Admin | Việc |
|---|---|---|
| `tk-them` | Luôn hỏi | Nhận tên, `api_id`, `api_hash`, số điện thoại; Telegram gửi mã; trả `phien` ngẫu nhiên |
| `tk-ma` | Không | Nhận mã, cần đúng `phien` |
| `tk-mat-khau` | Không | Mật khẩu hai lớp, cần đúng `phien` |
| `tk-huy` | Không | Hủy lượt đăng nhập, xóa tệp dở |
| `ket-noi-go` | Luôn hỏi | Đăng xuất khỏi Telegram rồi xóa tệp |

- Ba bước không hỏi mật khẩu vẫn cần phiên Admin và mã CSRF (`NEVER_ASK` trong `agent_team_admin.py`).
- Bí mật đi qua tệp `0600` trong `yeu-cau/.bi-mat/`, rồi qua socket và stdin. Không qua đối số, biến môi trường hay log.
- Lượt đăng nhập hết hạn sau 10 phút. Tệp dở nằm ở `ket-noi/.dang-nhap-<phien>/`, bị xóa khi xong, hủy, hết hạn hoặc khi bộ chạy khởi động.
- Đăng nhập xong thì thư mục đó thành `ket-noi/<ten>/`: `phien.session`, `khoa.json`, `hop-thu.sqlite` (thư mục `0700`, tệp `0600`).
- Không có đường nào nhận tệp phiên có sẵn.
- Một tài khoản không kết nối được hai lần, một tên không đổi sang tài khoản khác (`rememberBot`). Lượt bị từ chối thì được đăng xuất ngay.
- Đăng xuất không được thì vẫn xóa tệp và trang nhắc Owner gỡ thiết bị trong ứng dụng Telegram.

## 5. Nơi nhận báo cáo

`bao-cao-chon` trả mã dùng một lần và liên kết `t.me/<username>?text=<mã>`; không có username thì chỉ có mã. Owner gửi mã từ tài khoản dùng hằng ngày. Mã hết hạn sau 15 phút, chỉ lưu băm SHA-256.

## 6. Trang

- Thẻ Telegram: nút chính **Kết nối tài khoản Telegram**, nút phụ **Dùng bot thay thế**.
- Hộp đăng nhập giữ đúng bước khi tải lại trang. Owner bấm Đóng thì hộp không tự mở lại; nút chính đổi thành **Tiếp tục đăng nhập Telegram**.
- Cạnh nhãn `api_id` và `api_hash` có nút `i` mở bảng hướng dẫn 5 bước lấy khóa từ địa chỉ máy chủ trả về (mặc định đóng, đóng bằng nút hoặc `Esc`).
- Ô `api_hash`, số điện thoại, mã và mật khẩu đều bị che và bị xóa ngay khi gửi. Trang chỉ hiện 2 số cuối của số điện thoại.

## 7. Gói cài

`install-agent-team.sh` chép `telethon`, `pyaes`, `rsa`, `pyasn1` kèm `.dist-info` từ môi trường Python của hệ cũ vào `lib/` của bản phát hành. Thiếu gói hoặc Telethon ngoài khoảng `>=1.45,<2` thì báo trước khi ghi gì. Python là `/usr/bin/python3`, `lib/` được tìm theo vị trí tệp mã.

## 8. Kiểm thử

| Bài | Kiểm gì |
|---|---|
| `agent-team/bots/test/telegram-gate.test.mjs` | Nhận, gửi, riêng tư, dùng chung một phiên, khởi động lại, Python chết |
| `agent-team/bots/test/telegram-login.test.mjs` | Đăng nhập, các lỗi, gỡ, báo cáo, quét bí mật |
| `agent-team/bots/test/test_telegram_user.py` | Telethon thật, không gọi mạng: tệp phiên không giữ tên người, tên lỗi và tùy chọn có thật |
| `listener/tests/test_agent_team_admin.py` | Luồng trọn vẹn qua Admin HTTP |
| `listener/tests/test_admin_static.py` | Hộp đăng nhập và thẻ Telegram trong trình duyệt, 360 px và 1440 px |
| `deploy/test_agent_team_install.py`, `.github/scripts/test_agent_team_linux_install.py` | Gói cài |

Các bài khác dùng Telethon giả trong `agent-team/bots/test/telethon-gia/`, đưa vào bằng `PYTHONPATH`. Hai bài của `listener` cần gói riêng `agentfleet_common` nên CI công khai không chạy được.

Chưa kiểm với Telegram thật. Owner đăng nhập lần đầu trên trang sau khi cài.
