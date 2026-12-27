---
type: doc
title: "Engineering #135 · Kiểm thử tự động trên GitHub"
version: "1.2.0"
status: draft
area: platform
created: 2026-12-27
owner: AlexChu
---

# Engineering #135 · Kiểm thử tự động trên GitHub

- **Ticket:** #135 · **Nhánh tích hợp:** `staging`
- **Phiên bản** v1.2.0 · **Tệp workflow:** `.github/workflows/kiem-thu.yml`
- **Tệp hỗ trợ CI:** `.github/scripts/run-node-tests.mjs`, `.github/scripts/run_python_tests.py`
- **Kết nối GitHub trong Admin (phần 2):** `agent-team/core/github-auth.mjs`, `agent-team/core/github-login.mjs`, `agent-team/core/owner.mjs`, `agent-team/bots/tg-triage.mjs`, `agent-team/bots/coordinator.mjs`, `listener/src/tg_triage/admin_static/team.js`

## 1. Phạm vi và cách kích hoạt

Workflow chạy trên runner chuẩn của GitHub khi:

- Mở hoặc cập nhật pull request nhắm vào `staging` (`pull_request`, nhánh `staging`).
- Có commit đẩy lên `staging` (`push`, nhánh `staging`).

Các ràng buộc an toàn giữ nguyên ở mọi job:

- Quyền tối thiểu ở mức đầu tệp: `permissions: contents: read`. Không dùng `pull_request_target`, không dùng secret, không ghi bằng `GITHUB_TOKEN`, đặt `persist-credentials: false` ở mọi bước checkout.
- `concurrency` tự hủy lần chạy cũ của cùng một pull request; lần chạy `push` lên `staging` không bị hủy giữa chừng.
- Mọi action chỉ lấy từ tổ chức `actions/` và khóa bằng commit SHA đầy đủ (lấy qua `git ls-remote`).

## 2. Phần nào chạy ở đâu

Mỗi pull request hiện từng kết quả riêng cho từng phần:

| Job | Chạy trên | Nội dung | Giới hạn |
|---|---|---|---|
| `agent-team · Lõi và nhật ký` | `windows-latest`, `ubuntu-latest`, `macos-latest` | Toàn bộ `*.test.mjs` trong `agent-team/core/test` và `agent-team/step-journal/test` | 30 phút |
| `agent-team · Các bot (1/2)` và `(2/2)` | `windows-latest`, `ubuntu-latest`, `macos-latest` | Toàn bộ `*.test.mjs` trong `agent-team/bots/test`, chia đôi song song theo chỉ số tệp; cài thêm Python 3.12 vì `release.test.mjs` gọi `github_cli.py` | 30 phút |
| `agent-team · Máy trạm (1/2)` và `(2/2)` | `windows-latest`, `ubuntu-latest`, `macos-latest` | Toàn bộ `*.test.mjs` trong `agent-team/machines/test`, chia đôi song song theo chỉ số tệp | 30 phút |
| `agent-team · Python (GitHub CLI)` | `ubuntu-latest` | `agent-team/bots/test/test_github_cli.py` (chỉ cần thư viện chuẩn Python) | 15 phút |
| `listener · Python (phần chạy độc lập)` | `ubuntu-latest` | Các tệp `listener/tests/test_*.py` tự nạp được không cần gói riêng `agentfleet_common`; cài `telethon>=1.45,<2` và `Pillow==13.0.0` theo `listener/pyproject.toml` | 25 phút |
| `Kiểm tra chính sách` | `ubuntu-latest` | `scripts/check-telegram-triage-policy.py` và `scripts/test_telegram_triage_policy.py` | 15 phút |

### Lý do chọn phiên bản và cách chia

