---
type: doc
title: "Tasks #140 · Bàn giao và yêu cầu: kết nối Telegram bằng tài khoản thật"
version: "1.0.0"
status: draft
area: platform
created: 2026-12-27
owner: AlexChu
---

# Tasks #140 · Bàn giao và yêu cầu: kết nối Telegram bằng tài khoản thật

Đọc tệp này trước khi làm tiếp ticket #140. Người nhận việc làm trên GitHub, không cần vào máy chủ.

## Trạng thái ngày 2026-12-27

| Việc | Tình trạng |
|---|---|
| PR #141, #142: Admin, bộ chạy, gói cài Linux, tên "Agent system" | Đã merge vào `staging`, đã cài trên máy chủ |
| PR #143, nhánh `bugfix/140_github-code`: hộp hiện mã đăng nhập GitHub | Đã mở. Chờ CI và Owner cho phép merge |
| Kết nối Telegram bằng tài khoản thật, nhánh `feature/140_telegram-account` | Mới có tệp này, **chưa có mã**. Nhánh tách từ `bugfix/140_github-code` |
| Một ticket thật chạy từ đầu đến cuối | Chưa. Cần GitHub, Telegram, kênh và nơi nhận báo cáo xong trước |

Chưa kiểm với dịch vụ thật: đăng nhập GitHub trọn vẹn từ trang, Telegram, AI, máy trạm ở xa.

## Luật làm việc

- Mỗi việc một nhánh, PR vào `staging`. Không push thẳng `main` hay `staging`.
- Merge, phát hành và cài lên máy chủ chỉ khi Owner nói rõ. Người làm trên GitHub không cài được: cần mạng riêng và mật khẩu của Owner.
- Repo công khai: không ghi tên máy, tài khoản, địa chỉ, số điện thoại, khóa hay token.
- Commit: dòng đầu là tên nhánh, một dòng trống, tên ticket, tóm tắt, rồi `Refs #140`. PR có ba mục Summary, Evidence, Testing.
- Không sửa `prompts/`, `templates/`, `rules/`, `listener/gd2-native/`, `listener/src/tg_triage/telegram_io.py` và dịch vụ cũ trong `systemd/`.
- Không đăng nhập Telegram thật, không dùng phiên Telegram nào có sẵn. Owner tự đăng nhập trên trang sau khi cài.
- Dùng lại hàm sẵn có, mã gọn theo kiểu đang có. Yêu cầu mâu thuẫn với mã thì hỏi Owner.

## Vì sao
Owner dùng một tài khoản Telegram thật để nhận tin khách và gửi báo cáo. Hiện trang chỉ nhận token bot. Giữ loại `telegram-bot` chạy như cũ, thêm loại `telegram-user`, và cho trang mời dùng tài khoản thật trước, bot là lựa chọn phụ.

## Đọc trước
- `agent-team/bots/channels/telegram-bot.mjs` (hợp đồng `receive`/`send`), `bots/run.mjs` (`KINDS`, `connect`), `bots/listener.mjs`, `bots/supervisor.mjs`, `bots/coordinator.mjs`, `bots/summary.mjs`
- `agent-team/core/settings.mjs`, `core/owner.mjs`, `core/requests.mjs`, `core/team.mjs` (`rememberBot`, `connectionFailed`, `unassignedChannels`)
- `listener/src/tg_triage/telegram_io.py`: chỉ để tham khảo cách dùng Telethon (chặn log của thư viện, `_reply_target`, `_image_info`, FloodWait). KHÔNG sửa, không import.
- `listener/src/tg_triage/agent_team_admin.py`, `admin_static/team.js`, `deploy/agent-team/install-agent-team.sh`
- `Docs/02-engineering/admin-setup-140_engineering_261227_v1.0.0.md` và các bài kiểm thử `telegram-setup.test.mjs`, `admin-setup-e2e.test.mjs`, `supervisor.test.mjs`

