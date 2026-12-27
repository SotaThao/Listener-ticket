---
type: doc
title: "Engineering #140 · Cài đặt và vận hành hệ năm bot trên trang Admin"
version: "1.0.0"
status: draft
area: platform
created: 2026-12-27
owner: AlexChu
---

# Engineering #140 · Cài đặt và vận hành hệ năm bot trên trang Admin

- **Ticket:** #140 · **Phạm vi tài liệu này:** Phần 1, Phần 2 (tách cài đặt, bộ chạy, Telegram, quản lý dự án, trang Agent system) và Phần 3 (gói cài Linux đứng cạnh hệ cũ).

## 1. Bối cảnh và ràng buộc máy chủ

Trên máy chủ vận hành, dịch vụ Admin chạy trong hộp cát mạng `IPAddressDeny=any` (chỉ loopback và Tailscale), `ProtectHome=yes`, `ProtectSystem=strict` và giới hạn 256 MB RAM. Vì vậy `agent-team/core/owner.mjs` do Admin gọi **không thể truy cập Internet** và không khởi động tiến trình con gọi mạng.

Quyết định kiến trúc:

- **Một đường duy nhất cho mọi thao tác cần mạng:** `owner.mjs` chỉ ghi yêu cầu vào `<home>/yeu-cau/` và chờ bộ chạy (`bots/supervisor.mjs`) thực hiện rồi đọc kết quả. Các lệnh thuần tệp/SQLite (`gh-huy`, `gh-go`, `ket-noi-go`, `bao-cao-chon`, `bao-cao-gio`, `bao-cao-tat`, `du-an-luu`, `du-an-bo`) thực hiện trực tiếp trong `owner.mjs`.
- **Tách cài đặt máy chủ và cài đặt Owner:** Admin không bao giờ được sửa các đường dẫn hệ thống hoặc nhị phân thực thi (`home`, `models`, `routes`, `sandbox`, `quota`, `cong_may`).

## 2. Cấu trúc các thành phần

### 2.1. Cài đặt (`agent-team/core/settings.mjs`)

| Tệp | Ai ghi | Các mục hợp lệ | Ghi chú |
|---|---|---|---|
| `<settings.json>` (máy chủ) | Người cài đặt | `home`, `models`, `routes`, `sandbox`, `quota`, `cong_may` (và các mục cũ nếu chưa dùng `cai-dat.json`) | Admin chỉ đọc gián tiếp qua trạng thái bộ chạy |
| `<home>/cai-dat.json` (Owner) | Admin (`owner.mjs`) và bộ chạy | Chỉ `ket_noi`, `bao_cao`, `nhat_ky`, `bot_orca` | Ghi nguyên tử, quyền `0600`. Khóa lạ bị từ chối |

- Admin, bộ chạy và Listener cùng sửa `cai-dat.json`, nên `updateOwnerSettings` cho từng bên sửa một lượt (`cai-dat.khoa`).
- `settingsOf(file)` đọc tệp máy chủ rồi gộp từng mục có trong `<home>/cai-dat.json` (mục nào có ở tệp Owner thì thay toàn bộ mục đó của tệp máy chủ; không có `cai-dat.json` thì chạy nguyên như trước).
- Tệp `cai-dat.json` hỏng: `readOwnerSettings` ném `Refused('settings', ...)`, Admin báo lỗi rõ trong `cai_dat.loi`, không ghi đè và không làm mất dữ liệu.
- Token kết nối Telegram được lưu riêng tại `<home>/ket-noi/<ten>.token` (thư mục `0700`, tệp `0600`), không nằm trong `cai-dat.json`. Tài khoản thật (`telegram-user`) có thư mục riêng, xem `telegram-account-140_engineering_261227_v1.0.0.md`.

### 2.2. Bộ chạy và hàng đợi yêu cầu (`agent-team/bots/supervisor.mjs`, `agent-team/core/requests.mjs`)

