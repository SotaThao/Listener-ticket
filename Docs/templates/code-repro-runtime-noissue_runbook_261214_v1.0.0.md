# RUNBOOK.md · Hướng dẫn tái hiện và nhật ký của một lượt chạy

Mẫu offline v1.0.1 · Owner AlexChu · Nội bộ · GĐ2

Lệnh `init` của [CLI offline](../../scripts/evidence-run.py) tạo một file `RUNBOOK.md` ở gốc hồ sơ thử. Worker trên gateway lưu cặp ảnh riêng. Không đặt mẫu này vào `pairs/` hoặc `pairs/<run>/`. Điền thông tin thực vào các trường trong ngoặc nhọn. Bỏ hướng dẫn soạn, ví dụ và phần tham chiếu mẫu khi sinh file. Nếu thiếu dữ liệu, ghi “chưa xác định” kèm nguyên nhân. Mọi đường dẫn tính từ thư mục run.

## 1. Đọc nhanh

| Trường | Giá trị |
|---|---|
| Job / run / lần thử / run trước | `{job_id}` / `{run_id}` / {n} / {parent_run_id} |
| Ticket tại thời điểm chốt | {repo và số issue hoặc pending, tra chỉ mục theo job_id} |
| Bắt đầu / kết thúc / thời lượng | {UTC ISO 8601} / {UTC hoặc đang chạy} / {ms} |
| Kịch bản và vai | {mục tiêu đã lọc} · {vai tài khoản} |
| Môi trường và thiết bị | {env} · {trình duyệt, viewport, hướng màn hình} |
| Phiên bản | {SHA FE/BE đã đọc} · {phiên bản đang chạy nếu xác minh được} |
| Kết luận GĐ1 / GĐ2 | {kết luận đọc code} / {kết luận chạy thật theo từng môi trường} |
| Bước cần xem trước | {step_id, hiện tượng, đường dẫn ảnh khoanh đỏ hoặc lý do thiếu} |
| Tình trạng bộ tệp | {đang ghi, đầy đủ, thiếu tệp hoặc bị gián đoạn} |
| Việc tiếp theo | {ai xử lý, hành động, điều kiện cho phép tiếp tục} |

## 2. Cách chạy lại

1. Xác nhận {điều kiện đầu vào}, {vai}, {môi trường}, {dữ liệu thử} và {kết quả mong đợi}. Lấy phiên đăng nhập qua runner được cấp quyền. Không chép thông tin đăng nhập vào tài liệu.
2. Ghi lại trình tự thao tác người dùng trong bảng. Chỉ chạy bước đã được phép ở đúng môi trường. Bước ghi trên Production phải dừng trước khi gửi. Khi chuyển môi trường, tạo phiên riêng và kiểm tra lại điều kiện đầu vào.
3. Đối chiếu kết quả từng bước với ảnh gốc và sự kiện liên quan. Ghi rõ đâu là quan sát và đâu là giả thuyết cần kiểm tra. Chạy lại trong run mới, giữ nguyên lượt cũ.

| Bước | Môi trường | Thao tác có thể lặp lại | Mong đợi | Quan sát thực tế | Tệp và call_id |
|---|---|---|---|---|---|
| {001} | {env} | {mở màn hình, chọn mục nào} | {dấu hiệu sẵn sàng} | {điều đã thấy} | {đường dẫn tương đối, mã gọi} |

## 3. Agent thinking · Tóm tắt quyết định

Chỉ ghi căn cứ có thể kiểm chứng, quy tắc áp dụng và hành động đã chọn. Không lưu suy luận riêng tư, prompt hoặc hội thoại thô. Với mỗi lần đổi hướng, người đọc phải tìm được sự kiện hoặc bằng chứng tương ứng.

| Bước | Quan sát và nguồn | Quy tắc hoặc điều kiện | Quyết định | Cách kiểm chứng |
|---|---|---|---|---|
| {step_id} | {tín hiệu, call_id hoặc tệp} | {điều kiện áp dụng} | {tiếp tục, chuyển môi trường, thử lại hoặc dừng} | {kết quả cần thấy} |

## 4. Nhật ký gọi tool

Đối chiếu sự kiện thực trong `tool-calls.jsonl`. CLI tạo tệp trống. Nếu chưa thu được sự kiện, ghi rõ chưa có dữ liệu. Mỗi lần gọi có một `call_id` duy nhất. Một bước có thể gọi nhiều tool. Ghi tên tool thực và tham số đã rút gọn theo danh sách cho phép. Đề xuất bị chặn trước khi gọi chỉ ghi ở §3. Không biến đề xuất thành lịch sử thực thi.

| Giờ UTC | Bước / call_id | Tool và mục đích | Đầu vào đã lọc | Trạng thái / ms | Kết quả, lỗi hoặc tệp |
|---|---|---|---|---|---|
| {time} | {step_id} / {call_id} | {tool} · {mục tiêu} | {tham số an toàn} | {ok, error, timeout, unknown} / {ms} | {kết quả ngắn, mã lỗi, đường dẫn} |

