# Bàn giao Evidence GĐ2 cho main

v1.0.2 · 17/12/2026 · Owner AlexChu · Nhật ký chụp Bug Webapp

**[PR #74](https://github.com/SotaThao/Listener-ticket/pull/74) tích hợp ghi nhật ký vào bước chụp Bug.** [PR #70](https://github.com/SotaThao/Listener-ticket/pull/70) bàn giao tài liệu và cách thử offline. Trước khi nghiệm thu trên `gw-01`, kiểm SHA bản cài và mô-đun `tg_triage/gd2_runbook.py` trong wheel. Xác minh quyền công bố và GO riêng cho từng đợt.

## 1. Đọc thay đổi từ main

Chạy tại gốc repo. Các lệnh này không đổi nhánh làm việc. Nếu fetch lỗi hoặc nhánh đã bị xóa, kiểm tra PR đã merge và SHA phát hành trước khi dùng lại thông tin cũ.

```sh
git fetch origin --prune
gh pr view 74 --json state,baseRefName,headRefName,headRefOid,mergeCommit
git rev-parse origin/main origin/feature/noissue_gd2-case-toolbox
git diff --name-status origin/main...origin/feature/noissue_gd2-case-toolbox
git show origin/feature/noissue_gd2-case-toolbox:listener/src/tg_triage/gd2_runbook.py
```

Khi PR đang mở, đối chiếu `headRefOid` với SHA nhánh nguồn. Ba chấm cho biết phạm vi PR từ tổ tiên chung. Sau khi merge, lấy SHA từ `mergeCommit` và kiểm `git show origin/main:listener/src/tg_triage/gd2_runbook.py`. Ghi SHA đã kiểm vào biên bản. Nếu SHA thay đổi, rà lại phần thay đổi trước khi dùng kết quả cũ.

| Mốc | Điều cần biết |
|---|---|
| [`3da7e9f`](https://github.com/SotaThao/Listener-ticket/commit/3da7e9f4bb6b22303e1a92740c9da0339357b3cc) và [`d9b81e8`](https://github.com/SotaThao/Listener-ticket/commit/d9b81e899e79ff9fc6b8ebcb29a28369fc96ef2a) | Codegraph và main đã nhận cùng CLI, mẫu runbook và plan offline. Không cần chép lại ba tệp. |
| [PR #66](https://github.com/SotaThao/Listener-ticket/pull/66) và [#67](https://github.com/SotaThao/Listener-ticket/pull/67) | Worker lưu trạng thái chụp và cập nhật phần GĐ2 của issue đã có khi được phép. |
| [PR #68](https://github.com/SotaThao/Listener-ticket/pull/68) và [#69](https://github.com/SotaThao/Listener-ticket/pull/69) | Đã có bộ triển khai và luồng nhận Bug. Xem [runbook vận hành](../02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md) theo đúng phiên bản. |
| [PR #72](https://github.com/SotaThao/Listener-ticket/pull/72), [#73](https://github.com/SotaThao/Listener-ticket/pull/73) và [#74](https://github.com/SotaThao/Listener-ticket/pull/74) | Giữ luồng editor và đối chiếu biên nhận của GĐ1. Trong kho công cụ, chỉ Bug đủ điều kiện chụp mới sinh hồ sơ. Task và Feedback xử lý chữ theo quyền riêng. |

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
WHERE j.repo = 'owner/repo' COLLATE NOCASE AND j.issue_number = 123;
```

Chỉ ghép lượt đã lưu khớp với kết quả của job. Nếu thiếu `run`, đối chiếu lịch sử `gd2_captures` và biên nhận theo repo, issue và lượt. Không chọn thư mục mới nhất theo giờ hoặc tự gửi lại khi chưa rõ kết quả.

| Vị trí dưới `/data/agentfleet/gd2-evidence/worker/` | Kiểm tra |
|---|---|
| `pairs/<run>/` | Đúng hai ảnh đã che `01-before.png` và `02-after.png`. Kiểm nội dung, đối chiếu hai SHA-256 khác nhau với kết quả và biên nhận. |
| `receipts/<run>` | Đối chiếu biên nhận của `gd2store` với đúng job và lượt. Giữ dữ liệu này nội bộ. |
| `claims/` | Giữ dấu đã nhận việc để đối soát. Không xóa để thử lại. |

**Không đặt thêm tệp trong `pairs/` hoặc `pairs/<run>/`.** [Kho ảnh](../../listener/src/tg_triage/bug_vault.py) kiểm cả tên lẫn số tệp.

### Tra nhật ký từng lượt

Với bản worker đã tích hợp [nhật ký tự động](../../listener/src/tg_triage/gd2_runbook.py), mở DB worker ở chế độ chỉ đọc như trên. Truy vấn sau liệt kê cả lần thử lỗi, lần thử lại và trạng thái chờ ghi hồ sơ. Không xuất cột `ticket` hoặc dữ liệu thô.

```sql
SELECT c.id, c.repo, c.issue_number, c.job, c.run, datetime(c.started_at, 'unixepoch') AS started_utc,
       c.outcome, r.pending
FROM gd2_captures AS c
LEFT JOIN gd2_runbooks AS r ON r.capture_id = c.id
WHERE c.repo = 'owner/repo' COLLATE NOCASE AND c.issue_number = 123
ORDER BY c.id;
```

Từ thư mục chứa DB, mở `evidence/tickets/<owner>/<repo>/ticket-123/run-<run>/RUNBOOK.md`. Giữ đúng chữ hoa và chữ thường của `c.repo` khi mở thư mục Linux. Kiểm lệnh theo `call_id` trong `tool-calls.jsonl` cùng thư mục. Đối chiếu SHA-256 với đúng cặp ở trên. Lệnh `unknown` cần kiểm biên nhận trước khi kết luận. Xem [phạm vi ghi và phục hồi](./code-repro-runtime-noissue_evidence-plan_261214_v1.0.0.md#7-solution-vs-codebase).

Khi `pending=1`, worker thử ghi lại ở vòng quét sau. Nếu còn cảnh báo `gd2 runbook recovery pending`, kiểm dung lượng, quyền và xung đột JSONL. Giữ nguyên bản gốc để đối soát. Khi đã ghi xong và lượt đã chốt, worker bỏ bản tạm khỏi bảng nên `pending` có thể là `NULL`. Lượt trước khi nâng cấp có thể chưa có hai tệp. Không chạy `init` để dựng lại lịch sử.

## 3. Checklist trước khi tạo PR

- [ ] Người tạo PR đối chiếu §1, xác nhận đúng nhánh đích, kiểm `git status --short` và `git diff --check origin/main...HEAD`. Loại dữ liệu thật, ảnh, phiên đăng nhập, log và tệp cấu hình riêng khỏi diff.
- [ ] Với thay đổi tài liệu hoặc CLI, kiểm liên kết và chạy thử `init`, `inventory` theo kế hoạch §9 trên thư mục tạm. Kiểm mã lượt, hai lần tạo riêng, log rỗng lúc đầu và SHA-256.
- [ ] Với thay đổi worker, kiểm lấy đúng cặp, mất phản hồi, hết quyền, gửi lặp và đọc lại issue theo [QA](../03-qa/code-repro-runtime-noissue_qa_261213_v1.0.0.md). Ghi rõ SHA, môi trường, lệnh, kết quả và phần chưa chạy. Tách kết quả giả lập khỏi kết quả máy cài.
- [ ] Từ `listener/` với các phụ thuộc đã cài, chạy `python -B -m unittest tests.test_gd2_worker tests.test_gd2_publish tests.test_gd2_transport tests.test_gd2_webapp`. Kiểm các ca phụ thuộc Linux trên máy phù hợp.
- [ ] Thử riêng với DB tạm và hai actor giả. Quan sát hai tệp trước khi actor chụp trả về. Ngắt sau sự kiện đầu, chạy lại worker và kiểm lệnh đọc lại giữ cùng mã lượt. Giả lập lỗi ghi sau khi đã có ảnh, xác nhận vòng quét tiếp theo ghi nốt tệp và không gọi chụp lần hai. Kiểm thêm cặp sai hash, thư mục liên kết, hạn mức một lượt và luồng chỉ xử lý chữ.

**Kiểm thử cách ly ngày 17/12 cho phần tích hợp trên nền `3f78043`** — Trên Windows, bộ bốn mô-đun trên và 12 ca bổ sung ngoài repo chạy tổng cộng 87 ca. 78 ca đạt, bỏ qua 8 ca `SO_PEERCRED` và 1 ca tạo symlink. 12 ca bổ sung gồm 9 ca nhật ký và 3 ca phân luồng với dữ liệu giả. Kết quả này chưa xác nhận phiên bản đang chạy trên gateway.

## 4. Trước khi triển khai lên gw-01

- [ ] Vận hành đối chiếu [phiếu P1–P13 và điều kiện dừng](../../listener/rules/preflight.md), [phạm vi Bug §8.5](../02-engineering/code-repro-runtime/plan.md#webapp-go-live), P3 chung, GATE 0b và quyền theo đợt. PR tài liệu không cấp quyền cài, bật worker hay đăng ảnh.
- [ ] Đối chiếu SHA checkout đã review với `build.json`, hash wheel, bộ trình duyệt và manifest runtime. Dùng cùng phiên bản cho worker và `gd2store`. CLI và mẫu offline nằm ngoài wheel Listener.
- [ ] Lưu mã backup và kiểm đường khôi phục theo [hướng dẫn triển khai](../../deploy/README.md). Xác nhận đúng repo, actor, thời hạn, ngân sách lượt, quyền thư mục, dung lượng và phiên tách biệt. Giữ `publish = false` khi nghiệm thu chụp.

## 5. Sau cài đặt và khi cần rollback

- [ ] Theo [runbook gw-01](../02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md#deploy-and-capture), ghi kết quả preflight, phiên bản cài, trạng thái hai actor, hai proxy socket và worker. Kiểm tra trên gateway khi máy cá nhân tắt. Với Bug đủ điều kiện, xác nhận `captured`, đúng cặp ảnh ở §2 và issue chưa thay đổi.
- [ ] Đối chiếu hai tệp hồ sơ ở §2, quyền thư mục `0700`, tệp `0600`, đúng job và run. Kiểm tra hai sự kiện cho mỗi lệnh đã kết thúc và kho ảnh vẫn chỉ có hai PNG. Giữ hồ sơ nội bộ khi công bố.
- [ ] Chỉ khi Owner duyệt công bố riêng, đối chiếu toàn bộ job chờ trước khi bật. Kiểm `published`, đúng một mục GĐ2 và hai ảnh hiển thị trên đúng issue. Đính tệp qua editor GitHub. Không dùng GitHub Release. Giữ ảnh hợp lệ 7 ngày sau đối soát cuối theo chính sách, giữ riêng lượt chưa rõ. Checklist không thực hiện xóa.
- [ ] Khi sai đích, sai hash, lộ dữ liệu hoặc chưa rõ kết quả, dừng bước liên quan, giữ DB, ảnh và biên nhận, báo Owner. Khi có quyết định rollback, theo [quy trình khôi phục](../02-engineering/gd2-runtime-noissue_runbook_261216_v1.0.0.md#publish-and-roll-back). Kiểm lại hai cờ đã tắt, trạng thái dịch vụ và bản Listener. Rollback giữ nguyên chỉnh sửa đã đăng trên GitHub.

Ghi lại SHA, thời điểm, người kiểm, kết quả, đường dẫn bằng chứng nội bộ và việc còn mở cho mỗi đợt. Mục chưa có chứng cứ giữ trạng thái chưa kiểm.

## Related Documents

[Master GĐ2](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Tiến độ](code-repro-runtime-noissue_tasks_261213_v1.0.0.md) · [Worker](../../listener/src/tg_triage/gd2_worker.py) · [Đính ảnh và cập nhật issue](../../listener/src/tg_triage/gd2_publish.py)

## Changelog

| Phiên bản | Giờ VN | Cập nhật |
|---|---|---|
| v1.0.2 | 17/12/2026 11:23 | Cập nhật nhánh PR #74, cách tra đúng thư mục theo tên repo, phạm vi kiểm thử và cách đối chiếu cặp ảnh. |
| v1.0.1 | 16/12/2026 20:33 | Bổ sung truy vấn mọi lần thử, vị trí hồ sơ, phục hồi và checklist kiểm worker mới. |
| v1.0.0 | 16/12/2026 18:19 | Bàn giao từ Codegraph, tra ảnh, kiểm PR, triển khai và phục hồi. |
