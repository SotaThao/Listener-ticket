---
type: doc
title: "Engineering #116 · Nhật ký từng bước để agent khác làm tiếp"
status: draft
area: platform
created: 2026-12-25
owner: AlexChu
---

# Engineering #116 · Nhật ký từng bước để agent khác làm tiếp

- **Ticket:** #116 · **Branch:** `feature/116_step-journal`
- **Executor:** Claude Code (harness AlexChu)
- **Trạng thái:** phần A đã viết và có test. Phần B chưa làm. Chưa cài lên máy nào.

## 1. Phạm vi

| Phần | Nội dung | Trạng thái |
|---|---|---|
| A | Chương trình `agent-team/step-journal`: lưu bước, làm tiếp, kết luận, đẩy GitHub | Xong, chờ review |
| B | Nối vào bot DEV và QA & Release của hệ năm bot (#119): không giới hạn thời gian, giữ code khi bị ngắt, chạy tiếp từ bước gần nhất, trang quản trị hiện trạng thái theo hoạt động của agent | Chưa làm, mục 8 |

Mã nằm trong `agent-team/`, không dùng mã của `listener/` và không đổi tg-triage hiện tại. Chưa có dịch vụ nào gọi nó. PR vào `staging`.

## 2. Các thành phần

```mermaid
flowchart LR
    A[Agent trong bản sao mã nguồn] -->|journal.mjs step| C[Tạo bản lưu code]
    C -->|một yêu cầu JSON qua SSH| S[journal.mjs serve trên máy điều phối]
    S --> K{Đúng lượt, đủ mục, không có bí mật?}
    K -- Không --> R[Từ chối, nêu lý do]
    K -- Có --> G[(Git trên máy điều phối)]
    G -->|đã commit| A
    G -.->|đẩy sau| H[(Repo nhật ký riêng tư)]
```

| Tệp | Vai trò |
|---|---|
| `note.mjs` | Đọc và kiểm các mục của nhật ký, định dạng phần đầu |
| `snapshot.mjs` | Lấy và dựng lại code trong bản sao của agent |
| `store.mjs` | Nơi lưu: lượt, bước, kết luận, đẩy GitHub |
| `journal.mjs` | Dòng lệnh |
| `AGENT-JOURNAL.md` | Hướng dẫn giao cho agent |

Chỉ cần Node 20 trở lên và Git 2.38 trở lên (`git merge-tree --write-tree`). Không thêm thư viện.

## 3. Nơi lưu

Mỗi dự án một thư mục trên máy điều phối: `journal.git` (repo trần), `config.json`, `push.json`. Chỉ chương trình này ghi vào.

- **Repo trần, không có thư mục làm việc.** Máy tắt giữa chừng thì bước hoặc có đủ cùng commit, hoặc không có. Git chạy với `core.fsync=all`.
- **Quyền ghi là một ref cục bộ** `refs/leases/<ticket>`, giữ mã băm của khóa lượt. Lưu bước và kiểm lượt nằm trong một giao dịch `update-ref`, nên lượt cũ không thể ghi chen vào sau khi ticket đã giao lại. Ref này không được đẩy đi.
- **Hai ticket lưu cùng lúc:** bên đến sau dựng lại commit trên bản mới nhất rồi ghi.

Trong repo nhật ký:

```text
2026/ticket-92/
  TOM-TAT.md       viết lại sau mỗi bước
  buoc-01.md       suy nghĩ
  buoc-01.patch    toàn bộ thay đổi so với phiên bản gốc
  KET-LUAN.md      khi xong
```

Phần đầu của `buoc-NN.md` là YAML, giá trị viết theo JSON: `du_an, ticket, buoc, luot, may, agent, model, trang_thai, phien_ban_goc, patch, cay, tep_da_sua, loai_loi, thoi_diem, ma_kiem`. `may`, `agent`, `model` lấy từ lượt đã giao, không lấy từ lời agent.

`patch` là tên bản lưu ứng với code ở bước đó. Code không đổi so với bước trước thì trỏ về tệp cũ. `không` nghĩa là code đang giống phiên bản gốc.

## 4. Bản lưu code

1. Chép index của bản sao ra tệp tạm, `git add -A` vào index tạm đó. Index thật của agent không đổi.
2. `git write-tree` cho mã `cay`: dấu vân tay của toàn bộ code.
3. `git diff-tree --binary` giữa phiên bản gốc và `cay` cho bản patch. Commit riêng của agent cũng được tính.

Dựng lại làm ngược trên index tạm rồi so `cay`. Khác một byte thì dừng và không đụng vào bản sao. Bản sao phải sạch và ở đúng phiên bản gốc.

Kiểu xuống dòng do cài đặt Git của từng bản sao quyết định, nên bản patch tạo trên Windows và Linux giống nhau.

## 5. Giao thức

Mỗi lần gọi là một tiến trình: một JSON vào, một JSON ra. Tệp phiên chứa lệnh gọi (`store`), số ticket và khóa của lượt.

| `op` | Vào | Ra |
|---|---|---|
| `put` | `note`, `trang_thai`, `loai_loi`, `cay`, `patch` (base64) | `buoc`, `lap_lai` |
| `get` | `buoc` nếu cần một bước cụ thể | Tóm tắt, bước cuối, `base`, `cay`, `patch` |
| `close` | `note`, `pr`, `tu_khoa` | `so_buoc` |

Giao ticket (`open`) chỉ chạy được trực tiếp trên máy điều phối, không có trong giao thức. Mất câu trả lời rồi gửi lại cùng nội dung thì nhận lại số bước cũ.

Khóa SSH của máy trạm chỉ được chạy đúng lệnh này, đặt trong `authorized_keys`:

```text
restrict,command="node <thư mục>/journal.mjs serve --home <nơi lưu>" ssh-ed25519 ...
```

Lệnh `ssh` trong `--client` cần `BatchMode=yes`, `ConnectTimeout` và `ServerAliveInterval` để mất mạng được báo thay vì treo.

## 6. Điều bị chặn trước khi ghi

| Chặn | Nhật ký | Code |
|---|---|---|
| Khóa và token đã biết dạng (dùng lại `holdsSecret` của GĐ3), khóa riêng, khóa AWS, Slack | Có | Có |
| Chữ dạng `mật khẩu: ...`, `token=...` | Có | Không, vì trùng với mã bình thường |
| Số điện thoại Việt Nam, email | Có | Không, vì website có thông tin liên hệ công khai |
| Thiếu mục, thiếu tên bước | Có | — |
| Patch hỏng hoặc trên 10 MB | — | Có |

**Giới hạn:** ngoài các khóa thật khai báo qua `AGENT_TEAM_VENDORS`, bộ lọc dựa trên dạng chữ nên không bắt được mọi bí mật và không nhận ra tên người. Bí mật đã lên GitHub thì phải đổi khóa trước, rồi mới dọn lịch sử.

## 7. Kiểm thử

`node --test agent-team/step-journal/test/journal.test.mjs`.

| Tiêu chí của #116 | Ca kiểm |
|---|---|
| Agent mới làm tiếp từ bước kế, code giống hệt | Chuyển từ máy A sang máy B, gồm tệp mới, xóa, nhị phân, tên có dấu |
| Khác hệ điều hành | Bản sao kiểu Windows → Linux → Windows |
| Thiếu mục hoặc có bí mật thì bị chặn | 13 nội dung sai, và một nội dung bình thường phải qua |
| Mất kết nối không mất bước | Nơi lưu không gọi được; mất câu trả lời; GitHub không vào được |
| Lượt cũ bị từ chối | Lưu, đọc, kết luận bằng khóa cũ hoặc khóa của ticket khác |

Đo trên máy Windows với bản sao Microbig (294 tệp): lưu một bước khoảng 2 giây, dựng lại khoảng 1 giây.

**Chưa kiểm:** chạy trên Linux và macOS thật, qua SSH giữa hai máy, và với agent thật.

## 8. Phần B

Làm trong hệ năm bot (#119), không sửa bộ chạy GĐ3 của tg-triage hiện tại.

- [ ] Bot DEV và QA không có giới hạn thời gian làm việc. Lệnh hạ tầng vẫn có giới hạn: tải mã nguồn, cài thư viện, chạy thử model.
- [ ] Việc bị ngắt: giữ code và chạy tiếp từ bước gần nhất.
- [ ] Mỗi bước ghi thêm vai của bot. QA chỉ đọc được suy nghĩ của DEV sau khi đã kết luận.
- [ ] Agent lặp một lệnh hoặc lỗi ba lần mà không có thay đổi mới: báo Owner, không tự dừng.
- [ ] Trang quản trị hiện: đang làm, chờ trả lời, dừng, đã thoát; kèm bước và hoạt động gần nhất.

Nếu agent chạy trong hộp cát không thấy khóa nào, agent chỉ viết tệp nhật ký; chương trình ở ngoài hộp cát kiểm và lưu thay.

## Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| v1.0.0 | 2026-12-25 | Bản đầu, phần A |
| v1.0.1 | 2026-12-26 | Chuyển mã sang `agent-team/`, bỏ phụ thuộc vào tg-triage, đặt `AGENT_TEAM_VENDORS` để so với khóa thật trên máy; phần B nối vào bot DEV và QA thay cho GĐ3 |