## Thiết kế đã chốt
1. **Chương trình Python** `agent-team/bots/channels/telegram_user.py`, dùng Telethon 1.x (>=1.45,<2), nói chuyện bằng JSON từng dòng qua stdin/stdout. Không in gì khác ra stdout. Bí mật chỉ đi qua stdin, không qua đối số, biến môi trường hay log.
2. **Một chủ duy nhất cho mỗi phiên.** Listener và Điều phối đều cần kết nối, nhưng một tệp phiên chỉ được một tiến trình mở. Bộ chạy có thêm một tiến trình con `telegram` (tên hiện: "Cổng Telegram"), chỉ chạy khi có kết nối `telegram-user`. Nó giữ chương trình Python và mở một cổng nội bộ: Unix socket 0600 trong `home` (Windows: named pipe có tên ngẫu nhiên), không mở cổng TCP. Đường dẫn Unix socket dài hơn 100 byte phải báo lỗi rõ. Bộ nối `telegram-user` ở Listener và Điều phối gọi qua cổng này. Đăng nhập, kiểm tra và gỡ cũng đi qua tiến trình này. Python chết thì tiến trình này dừng theo và bộ chạy bật lại như bot khác; không để sót tiến trình mồ côi.
3. **Hộp thư bền.** Tin mới được ghi vào SQLite 0600 riêng của kết nối trước khi báo đã nhận; `cursor` là số dòng; `receive(cursor)` xóa các dòng đã xong. Khởi động lại hoặc mất mạng thì bắt kịp tin lỡ (`catch_up`), trùng tin thì bỏ theo (chat, mã tin). Chờ tin kiểu long-poll, không quay vòng tốn CPU.
4. **Riêng tư (bắt buộc).** Tài khoản thật thấy mọi cuộc trò chuyện. Chỉ được ghi nội dung và tải ảnh của các kênh Owner đã gán. Với nhóm chưa gán: chỉ báo mã nhóm, tên nhóm và người gửi như `onUnassigned` hiện nay, không nội dung. Với chat riêng chưa gán và kênh phát (broadcast): không ghi, không báo, không log gì, kể cả tên. Tin do chính tài khoản gửi và tin của bot không thành ticket. Danh sách kênh được gán đổi thì cổng cập nhật trong vài giây.
5. **Chỉ gửi tới nơi được phép:** kênh đã gán hoặc nơi nhận báo cáo. Cổng tự kiểm, không tin bên gọi. Không tự mở cuộc trò chuyện mới, không thêm danh bạ, không vào nhóm, không đánh dấu đã đọc. Gửi văn bản thuần (`parse_mode=None`), không xem trước liên kết, cắt ở 4096 ký tự. Gửi xong mà mất trả lời thì là "chưa rõ" theo đúng hợp đồng `sent`/`never` hiện có, không tự gửi lại. `FloodWait`: chờ đúng thời gian Telegram yêu cầu, báo trên trang, không thử lại sớm.
6. **Đăng nhập trên trang**, từng bước trong một hộp thoại: (a) tên kết nối, `api_id`, `api_hash`, số điện thoại; (b) mã Telegram gửi về; (c) mật khẩu hai lớp nếu có. Hộp giải thích lấy `api_id`/`api_hash` ở trang my.telegram.org (địa chỉ do máy chủ trả về). Phiên dở hết hạn sau 10 phút hoặc khi hủy, và tệp dở bị xóa. Lỗi nói rõ: sai số, sai mã, mã hết hạn, sai mật khẩu, chờ bao lâu. Mọi ô bí mật là `type=password`, `autocomplete=off`, xóa ngay sau khi gửi; mã và mật khẩu đi theo đường tệp bí mật 0600 đang dùng cho token. Bước (a) luôn hỏi mật khẩu Admin; bước (b), (c) gắn với mã phiên ngẫu nhiên của bước (a). Tải lại trang giữa chừng thì mở lại đúng bước đang chờ. Theo mẫu `openStep`/`paintStep` của GitHub trong `team.js`.
7. **Tệp phiên** ở `home/ket-noi/<tên>/`, thư mục 0700, tệp 0600, cả tệp phụ của SQLite. Luôn tạo đăng nhập MỚI; không có đường nào nhận tệp phiên có sẵn hay đọc phiên của chương trình khác. **Gỡ** thì đăng xuất phiên đó khỏi Telegram rồi mới xóa tệp; đăng xuất không được thì vẫn xóa tệp và nói Owner tự gỡ thiết bị trong ứng dụng Telegram.
8. Cùng một tài khoản không được kết nối hai lần; cùng tên không được đổi sang tài khoản khác (như luật của bot hiện nay, dùng `rememberBot`).
9. **Nơi nhận báo cáo** với tài khoản thật: trang đưa một mã dùng một lần và liên kết `t.me/<username>?text=<mã>`; Owner gửi mã đó từ tài khoản dùng hằng ngày cho tài khoản này. Tài khoản không có username thì chỉ hiện mã và tên tài khoản. Chat riêng chỉ được đọc để so mã khi đang có mã chờ; không khớp thì bỏ, không lưu. Dùng lại `createReportChallenge`/`verifyAndConsumeReportChallenge`.
10. **Gói cài:** `install-agent-team.sh` chép `telethon`, `pyaes`, `rsa`, `pyasn1` (kèm thư mục `.dist-info`) từ `$VENV_DIR` vào `lib/` của bản phát hành như đang làm với `agentfleet_common`; thiếu gói nào thì báo thiếu trước khi cài. Python là `/usr/bin/python3` với `PYTHONPATH` trỏ `lib`, tìm theo vị trí tệp mã, không thêm mục vào settings.json. Cập nhật bài tĩnh của gói và bài cài thử Linux (chỉ kiểm import được và tiến trình không chạy khi chưa có kết nối).

