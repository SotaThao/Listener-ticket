---
type: doc
title: "Engineering #119 · Hệ thống năm bot"
status: draft
area: platform
created: 2026-12-26
owner: AlexChu
---

# Engineering #119 · Hệ thống năm bot

- **Ticket:** #119 · **Nhánh tích hợp:** `staging`
- **Executor:** Claude Code (harness AlexChu)
- **Trạng thái:** phần 1 đã viết và có test. Chưa có agent, kênh hay GitHub thật. Chưa cài lên máy nào.

## 1. Phạm vi

| Phần | Nội dung | Trạng thái |
|---|---|---|
| 1 | `agent-team/core`: trạng thái ticket, hàng chờ từng bot, quyền từng vai, tin chờ gửi | Xong, chờ review |
| 2 | Chạy DEV và QA & Release, có nhật ký từng bước (#116) | Chưa làm |
| 3 | Listener với bộ nối đầu tiên, rồi BA | Chưa làm |
| 4 | Điều phối (máy, quota) và trang quản trị | Chưa làm |

Mã nằm trong `agent-team/`, không dùng và không sửa mã của `listener/`. Cần Node 22.13 trở lên vì dùng `node:sqlite` có sẵn, không cài thêm gói nào.

## 2. Các tệp

| Tệp | Việc |
|---|---|
| `core/flow.mjs` | Bảng trạng thái và sự kiện: ai được làm gì, cần dữ liệu nào, ticket đi đâu. Không lưu gì |
| `core/team.mjs` | Lưu vào một tệp SQLite: nhận việc, ghi sự kiện, tin chờ gửi, tạm dừng |
| `core/status.mjs` | Lệnh chỉ đọc: xem hàng chờ, hoặc lịch sử một ticket |

## 3. Trạng thái và bot

| Trạng thái | Bot nhận việc | Sự kiện → trạng thái kế |
|---|---|---|
| `dang-lam-ro` | BA | `hoi-khach` → `cho-khach`; `ro-loi` → `dang-tai-hien`; `ro-viec` → `dang-de-xuat` |
| `cho-khach` | — | Listener: `khach-tra-loi` → `dang-lam-ro` |
| `dang-tai-hien` | QA | `tai-hien-duoc` → `dang-de-xuat`; `khong-tai-hien` → `dang-lam-ro` |
| `dang-de-xuat` | DEV | `de-xuat` → `cho-duyet` |
| `cho-duyet` | — | Owner: `duyet` → `san-sang`; `tra-lai` → `dang-de-xuat` |
| `san-sang` | Điều phối | `giao-may` → `dang-lam` |
| `dang-lam` | DEV trên máy được giao | `tra-ban-sua` → `dang-kiem`; Điều phối: `mat-may` → `dang-chuyen` |
| `dang-chuyen` | Điều phối | `giao-may` → `dang-lam` |
| `dang-kiem` | QA, phần AI | `nghiem-thu-dat` → `dang-giao`; `khong-dat` → `dang-lam` |
| `dang-giao` | QA & Release, phần chương trình | `da-tao-pr` → `cho-merge`; `khong-dat` → `dang-lam` |
| `cho-merge` | — | Chương trình: `da-merge` → `da-trien-khai`; `ci-loi` → `dang-lam` |
| `da-trien-khai` | QA | `kiem-dat` → `hoan-thanh`; `kiem-khong-dat` → `cho-owner` |
| `cho-owner`, `da-dung` | — | Owner: `tra-loi`, chọn nơi ticket quay về |

`dang-giao` cũng hiện là "Đang kiểm". Nó tách riêng để AI báo đạt vẫn chưa đủ tạo PR. `da-dung` là trạng thái khi Owner dừng ticket. Mọi bot đang giữ ticket đều có `hoi-owner` → `cho-owner`, trừ lúc kiểm bản đã triển khai.

## 4. Quy tắc được chặn bằng mã

- **Một lượt duy nhất.** Nhận việc trả về một khóa. Bot chạy lại dưới cùng tên thì nhận lại ticket với khóa mới; khóa cũ bị từ chối. Không có thời hạn nào.
- **Một vòng sửa**, dùng chung cho nghiệm thu và CI. Hết vòng thì hỏi Owner. Owner cho làm tiếp thì tính lại từ đầu.
- **Chuyển máy tối đa hai lần.** Mỗi máy một ticket.
- **Trùng tệp:** ticket có tệp đang được sửa ở ticket khác thì được bỏ qua, ticket kế tiếp chạy trước.
- **Tự merge** chỉ khi Owner ủy quyền đúng ticket đó. Đề xuất mới hoặc khách bổ sung thông tin thì ủy quyền hết hiệu lực.
- **Một PR** cho mỗi ticket, kể cả khi sửa lại.
- **Cùng một tin** chỉ tạo một ticket.
- **Khách bổ sung khi chưa duyệt:** bot đang giữ phải đọc lại rồi mới chuyển tiếp được.
- **Tin cho khách:** nếu chương trình tắt lúc đang gửi thì không tự gửi lại mà hỏi Owner. Tin cho Owner thì gửi lại đến khi có biên nhận.
- **Lịch sử** chỉ ghi thêm, không sửa và không xóa.

## 5. Giới hạn

- Vai do chương trình gọi khai báo. Lõi chặn sai vai, nhưng không xác thực người gọi. Ai ghi được tệp dữ liệu thì làm được mọi việc, nên agent không được có quyền vào tệp này. Phần 2 và 4 phải giữ ranh giới đó.
- Trước khi tạo PR phải gọi `check`, trước khi tự merge phải gọi `mayMerge`. Giữa lần hỏi và lúc làm vẫn có một khoảng rất ngắn.
- Ticket trên GitHub do Listener tạo ở phần 3. Lõi chỉ nhận số ticket đã có.

## 6. Kiểm thử

`node --test agent-team/core/test/team.test.mjs`: tệp SQLite thật; năm tiến trình cùng nhận 30 ticket mà không ticket nào bị nhận hai lần.

**Chưa kiểm:** Linux, macOS, mất điện giữa lúc ghi.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-26 | Bản đầu, phần 1 |