Mỗi dòng JSONL là một sự kiện. Ghép `started` và `finished` bằng mã gọi. Thiếu sự kiện kết thúc sau khi gián đoạn thì ghi `unknown`.

<!-- example:start -->
Ví dụ giả lập dưới đây dùng tên tool minh họa.

```jsonl
{"at":"2026-12-14T03:10:02.000Z","run_id":"run-20261214T031000Z-a81f","env":"production","step_id":"001","call_id":"c01","event":"started","tool":"browser.screenshot","args":{"screen":"pos"}}
{"at":"2026-12-14T03:10:02.320Z","run_id":"run-20261214T031000Z-a81f","env":"production","step_id":"001","call_id":"c01","event":"finished","tool":"browser.screenshot","status":"ok","duration_ms":320,"file":"production/screenshots/001-open-pos.png"}
```

<!-- example:end -->

## 5. Xử lý ngoại lệ và bàn giao

| Tình huống | Cách xử lý | Ghi vào runbook |
|---|---|---|
| Trang chưa sẵn sàng | Kiểm tra tải trang, loader và phần tử đích. Chỉ thử lại khi còn thời gian và thao tác an toàn | Bước cuối thành công, nguyên nhân, số lần đã thử và thời gian còn lại |
| Bước ghi trên Production | Chặn trước khi gọi. Chuyển Staging hoặc Test được chỉ định nếu đủ điều kiện. Luồng tiền cần xác nhận sandbox | Lý do chặn, môi trường tiếp theo hoặc bước phải dừng |
| Đăng nhập lỗi, OTP hoặc tính năng native | Dừng và chuyển người có quyền kiểm tra | “Không chạy được” kèm lý do, không ghi mã OTP |
| Tool mất phản hồi sau thao tác có tác động | Đánh dấu chưa rõ. Đối chiếu trạng thái bằng thao tác chỉ đọc. Nếu chưa xác minh được, dừng và bàn giao | Mã gọi, lần xác nhận cuối và việc cần kiểm tra trước khi thử lại |
| Ảnh thiếu hoặc hash sai | Giữ tệp còn lại, chặn công bố ảnh lỗi, ghi thiếu evidence | Ảnh bị ảnh hưởng, bước liên quan và cách thu lại |
| Upload chưa rõ kết quả | Giữ lượt, đối chiếu URL và biên nhận trên issue trước khi quyết định | Mã run để tra chỉ mục. Trạng thái phát hành sau khi chốt nằm trong ledger |

<!-- example:start -->
**Ví dụ giả lập về một quyết định.** Tại bước 001, ảnh `production/screenshots/001-open-pos.png` từ `c01` cho thấy màn hình POS đã mở. Bước tiếp theo cần tạo đơn. Quy tắc Production cấm ghi nên runner chưa gọi thao tác tạo đơn. QA chỉ mở phiên Staging với cùng vai khi có quyền thử riêng và dữ liệu mẫu phù hợp. Nếu thiếu môi trường phù hợp, ghi “Không chạy được — thao tác bị cấm”.

<!-- example:end -->

## 6. Kiểm tra trước khi chốt

- [ ] Đối chiếu kết luận từng chặng với bước đã hoàn thành. Chỉ kết luận “Không tái hiện được” khi chạy đủ kịch bản.
- [ ] Nêu rõ giới hạn của lượt chạy. Ghi kết quả khác nhau giữa các lần thử và mã lượt liên quan.
- [ ] Kiểm tra từng đường dẫn, tách ảnh gốc và ảnh khoanh đỏ. Ghi mã sự kiện network hoặc console nếu liên quan.
- [ ] Đối chiếu mọi mã gọi với JSONL. Đánh dấu lệnh chưa rõ, rà dữ liệu nhạy cảm rồi chốt runbook trước khi tính hash.
- [ ] Bàn giao bước còn thiếu và điều kiện chạy lại. Trần mỗi case là 5 phút và tối đa 2 lần chạy lại.

## Related Documents

- [Kế hoạch quản lý evidence GĐ2](../04-tasks/code-repro-runtime-noissue_evidence-plan_261214_v1.0.0.md)
- [Bàn giao Codegraph](../04-tasks/code-repro-runtime-noissue_handoff_261216_v1.0.0.md) · [Master GĐ2](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md)

## Changelog

| Phiên bản | Ngày giờ VN | Nội dung |
|---|---|---|
| v1.0.1 | 16/12/2026 18:20 | Làm rõ phạm vi CLI offline, nhật ký trống và vị trí lưu tách biệt. |
| v1.0.0 | 14/12/2026 01:11 | Mẫu runbook cho từng lượt chạy, quyết định, nhật ký tool và phục hồi. |