- Lệnh khởi chạy: `node agent-team/bots/run.mjs <settings.json> tat-ca`.
- Tự tạo `<home>` (`0700`) và khởi tạo `<home>/team.sqlite` khi chưa có.
- Khóa đơn bản `<home>/bo-chay.khoa` do hệ điều hành giữ (SQLite `BEGIN EXCLUSIVE`): bản thứ hai cùng `home` thoát mã 1 kèm lời báo rõ. Bộ chạy chết kiểu nào khóa cũng tự nhả. Không dùng số tiến trình trong tệp: sau khi máy khởi động lại, số đó có thể thuộc chương trình khác và bộ chạy sẽ không bao giờ lên lại.
- Lời ghi của từng bot được chuyển vào nhật ký của dịch vụ sau khi lọc bí mật.
- Chạy mỗi bot một tiến trình riêng: `listener`, `ba`, `dev`, `qa`, `giao`, `dieu-phoi`, cộng thêm `cong-may` khi có `cong_may`.
- Tự khởi động lại bot dừng bất ngờ theo mức chờ tăng dần từ 5 giây đến tối đa 5 phút; chạy ổn định 10 phút thì đặt lại về 5 giây. Một bot lỗi không ảnh hưởng bot khác.
- Dừng sạch khi nhận `SIGTERM`/`SIGINT`: gửi lệnh dừng qua kênh IPC (`{ lenh: 'dung' }`), kèm tự thoát khi `disconnect` (`AGENT_TEAM_SUPERVISED=1`) và fallback `SIGTERM`/`SIGKILL`, tránh tiến trình mồ côi trên Windows, Linux và macOS.
- Nhịp và trạng thái ghi nguyên tử tại `<home>/trang-thai.json` (gồm `phien`, `pid`, `nhip`, `bat_dau`, `cong_may`, `co_models`, `routes_du_an`, và trạng thái từng bot kèm lỗi gần nhất đã lọc bí mật bằng `scrubAllSecrets` và cắt ngắn). Nhịp cũ hơn 15 giây thì Admin coi là bộ chạy chưa chạy.
- Tự theo dõi `cai-dat.json` và mã băm nội dung tệp token:
  - Đổi `ket_noi` hoặc tệp token → chạy lại `listener`, `dieu-phoi`.
  - Đổi `bao_cao` hoặc `bot_orca` → chạy lại `dieu-phoi`.
  - Đổi `nhat_ky` → chạy lại `dev` (và `cong-may` nếu có).
- `connect(settings, team)` cô lập từng kết nối: chưa có kết nối nào thì `listener` vẫn chạy bình thường; kết nối thiếu hoặc hỏng tệp token chỉ ghi lỗi vào `ket_noi.loi` của kết nối đó, không làm chết các kết nối khác hay cả bot Listener.
- **Hàng đợi yêu cầu Admin (`<home>/yeu-cau/`):**
  - Bộ chạy tắt → `owner.mjs` từ chối ngay: `"Bộ chạy năm bot chưa chạy trên máy chủ."`
  - Bí mật (token GitHub, token Telegram) được `owner.mjs` ghi vào `<home>/yeu-cau/.bi-mat/<id>.sec` (`0600`), yêu cầu JSON chỉ chứa tên tệp tương đối; bộ chạy đọc xong xóa ngay trong `finally`.
  - Bộ chạy nhận yêu cầu trong vòng 1 giây (quét mỗi 200 ms); `owner.mjs` chờ tối đa 15 giây (Admin cắt ở 20 giây). Quá 15 giây trả `{ dang_lam: true, ma_yeu_cau, thong_bao }`, kết quả hoàn tất sau đó được ghi vào `<home>/yeu-cau/ket-qua.json` để trang Admin đọc trong `view`.
  - Yêu cầu còn sót từ phiên trước khi bộ chạy khởi động lại bị hủy (`restarted`) và xóa cùng tệp bí mật, không tự chạy muộn.
  - `gh-bat-dau`, `gh-khoa`, `gh-kiem` đều đi qua đường này; `owner.mjs` không tự gọi `fetch` hay `spawn`.

### 2.3. Telegram và nơi nhận báo cáo

Phần này nói về bot. Trang mời kết nối tài khoản Telegram thật trước, bot là lựa chọn phụ; phần tài khoản thật ở `telegram-account-140_engineering_261227_v1.0.0.md`.