- **Node 24:** mã `agent-team` dùng `node:sqlite`, `Promise.withResolvers` và `node:zlib` (`crc32`). `agent-team/machines/install.mjs` kiểm tra tối thiểu Node 22.13, còn `agent-team/machines/guide.mjs` cài Node 24.x LTS. Dùng Node 24 vừa khớp tài liệu cài đặt, vừa đủ toàn bộ tính năng cần thiết.
- **Python 3.12:** `listener/pyproject.toml` yêu cầu `>=3.11`; bản 3.12 có sẵn gói dựng sẵn cho `Pillow==13.0.0` và `telethon>=1.45,<2`.
- **Không bỏ sót tệp test mới:** `.github/scripts/run-node-tests.mjs` tự quét mọi `*.test.mjs` trong thư mục, sắp xếp theo tên rồi chia phần theo công thức `(chỉ_số % tổng_phần) + 1`. Khi nhánh khác thêm `core/test/authority.test.mjs` hay `machines/test/limits.test.mjs`, workflow tự nhận mà không cần sửa YAML.
- **Mọi bài bỏ qua đều hiện rõ:** cả hai script hỗ trợ đều ghi bảng tóm tắt vào mục **Summary** của job, tách riêng cột **Bỏ qua** (không cộng vào **Đạt**) và liệt kê tên cùng lý do từng bài bị bỏ qua.
- **Tìm Git động trên Windows:** `listener/gd2-native/microbig-workspace.mjs` mặc định gọi `/usr/bin/git` nếu thiếu `MICROBIG_GIT`. Workflow tìm đường dẫn `git` sẵn có trên runner Windows ở lúc chạy (`Get-Command git`) và đặt `MICROBIG_GIT` qua `GITHUB_ENV`.
- **Tách lỗi lazy-import gói riêng trong `listener`:** một số bài đơn lẻ trong tệp nạp được (như `test_autonomous_budget.py`, `test_qa_draft.py`) chỉ đụng `ModuleNotFoundError` cho `agentfleet_common` lúc chạy thân hàm kiểm thử. `run_python_tests.py` tách đúng các bài có ngoại lệ cuối cùng là `ModuleNotFoundError` của `agentfleet_common` sang mục riêng **Chưa chạy được vì thiếu gói riêng** (không tính vào **Đạt** và không dừng các bài khác cùng tệp); mọi lỗi khác (kể cả khi bài test tự bắt ngoại lệ rồi trượt assertion) vẫn làm trượt job. Đầu mỗi lần chạy có bước tự kiểm tra quy tắc này.
- **GitHub thiếu máy macOS:** job macOS có thể bị hủy sau 15 phút mà chưa chạy bước nào, kèm lời báo "The job was not acquired by Runner". Đó không phải lỗi mã; bấm **Re-run failed jobs**.
- **Chạy song song không dừng sớm:** ma trận Node đặt `fail-fast: false` để luôn thấy đủ kết quả của cả ba hệ điều hành. Tổng cộng có 5 phần macOS (vừa đúng hạn mức song song của runner macOS công khai) và 18 job.

### Các action đã khóa SHA

| Action | Phiên bản | Commit SHA |
|---|---|---|
| `actions/checkout` | v6.1.0 | `d23441a48e516b6c34aea4fa41551a30e30af803` |
| `actions/setup-node` | v6.5.0 | `249970729cb0ef3589644e2896645e5dc5ba9c38` |
| `actions/setup-python` | v6.3.0 | `ece7cb06caefa5fff74198d8649806c4678c61a1` |

## 3. Phần nào không chạy trên GitHub và vì sao

Kho mã này công khai nên không chứa, không chép, không dựng giả và không tải gói riêng `agentfleet_common`.

### 3.1. Các tệp kiểm thử `listener/tests` cần `agentfleet_common`

Tại thời điểm viết tài liệu, `listener/tests` có 205 tệp `test_*.py`. Script `.github/scripts/run_python_tests.py --mode listener` tự thử import thật từng tệp lúc chạy (không liệt kê tay) để quyết định tệp nào chạy được:

- **32 tệp chạy được trên GitHub:** nạp độc lập bằng đường dẫn tệp (không đi qua `listener/tests/__init__.py`) và không gọi tới `agentfleet_common`.
- **173 tệp bị bỏ lại trên GitHub vì thiếu `agentfleet_common`:**
  - **101 tệp** kéo `agentfleet_common` ở đầu mô-đun qua mã nguồn trong `listener/src/tg_triage/` (`classifier.py:19`, `classification_log.py:17`, `assistant_extractor.py:37`, `code_repro_worker_context.py:13`).
  - **61 tệp** nhập `from tests...` ở đầu tệp, đi qua `listener/tests/__init__.py:5` (`from agentfleet_common.model_lock import LOCK_DIR_ENV`).
  - **3 tệp** nhập trực tiếp `agentfleet_common` ở đầu tệp.
  - **3 tệp** (`test_code_sync_linux.py`, `test_code_tools_git.py`, `test_scenario_plans.py`) dùng import tương đối (`from .xxx`), bắt buộc nạp qua gói `tests` nên bị chặn ở `listener/tests/__init__.py:5`.
  - **5 tệp** (`test_analysis_task_safety.py`, `test_codex_session_gate_linux.py`, `test_editor_receipts.py`, `test_rules_extensions.py`, `test_runtime_scope.py`) nhập `tests.*` bên trong thân hàm kiểm thử, nên cũng cần `listener/tests/__init__.py:5`.

Mọi lỗi import **khác** (thiếu gói công khai, sai cú pháp, sai đường dẫn mô-đun) đều làm trượt job ngay.

### 3.2. Hai bộ kiểm thử trang Admin trên trình duyệt

Hai tệp sau **không chạy được trên GitHub** vì đều phụ thuộc gói riêng `agentfleet_common` ngay lúc import, nên workflow không dựng job giả cho chúng (cả hai tự động hiện trong danh sách bỏ lại của job `listener · Python`):

- `listener/tests/test_admin_static.py`: dòng 9 nhập `from tg_triage import admin`, kéo theo `listener/src/tg_triage/admin.py:33` → `classification_log.py:17` (`from agentfleet_common.ai_transport import redact`).
- `listener/tests/test_agent_team_admin.py`: dòng 12 nhập `from tests.test_admin_service import PASSWORD, _hash_file` (chặn ở `listener/tests/__init__.py:5`) và dòng 13 nhập `from tg_triage import admin, agent_team_admin` (chặn ở `classification_log.py:17`).

### 3.3. Các bài bị bỏ qua trong nhóm có chạy

Một số bài đơn lẻ trong các bộ có chạy sẽ tự bỏ qua tùy môi trường, ví dụ:

- Trên Windows: 1 bài trong `agent-team/step-journal/test/journal.test.mjs` kiểm tra quyền tệp POSIX (`skip: process.platform === 'win32'`).
- Trên Ubuntu: 1 bài trong `listener/tests/test_codegraph_indexer.py` cần biến môi trường `CODEGRAPH_FIXTURE_COMMAND`.

Tất cả các bài này đều được in rõ tên và lý do trong mục **Summary** của job.

## 4. Cách đọc một lần chạy bị lỗi

1. Mở tab **Checks** của pull request (hoặc tab **Actions** → workflow **Kiểm thử**) để xem đúng job nào đỏ.
2. Mở mục **Summary** của job đó trước:
   - Xem bảng đếm **Tổng / Đạt / Trượt / Lỗi / Bỏ qua**.
   - Kiểm tra mục **Các bài kiểm thử bị bỏ qua** để biết có bài nào bị bỏ qua ngoài dự kiến không.
   - Với job `listener · Python`, kiểm tra xem lỗi là **lỗi import không hợp lệ** (có tệp nào hỏng import ngoài `agentfleet_common`) hay **lỗi trong bài test**.
3. Bấm vào bước màu đỏ trong log job để xem đúng tên bài test, dòng `AssertionError` hoặc traceback chi tiết.
4. Nếu lỗi chỉ xảy ra ở một hệ điều hành trong ma trận `agent-team` (ví dụ chỉ đỏ trên `windows-latest` hoặc chỉ đỏ trên `ubuntu-latest` / `macos-latest`), đối chiếu ngay với hai hệ điều hành còn lại (nhờ `fail-fast: false`) để khoanh vùng lỗi đặc thù hệ điều hành (đường dẫn, quyền tệp, xuống dòng CRLF/LF, tiến trình con).

## 5. Cách chạy tay từng phần

Mọi lệnh dưới đây chạy từ thư mục gốc kho mã.

### 5.1. Kiểm thử Node của `agent-team`

Chạy một tệp nhỏ:

```bash
node --test agent-team/core/test/contracts.test.mjs
```

Chạy đúng từng phần như trên CI (hoạt động giống nhau trên bash và PowerShell):

```bash
# Lõi và nhật ký
node .github/scripts/run-node-tests.mjs --dirs agent-team/core/test,agent-team/step-journal/test

# Các bot (phần 1/2 hoặc 2/2; bỏ --shard để chạy cả nhóm)
node .github/scripts/run-node-tests.mjs --dirs agent-team/bots/test --shard 1/2
node .github/scripts/run-node-tests.mjs --dirs agent-team/bots/test --shard 2/2

# Máy trạm (phần 1/2 hoặc 2/2; bỏ --shard để chạy cả nhóm)
node .github/scripts/run-node-tests.mjs --dirs agent-team/machines/test --shard 1/2
node .github/scripts/run-node-tests.mjs --dirs agent-team/machines/test --shard 2/2
```

### 5.2. Kiểm thử Python của `agent-team`

```bash
python -B -m unittest discover -s agent-team/bots/test -p test_github_cli.py -v
```

### 5.3. Kiểm thử Python của `listener` (phần độc lập không cần `agentfleet_common`)

Linux / macOS:

```bash
PYTHONPATH=".:listener:listener/src" python -B .github/scripts/run_python_tests.py --mode listener
```

Windows PowerShell:

```powershell
$env:PYTHONPATH = ".;listener;listener/src"
python -B .github/scripts/run_python_tests.py --mode listener
```

### 5.4. Kiểm tra chính sách

```bash
python -B scripts/check-telegram-triage-policy.py
python -B scripts/test_telegram_triage_policy.py -v
```

### 5.5. Chạy kiểm thử trang Admin cục bộ (khi máy đã cài `agentfleet_common`)

Chỉ chạy được trên máy có cài sẵn gói riêng `agentfleet_common`, Chromium không giao diện và Node 22.13 trở lên:

```bash
# Trang tĩnh trên trình duyệt
PYTHONPATH=".:listener:listener/src" TG_TRIAGE_TEST_HEADLESS="/duong-dan/toi/chromium" \
  python -B -m unittest tests.test_admin_static -v

# API trang Agent system qua HTTP + Node
PYTHONPATH=".:listener:listener/src" \
  python -B -m unittest tests.test_agent_team_admin -v
```

## 6. Phần 2 · Kết nối GitHub trong Admin

Owner kết nối tài khoản GitHub ngay trên trang **Agent system** (thẻ **GitHub**), không cần sửa tệp hay chạy lệnh tay trên máy chủ:

- **Hai cách thêm tài khoản (cùng hộp thoại, đều bắt buộc nhập mật khẩu Admin):**
  1. **Đăng nhập trình duyệt (mặc định):** chạy `gh auth login --hostname github.com --web --git-protocol https --skip-ssh-key --insecure-storage` trong một tiến trình phụ tách rời (`agent-team/core/github-login.mjs`) với thư mục `GH_CONFIG_DIR` riêng dưới `<home>/github/` (thư mục quyền `700`, tệp quyền `600`), đã bỏ `GH_TOKEN`/`GITHUB_TOKEN` khỏi môi trường. Trang Admin hiện mã dùng một lần (có nút sao chép) cùng liên kết cố định `https://github.com/login/device`, tự chờ và thông báo dự án nào tài khoản ghi được. Thêm tài khoản mới không thay thế tài khoản cũ.
  2. **Dán khóa giới hạn quyền (fine-grained token):** lựa chọn gọn trong cùng hộp thoại cho Owner muốn cấp quyền hẹp cho vài kho mã. Khóa đi qua `stdin` tới `owner.mjs`, không đi qua tham số lệnh. Vì GitHub không trả phạm vi ghi của fine-grained token qua API chỉ đọc, giao diện ghi rõ phần chưa thể xác nhận nếu không thử ghi.
