# AGENT.md — Quy tắc bắt buộc cho mọi AI Agent tại repo `Listener-ticket`

> **Áp dụng bắt buộc** cho mọi Agent (Claude, Codex, Gemini/Antigravity, OpenCode và các subagent) trước khi tạo file, sửa mã, mở PR hoặc triển khai trên `gw-01`.
> Quy tắc nghiệp vụ chi tiết nằm tại [`Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md`](Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md); phân quyền chi tiết nằm tại [`listener/AGENTS.md`](listener/AGENTS.md) và [`listener/rules/roles.md`](listener/rules/roles.md).

---

## 1. CẤM tạo hoặc commit thư mục `*test*` và tệp `*.test.*`

- **KHÔNG** tạo, thêm hoặc commit bất kỳ thư mục kiểm thử (`test/`, `tests/`, `*test*/`) hay tệp kiểm thử (`*.test`, `*.test.*`, `*_test.*`, `*-test.*`, `test_*.*`) vào kho mã nguồn.
- Nếu cần script kiểm chứng tạm thời trong quá trình phát triển hoặc tái hiện lỗi:
  1. Đặt hoàn toàn ở thư mục scratch **ngoài repo**.
  2. Chạy kiểm chứng, ghi lại output thật vào báo cáo.
  3. **Xóa sạch** mọi script tạm trước khi commit/bàn giao.
- Trước khi commit, bắt buộc xác nhận `git ls-files` có **0** tệp khớp mẫu test (`.gitignore` đã chặn sẵn nhưng Agent phải tự kiểm tra trước khi `git add`).

---

## 2. Ưu tiên Markdown + Agent thay vì viết script Python mới

Mọi tác vụ mang tính kiểm tra, đánh giá, tra cứu web, tái hiện lỗi, định dạng báo cáo, phân tích dữ kiện hoặc điều phối QA **PHẢI được viết bằng hướng dẫn Markdown (`.md`) để Agent thực thi** (thông qua Node.js runtime / MCP / tool sẵn có), **KHÔNG** viết script Python mới.

### Bảng phân ranh giới bắt buộc

| Loại việc | Cách làm bắt buộc | Ví dụ chuẩn trong repo |
|---|---|---|
| Tra cứu web, cập nhật giá model, kiểm tra UI/luồng nghiệp vụ, tái hiện lỗi GĐ2, đánh giá/smoke, chuẩn hóa nội dung ticket, xuất báo cáo | **Viết/cập nhật file Markdown hướng dẫn cho Agent** (`.md`) + runner Node.js mỏng (nếu cần) | [`listener/gd2-native/PRICE-CHECK.md`](listener/gd2-native/PRICE-CHECK.md), [`listener/gd2-native/AGENT.md`](listener/gd2-native/AGENT.md), [`listener/gd2-native/MICROBIG-GD2.md`](listener/gd2-native/MICROBIG-GD2.md), [`listener/gd2-native/MICROBIG-GD3.md`](listener/gd2-native/MICROBIG-GD3.md), [`scripts/AGENT-RUNBOOKS.md`](scripts/AGENT-RUNBOOKS.md) |
| Quy tắc phân loại tin nhắn, mẫu ticket/comment, prompt trích dữ kiện | **Chỉnh sửa trực tiếp file Markdown** trong `listener/rules/`, `listener/templates/`, `listener/prompts/` | [`listener/rules/README.md`](listener/rules/README.md) |
| Hạ tầng xác định (deterministic): I/O Telegram, SQLite/ledger, bảo mật (`secretd`), phân quyền RBAC, API Admin, kiểm tra policy/fingerprint, đóng gói & deploy/rollback systemd | **Giữ mã Python xác định sẵn có**, chỉ sửa khi có yêu cầu rõ; không biến logic nghiệp vụ thành script Python rải rác trong `scripts/` | `listener/src/tg_triage/`, `deploy/agentfleet_deploy.py`, `deploy/build_wheel.py`, `scripts/check-telegram-triage-policy.py`, `scripts/build-assistant-pack.py` |

### Quy tắc cụ thể khi muốn thêm script mới
- **KHÔNG** thêm file `.py` mới vào `scripts/` (thư mục `scripts/` chỉ giữ 2 công cụ xác định cốt lõi: `check-telegram-triage-policy.py` và `build-assistant-pack.py`, cùng các runbook Markdown trong `scripts/AGENT-RUNBOOKS.md`).
- **KHÔNG** dùng Python (`urllib`, `requests`, `selenium`, `playwright` Python) để cào web, gọi trang bên ngoài hoặc lặp lại tác vụ mà Agent + Markdown + MCP làm được.
- Khi tách một quy trình Python cũ sang Agent, đưa hướng dẫn quy trình vào file `.md` rõ đầu vào, đầu ra JSON/Markdown và tiêu chí dừng; chỉ giữ lớp kiểm tra schema/ghi tệp an toàn ở phía host.

---

## 3. Cổng kiểm chứng bắt buộc trước khi commit / mở PR

Mỗi lần sửa đổi repo, Agent phải chạy thật và xác nhận đạt toàn bộ các lệnh sau (không suy đoán bằng đọc mã tĩnh):

1. **Kiểm tra policy, liên kết tài liệu và `runtime_inventory`:**
   ```bash
   python scripts/check-telegram-triage-policy.py
   ```
   Phải trả về `{"status": "PASS", ...}`. Nếu sửa tệp thuộc `runtime_inventory`, phải đồng bộ `runtime_inventory`, `runtime_fingerprint` và ghi dòng Changelog mới trong [`Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md`](Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md).
2. **Kiểm tra cú pháp Python & Node.js:**
   ```bash
   python -m compileall -q listener/src deploy scripts
   node --check listener/gd2-native/*.mjs
   ```
3. **Kiểm tra đóng gói stage deploy (khi có sửa `listener/` hoặc `deploy/`):**
   Chạy `build_wheel.py` (`build_stage` + `verify_stage`) để chắc chắn bản deploy lên `gw-01` đóng gói và xác minh sạch mà không cần thư mục `tests/`.
4. **Kiểm tra không rò rỉ tệp test hoặc tệp tạm:**
   Xác nhận `git ls-files` không có tệp `*test*` / `*.test.*` và `git status --short` sạch sau khi commit.

---

## 4. Ranh giới an toàn vận hành (`gw-01`)

- Không tự commit, push, merge PR hoặc deploy lên `gw-01` khi chưa có yêu cầu rõ ràng của Owner trong phiên làm việc.
- Không đọc/ghi trực tiếp vào CSDL live bằng ghi đè thủ công; khi điều tra live luôn mở SQLite ở chế độ `mode=ro`.
- Không in hoặc ghi token, mật khẩu, session Telegram, khóa API vào log, PR, issue hay file Markdown.
- Mọi tính năng mới chạy bằng Agent trên `gw-01` (như `tg-model-prices.service`, GĐ2/GĐ3) phải giữ cô lập sandbox, không truy cập `secretd`, `gateway.session` hay nhánh ghi tự động ngoài phạm vi được duyệt.