- `ket-noi-them` (`ALWAYS_ASK`): bộ chạy kiểm `getMe`, `getWebhookInfo`, `can_read_all_group_messages`. Token sai hoặc đang bật webhook thì từ chối không lưu gì. Privacy còn bật vẫn lưu kèm hướng dẫn `/setprivacy`. Chặn kết nối một bot dưới hai tên. Một tên gắn với một bot mãi mãi, kể cả sau khi gỡ (bảng `ket_noi_bot`): mỗi bot tự đánh số tin, nên bot mới dưới tên cũ sẽ bị coi là đã đọc và mất tin khách. Muốn đổi bot thì thêm tên mới. Telegram bận hoặc lỗi (429, 5xx) không bị coi là token sai.
- `ket-noi-kiem`: kiểm lại token, webhook và quyền đọc nhóm; cập nhật trạng thái lỗi vào `ket_noi.loi`.
- `ket-noi-go` (`ALWAYS_ASK`): xóa tệp token, tắt mọi kênh của kết nối đó, xóa mục chưa gán liên quan và bỏ `bao_cao` nếu báo cáo đi qua nó.
- **Nhóm chưa gán (`kenh_thay` trong SQLite):** khi `listener` nhận tin từ nơi chưa gán, chỉ lưu `ma`, `ten`, `loai` (`nhom`/`rieng`), danh sách người gửi gần nhất (`nguoi_thay`) và `lan_cuoi`. Không lưu nội dung tin nhắn. Giữ tối đa 50 nơi mới nhất. Gán kênh xong thì dòng đó rời khỏi `kenh_thay`.
- **Nơi nhận báo cáo:** `bao-cao-chon` (`ALWAYS_ASK`) tạo mã ngẫu nhiên một lần hết hạn sau 15 phút, chỉ lưu băm SHA-256 vào `<home>/bao-cao-cho.json` (`0600`) và trả `https://t.me/<bot>?start=<mã>`. Listener nhận `/start <mã>` trong chat riêng, so khớp `timingSafeEqual`, đặt `bao_cao.den`, xóa mã và gửi xác nhận trên Telegram. Mã sai/cũ/dùng lại/chat nhóm bị bỏ qua im lặng; `/start` không bao giờ trở thành tin của khách.
- Hỗ trợ thêm `bao-cao-gio` (`0..23`), `bao-cao-thu` (qua bộ chạy), `bao-cao-tat`.

### 2.4. Quản lý dự án

- `du-an-doc` (qua bộ chạy): dùng token trong `routes` hoặc tài khoản GitHub đã kết nối để đọc chỉ-đọc `ma_repo`, danh sách workflow và job/bước của lần chạy gần nhất. Không ghi lên GitHub. Form chỉ lấy quy tắc chung từ dự án mẫu; mã kho, workflow và địa chỉ phiên bản luôn phải là của chính dự án đó.
- Dự án thêm sau khi đã nối GitHub: bot Điều phối kiểm lại tài khoản ở lượt kế tiếp, trong khoảng một phút (`checkGitHub`).
- `du-an-luu` (`ALWAYS_ASK`): kiểm bằng đúng luật `readProject` trước khi chạm đĩa; kiểm mã băm `da_xem` chống ghi đè bản cũ; từ chối đổi `repo` khi dự án còn ticket đang mở; ghi nguyên tử `.md` và `.json` vào `<home>/projects/` (có khôi phục `.md` nếu ghi `.json` thất bại) và cập nhật `nhat_ky` trong `cai-dat.json`.
- `du-an-bo` (`ALWAYS_ASK`): chỉ xóa tệp trong `<home>/projects/`, từ chối khi còn ticket đang mở, kênh đang bật hoặc dự án chỉ đi kèm mã nguồn.
- Lệnh nhập trên form tách bằng `parseCommandLine` (hỗ trợ dấu nháy đơn/kép, không qua shell).

### 2.5. Admin HTTP và trang Agent system

- `agent_team_admin.py`: mở rộng `ALWAYS_ASK` thêm `ket-noi-them`, `ket-noi-go`, `bao-cao-chon`, `du-an-luu`, `du-an-bo`; định nghĩa `RESULT_ACTIONS` rõ ràng để `admin.py` trả `result` cho đúng các thao tác cần thiết. Bỏ truyền biến môi trường gọi mạng/gh cho `owner.mjs`.
- `admin.py`: khi `GET /api/agent-team` gặp `code == "missing"` (`home` chưa có `team.sqlite`), trả HTTP 200 với `chua_khoi_tao: true` để trang nói rõ bộ chạy chưa chạy lần nào thay vì báo lỗi chung.
- `team.js`: thêm thẻ **Cài đặt** (8 mục phân biệt Bắt buộc/Nên có, tự thu gọn khi đủ 8/8), thẻ **Tình trạng hệ thống** (từng bot + nút Chạy lại từng bot/tất cả), thẻ **Telegram & Báo cáo**, danh sách nhóm chưa gán kèm nút **Gán cho dự án** và chọn mã người gửi không phải gõ tay, và hộp thoại **Thêm/Sửa dự án** (có nút **Đọc từ GitHub**, phần kỹ thuật mở rộng điền từ dự án mẫu). Ô token đặt `type="password"`, `autocomplete="off"` và xóa ngay khi gửi. Không chứa địa chỉ web cứng trong tài sản tĩnh; hoạt động bằng bàn phím và ở màn hình 360 px; giữ nguyên nội dung hộp thoại đang mở khi trang tự tải lại.

## 3. Kiểm thử

