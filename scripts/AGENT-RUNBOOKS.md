# AGENT-RUNBOOKS — Quy trình vận hành & kiểm chứng bằng Markdown (thay thế script Python Nhóm 1)

> Theo quy tắc tại [`AGENT.md`](../AGENT.md), thư mục `scripts/` chỉ giữ 2 công cụ xác định cốt lõi ([`check-telegram-triage-policy.py`](check-telegram-triage-policy.py) và [`build-assistant-pack.py`](build-assistant-pack.py)).
> 29 script Python smoke/eval/reformat/drill/catalog trước đây đã được loại bỏ và chuyển thành các quy trình Markdown dưới đây để Agent thực hiện trực tiếp bằng công cụ sẵn có (CLI, GitHub API, Playwright MCP, SQLite `mode=ro`).

---

## 1. Kiểm tra phân loại GĐ1, cache prompt & chi phí model
*(Thay thế: `*-smoke.py`, `eval-assistant-p8.py`, `pr2-assistant-acceptance.py`, `replay-assistant-decide.py`, `probe-prompt-cache.py`, `router_usage.py`, `app-server-smoke.py`)*

1. **Nguồn sự thật:** Đọc bộ luật ACTIVE tại [`listener/rules/README.md`](../listener/rules/README.md) (`states.md`, `facts.md`, `readiness.md`, `questions.md`, `channels.md`, `examples.md`) và gói đóng gói `listener/assistant/assistant-core.json`.
2. **Kiểm tra cấu hình & pack:**
   - Sau khi sửa luật hoặc prompt, chạy `python scripts/build-assistant-pack.py --check` (hoặc dựng lại rồi kiểm).
   - Trên máy chạy (`gw-01`), dùng `tg_triage check-config` để xác minh fingerprint rules và kết nối cấu hình.
3. **Đánh giá/đối soát lượt chạy:**
   - Đọc bảng `classification_runs`, `classification_tool_calls`, `model_usage` từ SQLite ở chế độ **chỉ đọc (`mode=ro`)** — không tạo tin giả hay replay lại tin production.
   - Khi cần kiểm chứng tình huống mới (smoke/replay), dùng thư mục scratch tạm ngoài repo với dữ liệu giả, ghi kết quả thật vào báo cáo và xóa script tạm ngay sau khi xong.

---

## 2. Chuẩn hóa nội dung GitHub Issue & Xuất báo cáo Evidence
*(Thay thế: `reformat-telegram-issue.py`, `repro-report.py`, `export-published-evidence.py`, `evidence-run.py`)*

1. **Mẫu bắt buộc:** Mọi issue/comment/báo cáo phải tuân thủ khuôn chuẩn tại [`Docs/templates/github-ticket/README.md`](../Docs/templates/github-ticket/README.md) và [`listener/templates/github-ticket/`](../listener/templates/github-ticket/).
2. **Quy trình chuẩn hóa issue đã tạo (TG-27):**
   - Đọc issue hiện tại qua `gh issue view` (giữ nguyên khối `Tin gốc` và các `source_marker`).
   - Dựng bản xem trước theo đúng mẫu chuẩn, kiểm tra không lộ token/bí mật/thông tin nhạy cảm.
   - Đối chiếu SHA / nội dung hiện tại trước khi cập nhật; chỉ ghi đè bằng `gh issue edit --body-file` khi có yêu cầu của Owner, sau đó đọc lại để xác nhận.
3. **Báo cáo evidence GĐ2:**
   - Đọc trực tiếp thư mục ticket (`TASK.md`, `RESULT.md`, `evidence/*.png`) trên máy chạy hoặc từ PR/Issue liên quan; không dùng script trung gian Python để tái tạo báo cáo.

---

## 3. Tái hiện Webapp / POS GĐ2
*(Thay thế: `gd2_pos_check.py`, `gd2_recovery.py`, `gd2_rehearse.py`, `scripts/gd2_webapp/*`)*

- Luồng GĐ2 hiện vận hành hoàn toàn theo kiến trúc **Markdown + Node.js + Playwright MCP** trong [`listener/gd2-native/`](../listener/gd2-native/).
- Khi cần tái hiện thủ công hoặc kiểm chứng lỗi Webapp/POS:
  1. Đọc [`listener/gd2-native/AGENT.md`](../listener/gd2-native/AGENT.md) (Nexora) hoặc [`listener/gd2-native/MICROBIG-GD2.md`](../listener/gd2-native/MICROBIG-GD2.md) (Microbig).
  2. Điều hướng và tương tác thật qua Playwright MCP, lưu ảnh bằng chứng `.png` vào `evidence/`, ghi kết luận trung thực theo form 4 mục trong `RESULT.md`.

---

## 4. Đối chiếu & Cập nhật danh mục phân hệ Nexora
*(Thay thế: `scripts/nexora-modules/*.py`)*

1. **Nguồn dữ liệu:**
   - Danh mục đã duyệt: [`listener/assistant/nexora-modules.json`](../listener/assistant/nexora-modules.json).
   - CodeGraph projection trên `gw-01`: `/var/lib/tg-triage-codegraph/projection.json`.
   - Bộ trích xuất Node.js giữ nguyên tại `scripts/nexora-modules/be/` và `scripts/nexora-modules/fe/`.
2. **Quy trình Agent thực hiện khi cần rà soát phân hệ:**
   - Chạy bộ trích xuất Node.js (`be/gen.js`, `fe/build.mjs`) trên bản sao repo BE/FE mới nhất.
   - Agent trực tiếp đối chiếu chênh lệch route/màn hình/API giữa bản trích xuất, `projection.json` và `listener/assistant/nexora-modules.json`, tổng hợp báo cáo dạng Markdown trình Owner duyệt trước khi cập nhật catalog.