- **Thứ tự lấy khóa (`tokenOf` trong `agent-team/bots/tg-triage.mjs`):** mục trong tệp `routes` (nếu có) vẫn ưu tiên trước; tệp `routes` nay có thể không tồn tại. Nếu không có trong `routes`, `tokenOf` đọc mới mỗi lần dùng từ `<home>/github/tk/`, chọn tài khoản đầu tiên (ổn định theo thời điểm thêm rồi theo mã tài khoản) ghi được đúng cặp `ma_repo` + `repo`. Gỡ tài khoản là dừng ngay và hiện đường dẫn thu hồi hẳn trên GitHub (`settings/applications` hoặc `settings/tokens`).
- **Kiểm tra chỉ đọc và cảnh báo:** dùng `GET /user` và `GET /repos/{repo}` (khớp `id === ma_repo`, `full_name === repo`, `permissions.push === true`, không bị `archived`/`disabled`, không theo chuyển hướng đổi tên kho). Bot Điều phối kiểm tra mỗi ngày một lần, và 10 phút một lần khi có kết nối hỏng hoặc GitHub vừa từ chối lúc làm việc (`401`, `403`, `404`). Nếu kiểm không thấy gì sai, lỗi lúc làm việc vẫn được giữ đến khi việc đó chạy được hoặc Owner thao tác trên thẻ GitHub, nên không báo lặp. Tài khoản từng ghi được một dự án mà nay mất quyền thì dự án đó là **Hỏng**, không phải "Chưa kết nối". Ticket của dự án hỏng khóa nằm lại hàng chờ, ticket của dự án khác vẫn được giao; bot Orca không được mời và không giao được các ticket đó. Owner nhận một tin mỗi đợt hỏng, dù bot nào phát hiện trước. Lỗi mạng và việc GitHub giới hạn số lần gọi không bị coi là khóa hỏng.
- **Giới hạn thời gian:** một lần kiểm hỏi tối đa 4 kho cùng lúc và dừng sau 12 giây, để Admin (chờ 20 giây) luôn nhận được câu trả lời. Quá giờ tính là lỗi mạng.
- **Gỡ hoặc kết nối lại lúc đang kiểm:** kết quả cũ bị bỏ, không ghi đè lên tài khoản mới hay lần kiểm mới hơn.
- **Hủy đăng nhập:** tiến trình phụ thấy yêu cầu hủy thì dừng `gh` và xóa thứ đã lưu. Tài khoản đang dùng chỉ được thay khi tài khoản mới đã kiểm xong. Đã thử với `gh` 2.106 thật trên Windows: lấy mã, hủy, không còn tiến trình hay khóa nào. Chưa ai xác nhận mã thật đến cuối.
- **`gh` không nằm trong `PATH` của Admin** (thường gặp trên macOS khi chạy bằng launchd): đặt `AGENT_TEAM_GH` thành đường dẫn đầy đủ của `gh`.
- **Dự án có khóa trong `routes`** vẫn chạy bằng khóa đó, dù thẻ GitHub ghi chưa kết nối.
- **An toàn:** khóa không xuất hiện trong câu trả lời Admin, `team.sqlite`, `machines.sqlite`, log, `stderr`, tham số tiến trình, lỗi, tài liệu bàn giao, thư mục việc hay gói gửi sang máy trạm; chặn symlink, đường dẫn thoát `<home>/github/`, tên tài khoản hoặc mã một lần không đúng định dạng.
- **Giới hạn:** phiên trình duyệt dùng để tải ảnh bằng chứng lên GitHub (`GD2_GITHUB_SESSION`) hiện vẫn dùng chung một phiên cho mọi dự án, chưa tách theo từng tài khoản kết nối ở đây.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-27 | Bản đầu: workflow `.github/workflows/kiem-thu.yml`, hai script hỗ trợ và tài liệu hướng dẫn |
| v1.1.0 | 2026-12-27 | Sửa `MICROBIG_GIT` trên Windows và tách lỗi lazy-import gói riêng ở `listener`; thêm phần 2 kết nối GitHub trong Admin |
| v1.2.0 | 2026-12-27 | Sửa 5 mục từ lượt kiểm tra chéo phần 2: mất quyền ở một dự án, gỡ hoặc kết nối lại lúc đang kiểm, bot Orca, tin báo trùng, thời gian chờ của Admin. Sửa tiếp 4 mục từ lượt đọc lại |