- Node (`agent-team/core/test/settings.test.mjs`, `project-setup.test.mjs`; `agent-team/bots/test/supervisor.test.mjs`, `telegram-setup.test.mjs`, `admin-setup-e2e.test.mjs`): kiểm cài đặt tách hai tệp, bộ chạy đa nền tảng, chứng minh `owner.mjs` không tự gọi `fetch`/`spawn`, Telegram/báo cáo, dự án, và luồng E2E trọn vẹn có quét token giả trong câu trả lời Admin, SQLite, tệp trạng thái/yêu cầu, nhật ký và danh sách tiến trình. Tự động chạy trên Windows, Linux và macOS trong `.github/workflows/kiem-thu.yml`.
- Admin HTTP (`listener/tests/test_agent_team_admin.py`): kiểm `home` trống, quyền mật khẩu, GitHub qua bộ chạy, luồng E2E trọn vẹn qua HTTP thật và chế độ `only_agent_team` (mọi đường cũ trả 404, chạy không cần `[storage]`).
- Trình duyệt (`listener/tests/test_admin_static.py`): kiểm tĩnh không chứa `http(s)://`, không dùng parser sink, và bài trình duyệt headless ở 360 px và 1440 px cho tất cả thẻ/hộp thoại và chế độ `only_agent_team`.
- Gói cài Linux (`deploy/test_agent_team_install.py` và job `agent-team-linux-install` trong `.github/workflows/kiem-thu.yml`): kiểm tĩnh unit/script (chạy được trên Windows), `shellcheck`, và bài cài thật trên `ubuntu-latest` (thiếu điều kiện, cổng bận, khóa `flock`, cài qua pty, bật, HTTP Admin, yêu cầu qua bộ chạy với Telegram giả ở `127.0.0.1`, cách ly `InaccessiblePaths`, nâng cấp, tự quay về khi bản mới hỏng, `rollback`, khởi động lại, `disable`, `remove`, và xác minh hệ cũ không đổi PID/mã băm/thời gian sửa).

## 4. Cài trên máy chủ Linux

Gói cài đặt hệ năm bot chạy song song cạnh hệ cũ (`tg-triage*`, `microbig-*`, `tg-gd2*`): không sửa, không khởi động lại và không ghi vào bất kỳ tệp nào của hệ cũ. Khi gỡ, hệ cũ không bị ảnh hưởng.

### 4.1. Cấu trúc tệp trên máy chủ

| Thành phần | Đường dẫn | Ghi chú |
|---|---|---|
| Mã nguồn từng bản | `/opt/agent-team/releases/<mã-bản>/` | Thuộc `root`, chỉ đọc; có liên kết `current` và `previous` |
| Thư viện riêng | `<bản>/lib/agentfleet_common` | Chép từ `/opt/agentfleet/listener/.venv` để Admin chạy bằng `/usr/bin/python3` (>= 3.11) với `PYTHONPATH` |
| Cấu hình | `/etc/agent-team/settings.json`, `admin.toml`, `secrets/admin-password` | `0750 root:tglistener`, tệp `0640`; không bị ghi đè khi cài lại |
| Dữ liệu | `/data/agent-team` | `0700 tglistener:tglistener`; `settings.json` không nằm trong đây |
| Dịch vụ systemd | `agent-team.service`, `agent-team-admin.service` | Tệp tmpfiles tại `/etc/tmpfiles.d/agent-team.conf` |

Trang Admin riêng chạy với `[admin] only_agent_team = true` (mặc định `false`), chỉ mở đăng nhập/đăng xuất, tệp tĩnh, `/api/me` và `/api/agent-team*`; mọi đường cũ trả `404` và không mở cơ sở dữ liệu hay kho bí mật của Listener.

### 4.2. Các lệnh quản lý

Chạy bằng `sudo` từ bản giải nén của kho mã nguồn (`deploy/agent-team/install-agent-team.sh`), có khóa `flock` chống chạy song song:

| Lệnh | Tác dụng |
|---|---|
| `sudo bash deploy/agent-team/install-agent-team.sh install [--dia-chi <IPv4>] [--cong-admin 8788] [--cong-may 8790]` | Kiểm đủ điều kiện trước khi ghi gì (báo mọi thứ còn thiếu trong một lần kèm lệnh cài), chép bản mới, tạo cấu hình nếu chưa có, hỏi mật khẩu Admin qua `admin-passwd`, thử sandbox và `systemd-analyze verify`. Chưa khởi động và chưa đổi `current`. |
| `sudo bash deploy/agent-team/install-agent-team.sh enable` | Sao lưu `team.sqlite` bằng backup của SQLite (giữ 5 bản gần nhất trong `/data/agent-team/backups/`), chuyển `current`, bật cả hai dịch vụ, chờ nhịp mới trong `trang-thai.json` và Admin trả lời. Không lên được thì tự quay về bản trước (hoặc tắt nếu là lần đầu) và in nhật ký từ `journal`. |
| `sudo bash deploy/agent-team/install-agent-team.sh rollback` | Sao lưu `team.sqlite`, chuyển `current` về `previous`, khởi động lại và chờ khỏe. |
| `sudo bash deploy/agent-team/install-agent-team.sh disable` | Tắt cả hai dịch vụ `agent-team.service` và `agent-team-admin.service`. |
| `sudo bash deploy/agent-team/install-agent-team.sh status` | In bản đang dùng/bản trước, tình trạng hai dịch vụ, địa chỉ Admin, nhịp và trạng thái từng bot (không in bí mật). |
| `sudo bash deploy/agent-team/install-agent-team.sh remove` | Tắt và gỡ unit, tmpfiles, `/opt/agent-team`. **Giữ nguyên** `/data/agent-team` và `/etc/agent-team` để Owner tự quyết. |

### 4.3. Từng bước Owner thực hiện

1. **Giải nén mã nguồn** của nhánh/bản phát hành lên máy chủ.
2. **Cài bản mới (chưa chạy):**
   ```bash
   sudo bash deploy/agent-team/install-agent-team.sh install
   ```
   - Mặc định tự lấy IPv4 Tailscale từ `tailscale ip -4` (chỉ nhận loopback `127.0.0.0/8` hoặc Tailscale `100.64.0.0/10`). Nếu máy không có Tailscale, gói tự dùng `127.0.0.1` và không bật `cong_may`.
   - Lần đầu sẽ hỏi mật khẩu Admin trực tiếp trên terminal (`admin-passwd`).
3. **Bật hệ mới:**
   ```bash
   sudo bash deploy/agent-team/install-agent-team.sh enable
   ```
   Khi xong, lệnh in địa chỉ Admin mới (ví dụ `http://<IP>:8788/`).
4. **Hoàn tất cấu hình trên trang Admin mới:** đăng nhập bằng mật khẩu vừa đặt, kết nối GitHub, thêm dự án, kết nối tài khoản Telegram (hoặc bot), gán kênh và chọn nơi nhận báo cáo.
5. **Kiểm tra tình trạng bất cứ lúc nào:**
   ```bash
   sudo bash deploy/agent-team/install-agent-team.sh status
   ```

### 4.4. Quay lại bản trước và gỡ bỏ

- **Quay lại bản trước** (sau một lần nâng cấp):
  ```bash
  sudo bash deploy/agent-team/install-agent-team.sh rollback
  ```
- **Tạm tắt cả hai dịch vụ:**
  ```bash
  sudo bash deploy/agent-team/install-agent-team.sh disable
  ```
- **Gỡ hệ mới mà giữ dữ liệu/cấu hình:**
  ```bash
  sudo bash deploy/agent-team/install-agent-team.sh remove
  ```
  Sau khi gỡ, `/data/agent-team` và `/etc/agent-team` vẫn còn để lưu trữ hoặc cài lại. Chỉ xóa thủ công hai thư mục này nếu Owner chắc chắn không cần nữa.

### 4.5. Giới hạn hiện tại

- **Chọn model AI:** hệ mới đọc chỉ-đọc `/var/lib/microbig-review/decisions/microbig-models.json`; việc đổi model và kết nối hãng AI vẫn thực hiện ở trang Admin của hệ cũ.
- **Sandbox và đăng nhập Codex:** bộ chạy vẫn mượn môi trường Playwright/Node trong `/opt/agentfleet/gd2`, công cụ Node ở `/opt/microbig-tools`, `/data/agent-vendors`, hai tệp quota (`/run/tg-codex-quota/quota.json`, `/run/tg-vendor-quota/quota.json`) và phiên đăng nhập Codex (`/run/tg-gd2-codex/auth.json`, nhóm `codexapp`) của hệ cũ.
- **Tải ảnh bằng chứng lên GitHub (`publish.mjs`):** dịch vụ `agent-team.service` chủ động ẩn `/run/tg-gd2` (không mở quyền đọc phiên trình duyệt GitHub `/run/tg-gd2/writer.json` của hệ cũ). Khi không có phiên này, ảnh `before.png`/`after.png` vẫn được chụp và lưu cục bộ trong `/data/agent-team/jobs/` và PR vẫn tạo bình thường, chỉ bỏ qua bước nhúng URL ảnh lên GitHub.
