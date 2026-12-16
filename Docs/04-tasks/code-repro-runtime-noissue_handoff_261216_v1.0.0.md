# Bàn giao Evidence GĐ2 từ Codegraph cho main

v1.0.0 · 16/12/2026 · Owner AlexChu · Phạm vi Bug Webapp

**Khi chuẩn bị PR hoặc phát hành lên `gw-01`, hãy đối chiếu nhánh và SHA trước.** Bản này mô tả mã tại [`da126b3`](https://github.com/SotaThao/Listener-ticket/commit/da126b3dc28546b1bbf3c5d2ea112f8f683cb34d). Trạng thái cài đặt, quyền công bố và GO phải được xác minh cho từng đợt.

## 1. Đọc thay đổi từ main

Chạy tại gốc repo. Các lệnh này không đổi nhánh làm việc. Nếu fetch lỗi hoặc nhánh đã bị xóa, kiểm tra PR đã merge và SHA phát hành trước khi dùng lại thông tin cũ.

```sh
git fetch origin --prune
git rev-parse origin/main origin/PersonalProjectJob/Codegraph
git log --oneline --cherry-pick --right-only --no-merges origin/main...origin/PersonalProjectJob/Codegraph
git diff --name-status origin/main...origin/PersonalProjectJob/Codegraph
git show origin/PersonalProjectJob/Codegraph:Docs/04-tasks/code-repro-runtime-noissue_handoff_261216_v1.0.0.md
```

Ba chấm cho biết phạm vi PR từ tổ tiên chung. Dùng thêm `git diff origin/main origin/PersonalProjectJob/Codegraph -- <tệp>` khi cần so trực tiếp hai bản. Ghi cả hai SHA vào biên bản kiểm tra. Nếu SHA thay đổi, xem lại phần thay đổi trước khi dùng kết quả cũ.

| Mốc | Điều cần biết |
|---|---|
| [`3da7e9f`](https://github.com/SotaThao/Listener-ticket/commit/3da7e9f4bb6b22303e1a92740c9da0339357b3cc) và [`d9b81e8`](https://github.com/SotaThao/Listener-ticket/commit/d9b81e899e79ff9fc6b8ebcb29a28369fc96ef2a) | Codegraph và main đã nhận cùng CLI, mẫu runbook và plan offline. Không cần chép lại ba tệp. |
| [PR #66](https://github.com/SotaThao/Listener-ticket/pull/66) và [#67](https://github.com/SotaThao/Listener-ticket/pull/67) | Worker lưu trạng thái chụp và cập nhật phần GĐ2 của issue đã có khi được phép. |
| [PR #68](https://github.com/SotaThao/Listener-ticket/pull/68) và [#69](https://github.com/SotaThao/Listener-ticket/pull/69) | Đã có bộ triển khai và luồng nhận Bug. Xem [runbook vận hành](../02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md) theo đúng phiên bản. |

## 2. Tìm đúng cặp ảnh

Vận hành dùng quyền đọc được cấp trên `gw-01`. Kiểm tra `[gd2].db_path` của bản cài. Với đường dẫn mẫu, mở `sqlite3 -readonly /var/lib/tg-gd2/gd2.sqlite3` và chạy truy vấn sau. Thay hai giá trị ví dụ bằng repo và số issue đã xác minh.

```sql
SELECT j.repo, j.issue_number, j.state, j.reason, j.verdict,
       c.run, c.outcome, j.before_sha, j.after_sha
FROM gd2_jobs AS j
LEFT JOIN gd2_captures AS c
  ON c.repo = j.repo AND c.issue_number = j.issue_number
 AND c.run = json_extract(j.result, '$.run')
 AND c.job = json_extract(j.result, '$.job')
 AND c.outcome = 'stored'
WHERE j.repo = 'owner/repo' AND j.issue_number = 123;
```

Chỉ ghép lượt đã lưu khớp với kết quả của job. Nếu thiếu `run`, đối chiếu lịch sử `gd2_captures` và biên nhận theo repo, issue và lượt. Không chọn thư mục mới nhất theo giờ hoặc tự gửi lại khi chưa rõ kết quả.

| Vị trí dưới `/data/agentfleet/gd2-evidence/worker/` | Kiểm tra |
|---|---|
| `pairs/<run>/` | Đúng hai ảnh đã che `01-before.png` và `02-after.png`. Kiểm nội dung, đối chiếu hai SHA-256 khác nhau với kết quả và biên nhận. |
| `receipts/<run>` | Đối chiếu biên nhận của `gd2store` với đúng job và lượt. Giữ dữ liệu này nội bộ. |
| `claims/` | Giữ dấu đã nhận việc để đối soát. Không xóa để thử lại. |

**Không đặt thêm tệp trong `pairs/` hoặc `pairs/<run>/`.** [Kho ảnh](../../listener/src/tg_triage/bug_vault.py) kiểm cả tên lẫn số tệp. [CLI offline](../../scripts/evidence-run.py) dùng thư mục riêng bên ngoài kho này. Mẫu `RUNBOOK.md` và `tool-calls.jsonl` chỉ phục vụ bộ hồ sơ thử. Việc sinh tự động hai tệp này cho worker còn trong [kế hoạch](./code-repro-runtime-noissue_evidence-plan_261214_v1.0.0.md).

## 3. Checklist trước khi tạo PR

- [ ] Người tạo PR đối chiếu §1, xác nhận đúng nhánh đích, kiểm `git status --short` và `git diff --check origin/main...HEAD`. Loại dữ liệu thật, ảnh, phiên đăng nhập, log và tệp cấu hình riêng khỏi diff.
- [ ] Với thay đổi tài liệu hoặc CLI, kiểm liên kết và chạy thử `init`, `inventory` theo kế hoạch §9 trên thư mục tạm. Kiểm mã lượt, hai lần tạo riêng, log rỗng lúc đầu và SHA-256.
- [ ] Với thay đổi worker, kiểm lấy đúng cặp, mất phản hồi, hết quyền, gửi lặp và đọc lại issue theo [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md). Ghi rõ SHA, môi trường, lệnh, kết quả và phần chưa chạy. Tách kết quả giả lập khỏi kết quả máy cài.

## 4. Trước khi triển khai lên gw-01

- [ ] Vận hành đối chiếu [phiếu P1–P13 và điều kiện dừng](../../listener/rules/preflight.md), [phạm vi Bug §8.5](../02-engineering/code-repro-runtime/plan.md#webapp-go-live), P3 chung, GATE 0b và quyền theo đợt. PR tài liệu không cấp quyền cài, bật worker hay đăng ảnh.
- [ ] Đối chiếu SHA checkout đã review với `build.json`, hash wheel, bộ trình duyệt và manifest runtime. Dùng cùng phiên bản cho worker và `gd2store`. CLI và mẫu offline nằm ngoài wheel Listener.
- [ ] Lưu mã backup và kiểm đường khôi phục theo [hướng dẫn triển khai](../../deploy/README.md). Xác nhận đúng repo, actor, thời hạn, ngân sách lượt, quyền thư mục, dung lượng và phiên tách biệt. Giữ `publish = false` khi nghiệm thu chụp.

## 5. Sau cài đặt và khi cần rollback

- [ ] Theo [runbook gw-01](../02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md#deploy-and-capture), ghi kết quả preflight, phiên bản cài, trạng thái hai actor, hai proxy socket và worker. Kiểm tra trên gateway khi máy cá nhân tắt. Với Bug đủ điều kiện, xác nhận `captured`, đúng cặp ảnh ở §2 và issue chưa thay đổi.
- [ ] Chỉ khi Owner duyệt công bố riêng, đối chiếu toàn bộ job chờ trước khi bật. Kiểm `published`, đúng một mục GĐ2 và hai ảnh hiển thị trên đúng issue. Đính tệp qua editor GitHub. Không dùng GitHub Release. Giữ ảnh hợp lệ 7 ngày sau đối soát cuối theo chính sách, giữ riêng lượt chưa rõ. Checklist không thực hiện xóa.
- [ ] Khi sai đích, sai hash, lộ dữ liệu hoặc chưa rõ kết quả, dừng bước liên quan, giữ DB, ảnh và biên nhận, báo Owner. Khi có quyết định rollback, theo [quy trình khôi phục](../02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md#publish-and-roll-back). Kiểm lại hai cờ đã tắt, trạng thái dịch vụ và bản Listener. Rollback giữ nguyên chỉnh sửa đã đăng trên GitHub.

Ghi lại SHA, thời điểm, người kiểm, kết quả, đường dẫn bằng chứng nội bộ và việc còn mở cho mỗi đợt. Mục chưa có chứng cứ giữ trạng thái chưa kiểm.

## Related Documents

[Master GĐ2](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Tiến độ](code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Worker](../../listener/src/tg_triage/gd2_worker.py) · [Đính ảnh và cập nhật issue](../../listener/src/tg_triage/gd2_publish.py)

## Changelog

| Phiên bản | Giờ VN | Cập nhật |
|---|---|---|
| v1.0.0 | 16/12/2026 18:19 | Bàn giao từ Codegraph, tra ảnh, kiểm PR, triển khai và phục hồi. |
