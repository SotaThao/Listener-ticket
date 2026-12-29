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

## 2. Nguyên tắc chọn giữa **Markdown + Agent** và **Code xác định** (tối ưu chi phí)

> **Nguyên tắc vàng:** **Tác vụ cần suy luận/thích ứng ⇒ tạo file Markdown để Agent thực hiện. Tác vụ đơn giản, theo quy tắc cố định ⇒ viết code xác định để xử lý (0 token, nhanh, tiết kiệm chi phí).**

Không lạm dụng Agent cho việc code làm được trong vài mili-giây với chi phí 0 đồng, và ngược lại không viết code cào/rẽ nhánh chắp vá cho việc cần AI đọc hiểu.

### Cây quyết định trước khi triển khai
1. **Việc có giải được bằng luật cố định, regex, SQL, tính toán số học hoặc gọi API có schema ổn định không?**
   → **Có ⇒ Viết code xác định** (Python/Node.js gọn nhẹ), không gọi Agent để tiết kiệm chi phí token và độ trễ.
2. **Việc có cần đọc hiểu ngữ cảnh tự nhiên, tương tác trình duyệt/UI, tra cứu trang web hay đổi bố cục, hoặc suy luận/tổng hợp không?**
   → **Có ⇒ Tạo hoặc cập nhật file Markdown (`.md`)** mô tả rõ mục tiêu, đầu vào, định dạng đầu ra và điều kiện dừng để giao Agent thực hiện.
3. **Việc có cả hai phần?**
   → **Tách đôi (Hybrid):** Code làm phần rẻ & cố định (lọc sớm trước model, kiểm tra quyền, validate schema đầu ra, lưu SQLite/ledger, ghi file an toàn); Markdown hướng dẫn Agent chỉ xử lý đúng phần suy luận ở giữa (ví dụ: `price-check.mjs` + `PRICE-CHECK.md` + `price_store.py`, hoặc bộ lọc `F1–F6` bằng code trước khi gọi model GĐ1).

### Bảng phân ranh giới bắt buộc

| Nhóm tác vụ | Cách làm bắt buộc | Lý do & Ví dụ chuẩn trong repo |
|---|---|---|
| **Cần Agent (tạo Markdown `.md`)**<br>Tra cứu web/giá model, tái hiện lỗi Webapp/UI (GĐ2), sửa mã & tự kiểm (GĐ3), phân tích dữ kiện mơ hồ, đánh giá/smoke, chuẩn hóa nội dung báo cáo/ticket | **Viết/cập nhật file Markdown hướng dẫn cho Agent** + runner mỏng (Node.js/MCP nếu cần). **Không** viết script Python cào web hay mô phỏng lại việc Agent làm được. | Linh hoạt khi nguồn ngoài/UI thay đổi, dễ sửa quy trình bằng chữ.<br>Ví dụ: [`listener/gd2-native/PRICE-CHECK.md`](listener/gd2-native/PRICE-CHECK.md), [`listener/gd2-native/AGENT.md`](listener/gd2-native/AGENT.md), [`listener/gd2-native/MICROBIG-GD2.md`](listener/gd2-native/MICROBIG-GD2.md), [`listener/gd2-native/MICROBIG-GD3.md`](listener/gd2-native/MICROBIG-GD3.md), [`scripts/AGENT-RUNBOOKS.md`](scripts/AGENT-RUNBOOKS.md) |
| **Đơn giản / Cố định (viết Code — 0 token)**<br>Lọc trước tin nhắn (`F1–F6`, link-only, xã giao), validate schema/JSON, tính chi phí/thống kê, sắp xếp/truy vấn SQLite, API cố định (Telegram, GitHub, Admin HTTP), RBAC, bảo mật `secretd`, policy/hash check, đóng gói & deploy/rollback systemd | **Viết hoặc dùng code xác định** (Python/Node.js). **Không** gọi LLM/Agent để làm những việc này. | Chi phí token = `0`, chạy tức thì, kết quả lặp lại 100%, an toàn bảo mật.<br>Ví dụ: `listener/src/tg_triage/` (`decision_rules.py`, `admin.py`, `admin_people.py`, `price_store.py`, `secretd.py`), `deploy/agentfleet_deploy.py`, `deploy/build_wheel.py`, `scripts/check-telegram-triage-policy.py`, `scripts/build-assistant-pack.py` |
| **Quy tắc nghiệp vụ & mẫu trình bày**<br>Bảng luật phân loại, form ticket/comment, prompt trích dữ kiện | **Chỉnh sửa trực tiếp file Markdown** trong `listener/rules/`, `listener/templates/`, `listener/prompts/` | Tách biệt quy tắc khỏi code runtime.<br>Ví dụ: [`listener/rules/README.md`](listener/rules/README.md) |

### Quy tắc cụ thể với `scripts/` và Python
- **KHÔNG** thêm script Python cào web (`urllib`, `requests`, `selenium`, `playwright` Python) hoặc script smoke/eval/báo cáo rải rác vào `scripts/`.
- Thư mục `scripts/` giữ gọn cho các công cụ xác định thực sự cần thiết (`check-telegram-triage-policy.py`, `build-assistant-pack.py`) và quy trình Markdown tại [`scripts/AGENT-RUNBOOKS.md`](scripts/AGENT-RUNBOOKS.md).
- Khi tách một quy trình Python cũ sang Agent, đưa hướng dẫn vào file `.md` rõ đầu vào, đầu ra JSON/Markdown và tiêu chí dừng; chỉ giữ lớp kiểm tra schema/ghi tệp an toàn bằng code ở phía host.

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