## Trang
- Thẻ Telegram: nút chính **Kết nối tài khoản Telegram**, nút phụ **Dùng bot thay thế**. Mục Cài đặt nói "Chưa kết nối tài khoản Telegram." và mở hộp tài khoản thật.
- Trước khi đăng nhập, hộp nói rõ ba điều: Telegram coi đây là một thiết bị đăng nhập mới; hệ chỉ lưu tin của nhóm đã gán; Telegram có thể hạn chế tài khoản gửi tự động quá nhiều.
- Hiện: tên, username, "Tài khoản thật" hay "Bot", tình trạng, lỗi gần nhất. Số điện thoại chỉ hiện 2 số cuối. Không nói chế độ Privacy cho tài khoản thật.
- Tài sản trang không chứa chữ `https://`. Vừa màn hình 360 px, dùng được bằng bàn phím.

## Kiểm thử phải có
- Telethon giả, đưa vào bằng `PYTHONPATH` của bài thử; không cài Telethon trên CI để chạy bài chính. Không gọi mạng.
- Đường đúng và đường hỏng cho từng điểm 2 đến 9. Đặc biệt: chat riêng chưa gán không để lại dấu vết nào ở bất kỳ tệp hay log nào (quét chuỗi mẫu); gửi tới chat không được phép bị từ chối; hai bot dùng chung một phiên; khởi động lại giữa lúc có tin không mất và không trùng; Python chết giữa chừng; `FloodWait`.
- Quét api_hash, số điện thoại, mã, mật khẩu giả trong: câu trả lời Admin, mọi tệp trong `home` (trừ tệp phiên và tệp khóa), log, danh sách tiến trình.
- Luồng trọn vẹn qua Admin HTTP: đăng nhập, gán nhóm, một tin khách vào hàng chờ, chọn nơi nhận, một báo cáo thử.
- Bài trình duyệt cho hộp đăng nhập và thẻ Telegram.
- Chạy được trên Windows, Linux, macOS; thêm vào CI `.github/workflows/kiem-thu.yml`.

## Lệnh kiểm tra

- Node 24: `node --test agent-team/core/test/<tệp>` hoặc `agent-team/bots/test/<tệp>`. `bots.test.mjs` và `release.test.mjs` rất lâu, để CI chạy.
- Các bài Python cần gói riêng `agentfleet_common` không chạy được ở ngoài. Cách CI lọc các bài này: `python -B .github/scripts/run_python_tests.py --mode listener`.
- Bài trình duyệt của trang (`listener/tests/test_admin_static.py`) cần `TG_TRIAGE_TEST_HEADLESS` trỏ tới Chromium headless. Không chạy được thì ghi rõ trong PR; Owner cho người khác chạy trước khi merge.
- `python -B scripts/check-telegram-triage-policy.py` phải đạt. Sửa tệp Admin hoặc bài kiểm thử trong danh sách mã băm thì chạy đoạn sau ở gốc repo để cập nhật mã băm, rồi xem lại diff:

```python
import importlib.util, re, sys
from pathlib import Path
sys.dont_write_bytecode = True
root = Path.cwd()
s = importlib.util.spec_from_file_location('p', root/'scripts/check-telegram-triage-policy.py'); p = importlib.util.module_from_spec(s); s.loader.exec_module(p)
doc = root/p.POLICY; raw = doc.read_bytes()
inv = {n: p.normalized_hash(root/n) for n in p.inventory_paths(root)}
seen = 0
for n, h in inv.items():
    pat = re.compile(rb'("%s": ")[0-9a-f]{64}"' % re.escape(n.encode()))
    m = pat.findall(raw); assert len(m) == 1, (n, len(m))
    new = pat.sub(lambda m: m.group(1)+h.encode()+b'"', raw)
    if new != raw: print('doi', n); raw = new
raw, k = re.subn(rb'("runtime_fingerprint": ")[0-9a-f]{64}"', lambda m: m.group(1)+p.runtime_fingerprint(inv).encode()+b'"', raw); assert k == 1
doc.write_bytes(raw)
```

## Thứ tự làm

1. Chương trình Python và cổng (điểm 1 đến 5), rồi đăng nhập và gỡ (6 đến 8), báo cáo (9), trang, gói cài (10).
2. Tài liệu `Docs/02-engineering/telegram-account-140_engineering_261227_v1.0.0.md`, và sửa tài liệu #140 cho khớp.
3. Mở PR vào `staging`, ghi việc đã làm theo từng điểm 1 đến 10, số bài đạt/trượt thật và chỗ chưa kiểm được. Dừng ở đó, chờ Owner.
