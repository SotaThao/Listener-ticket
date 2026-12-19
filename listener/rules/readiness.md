<!-- rule-file: readiness · version 24 · status ACTIVE · audience: code -->
# "Đủ rõ" — bảng quyết định (TG-08)

Owner 2026-11-20: "có 'merge' là đã liệt vào Chat cần bỏ qua"

<!-- #3018: Quyết định nghiệp vụ F7 đã chốt; Owner duyệt PR theo README §8. -->

Owner 2026-11-05: “Duyệt lọc trước” — nhờ review/duyệt/merge PR hoặc xem issue GitHub đã có link không phải task, bug hay feedback, không log ticket.

Owner 2026-11-06: “Có, là CHAT” — giao việc hoặc nhờ/hỏi đồng nghiệp trong team (tag `@tên`) không phải ticket.

Owner 2026-11-06: “Duyệt F3” — tin chỉ có link, không kèm chữ, là chia sẻ, không phải ticket hay câu hỏi.

Owner 2026-11-06: “Duyệt cả ba” — tin chỉ có từ xã giao (`chat_words`) là CHAT (luật `F4`); kèm bước chuẩn hóa N6 và cụm `work` chung chung trong `facts.md`.

Owner 2026-11-09 (live #118, #119 trong group DEV - NEXORA): “cập nhật thêm context đùa giỡn dựa trên bối cảnh chung trên group để tránh log ticket sai” — tin đùa giữa lúc cả nhóm đang cười không thành ticket: luật `F5` (cục bộ, tin tự có dấu cười) và hướng dẫn model đọc `read_only_context` trong `facts.md`. Owner 2026-11-09: “Duyệt F5” — duyệt luật `F5` với ngưỡng 2 tin / 2 người / 15 phút / 8 tin và danh sách dấu hiện tại, kèm các đánh đổi ghi trong Business DOCS TG-09.

Owner 2026-11-10 (live #121–#123): “Làm sửa 1 và 2” — một ảnh trần của người khác không bị model dán vào nhóm không liên quan (`image_split`), và tin Reply vào một tin đã quyết `CHAT` mà không có từ báo lỗi cũng là `CHAT` (luật `F6`, `reply_chat`).

Owner 2026-11-10 (live #125, #126): “Làm 1 và 2” — luật `F2` chỉ xét tin nguồn của `work` (không còn đòi tin nguồn của `intent` cũng có `@tên`), và luật `F6` từng mở rộng sang tin Reply vào một tin mà bot đã bỏ cuộc không tạo ticket (K2 b); Owner 2026-11-10 “Bỏ (b)”: điều kiện không khớp ngoài production (dòng `messages` không ghi `rules_hold_escalated`) và sửa lại thì nuốt bằng chứng bổ sung.

Owner 2026-11-10 (review độc lập trước deploy): “Thu hẹp F6 + N1, N4” — `F6` chỉ áp khi tin đích là `F2`, `F4`, `F5` và do người khác gửi (N1); `F2` chỉ miễn tin nguồn của `intent` không có `@tên` khi cùng người gửi với tin mang `work` (N4).

Input: dữ kiện code tính + các trường CÓ theo `facts.md`. Output: một mã trong `states.md`. **Model không thấy file này.**

Cách đọc mọi bảng ở đây:

- Đọc từ trên xuống, **dòng đầu tiên khớp mọi cột là kết quả**.
- Ô `*` = bất kỳ. Ô có một hoặc nhiều giá trị trong backtick = giá trị phải là **một trong** các giá trị đó.
- `cần CÓ tất cả`: mọi trường liệt kê phải CÓ. `cần CÓ ít nhất một`: ít nhất một trường CÓ. Ô `—` = không yêu cầu.

## Lọc lô nhiều tin

Code xét từng tin theo thứ tự `F7` → `F1` → `F3` → `F4`. Trace ghi mã đầu tiên khớp cho từng tin qua danh sách ID ở từng dòng kiểm tra. Khi mọi tin đều khớp một trong bốn luật, cả lô là `CHAT`; mã của lô là `F7` nếu có tin khớp `F7`, nếu không dùng mã của tin đầu tiên. Nếu còn tin chưa khớp, tiếp tục luồng thường, gồm kiểm tra `F6` rồi `F5` theo điều kiện riêng trên cả lô.

## Bảng: prefilter

Lọc local **trước khi gọi model** và trước bảng `decision`. Chỉ xét tin mới: không phải Reply, không command, không ảnh, không tài liệu. Khớp ⇒ `CHAT` ngay với luật `F1`, không gọi model. Với lô nhiều tin, áp dụng mục “Lọc lô nhiều tin”.

| # | Bước |
|---|---|
| P1 | Tin có ít nhất một link GitHub tới PR hoặc issue (`github.com/<owner>/<repo>/pull/<số>` hoặc `issues/<số>`), hoặc nhắc rõ tới `pr`/`prs`/`pull request` hoặc `issue #<số>` |
| P2 | Bỏ ký tự vô hình; bỏ link GitHub ở P1 (đuôi link dừng ở `,` `;`, khoảng trắng và chữ có dấu); còn link khác ⇒ không khớp; bỏ mọi `@tên`, mọi cụm chỉ gồm số hoặc `#` + số; đổi dấu câu, emoji và `_` thành khoảng trắng; chữ thường; tách theo khoảng trắng |
| P3 | Mọi từ còn lại thuộc bảng `prefilter_words`, và có ít nhất một từ loại `việc` |
| P4 | Khớp P1–P3 ⇒ `CHAT` (luật `F1`); báo lỗi sản phẩm hay có chữ ngoài bảng ⇒ không khớp |

## Bảng: prefilter_words

`việc` = việc được nhờ (phải có ít nhất một). `đệm` = xưng hô, xã giao, tên gọi PR/issue.

| Loại | Từ |
|---|---|
| `việc` | `review` |
| `việc` | `rv` |
| `việc` | `duyệt` |
| `việc` | `approve` |
| `việc` | `approved` |
| `việc` | `merge` |
| `việc` | `merged` |
| `việc` | `xem` |
| `việc` | `coi` |
| `việc` | `check` |
| `việc` | `resolve` |
| `việc` | `conflict` |
| `việc` | `rebase` |
| `việc` | `comment` |
| `việc` | `reviewing` |
| `việc` | `reviewed` |
| `việc` | `lgtm` |
| `việc` | `golive` |
| `việc` | `xử` |
| `đệm` | `a` |
| `đệm` | `e` |
| `đệm` | `anh` |
| `đệm` | `em` |
| `đệm` | `chị` |
| `đệm` | `bạn` |
| `đệm` | `mình` |
| `đệm` | `team` |
| `đệm` | `sếp` |
| `đệm` | `ad` |
| `đệm` | `mọi` |
| `đệm` | `người` |
| `đệm` | `mn` |
| `đệm` | `giúp` |
| `đệm` | `giùm` |
| `đệm` | `dùm` |
| `đệm` | `hộ` |
| `đệm` | `nhờ` |
| `đệm` | `cho` |
| `đệm` | `với` |
| `đệm` | `nha` |
| `đệm` | `nhé` |
| `đệm` | `nhe` |
| `đệm` | `nhá` |
| `đệm` | `ạ` |
| `đệm` | `ơi` |
| `đệm` | `đi` |
| `đệm` | `này` |
| `đệm` | `cái` |
| `đệm` | `đây` |
| `đệm` | `lại` |
| `đệm` | `rồi` |
| `đệm` | `đã` |
| `đệm` | `xong` |
| `đệm` | `mấy` |
| `đệm` | `các` |
| `đệm` | `của` |
| `đệm` | `vào` |
| `đệm` | `lên` |
| `đệm` | `mới` |
| `đệm` | `tạo` |
| `đệm` | `mở` |
| `đệm` | `gửi` |
| `đệm` | `đẩy` |
| `đệm` | `push` |
| `đệm` | `commit` |
| `đệm` | `branch` |
| `đệm` | `staging` |
| `đệm` | `dev` |
| `đệm` | `main` |
| `đệm` | `be` |
| `đệm` | `fe` |
| `đệm` | `copilot` |
| `đệm` | `con` |
| `đệm` | `ticket` |
| `đệm` | `link` |
| `đệm` | `pr` |
| `đệm` | `prs` |
| `đệm` | `pull` |
| `đệm` | `request` |
| `đệm` | `issue` |
| `đệm` | `issues` |
| `đệm` | `please` |
| `đệm` | `pls` |
| `đệm` | `ok` |
| `đệm` | `oke` |
| `đệm` | `thanks` |
| `đệm` | `thank` |
| `đệm` | `tks` |
| `đệm` | `cảm` |
| `đệm` | `ơn` |
| `đệm` | `nho` |
| `đệm` | `giup` |
| `đệm` | `gium` |
| `đệm` | `dum` |
| `đệm` | `ho` |
| `đệm` | `voi` |
| `đệm` | `nay` |
| `đệm` | `cai` |
| `đệm` | `day` |
| `đệm` | `roi` |
| `đệm` | `da` |
| `đệm` | `lai` |

## Bảng: merge_word

Lọc local **trước khi gọi model**, cùng phạm vi với bảng `prefilter`. Áp dụng cả khi tin có từ báo lỗi.

| # | Bước |
|---|---|
| M1 | Tin mới: không phải Reply, không command, không ảnh, không tài liệu |
| M2 | Chuẩn hóa như P2: bỏ ký tự vô hình, mọi link và `@tên`, đổi dấu câu và emoji thành khoảng trắng, chuyển chữ thường và tách từ. Tìm ít nhất một từ `merge`, `merged`, `merging` hoặc `mergeable` |
| M3 | Khớp M1–M2 ⇒ `CHAT` (luật `F7`), không gọi model, không ticket, không hỏi |

## Bảng: link_only

Lọc local **trước khi gọi model**, cùng phạm vi với bảng `prefilter`. Khớp ⇒ `CHAT` ngay với luật `F3`, không gọi model, không ticket, không hỏi. Với lô nhiều tin, áp dụng mục “Lọc lô nhiều tin”.

| # | Bước |
|---|---|
| W1 | Tin mới: không phải Reply, không forward, không command, người gửi không đính kèm ảnh hay tài liệu (ảnh/tệp xem trước mà Telegram tự tạo cho link không tính là đính kèm) |
| W2 | Tin có ít nhất một link: bắt đầu bằng `http://`, `https://` hoặc `www.`; đuôi link dừng ở `,` `;`, khoảng trắng và chữ có dấu (chữ dính sau link như "…/checkout,lỗi" vẫn là chữ) |
| W3 | Bỏ ký tự vô hình và mọi link ở W2; phần còn lại không có chữ cái hay chữ số nào (chỉ dấu câu, ký hiệu, emoji hoặc khoảng trắng) |
| W4 | Khớp W1–W3 ⇒ `CHAT` (luật `F3`); có thêm bất kỳ chữ nào (vd "lỗi", "check", "xem") ⇒ không khớp, đi tiếp như cũ |

## Bảng: chat_only

Lọc local **trước khi gọi model**, cùng phạm vi với bảng `link_only`. Khớp ⇒ `CHAT` ngay với luật `F4`, không gọi model, không ticket, không hỏi. Với lô nhiều tin, áp dụng mục “Lọc lô nhiều tin”.

| # | Bước |
|---|---|
| C1 | Tin mới: không phải Reply, không forward, không command, người gửi không đính kèm ảnh hay tài liệu, có chữ (không rỗng) |
| C2 | Bỏ ký tự vô hình; bỏ mọi `@tên`; đổi dấu câu, emoji, ký hiệu và `_` thành khoảng trắng; chữ thường; tách theo khoảng trắng |
| C3 | Tin không có dấu `?` (câu hỏi như "xong rồi à anh?" đi tiếp như cũ); mọi từ còn lại thuộc bảng `chat_words`, hoặc không còn từ nào (tin chỉ có emoji/dấu câu); một chữ số hay từ ngoài bảng ⇒ không khớp |
| C4 | Khớp C1–C3 ⇒ `CHAT` (luật `F4`); `không`, `được`, `chưa`, `lỗi` không có trong bảng nên "vẫn không được" đi tiếp như cũ |

## Bảng: chat_words

Từ xã giao (Owner duyệt 2026-11-06). Thêm từ: một dòng mới, đúng nhóm, chữ thường, chỉ chữ cái. Không thêm từ phủ định hay từ mô tả lỗi.

| Nhóm | Từ |
|---|---|
| `đồng ý` | `ok` |
| `đồng ý` | `oke` |
| `đồng ý` | `okie` |
| `đồng ý` | `oki` |
| `đồng ý` | `okay` |
| `đồng ý` | `dạ` |
| `đồng ý` | `vâng` |
| `đồng ý` | `ừ` |
| `đồng ý` | `ừm` |
| `đồng ý` | `uh` |
| `đồng ý` | `ờ` |
| `đồng ý` | `yes` |
| `đồng ý` | `yep` |
| `đồng ý` | `đúng` |
| `đồng ý` | `chuẩn` |
| `đồng ý` | `okela` |
| `đồng ý` | `okok` |
| `đồng ý` | `uhm` |
| `đồng ý` | `uk` |
| `đồng ý` | `ukie` |
| `đồng ý` | `noted` |
| `đồng ý` | `done` |
| `đồng ý` | `rõ` |
| `cảm ơn` | `cảm` |
| `cảm ơn` | `cám` |
| `cảm ơn` | `ơn` |
| `cảm ơn` | `thanks` |
| `cảm ơn` | `thank` |
| `cảm ơn` | `thx` |
| `cảm ơn` | `tks` |
| `cảm ơn` | `tk` |
| `cảm ơn` | `ty` |
| `cảm ơn` | `cam` |
| `cảm ơn` | `on` |
| `xong` | `rồi` |
| `xong` | `xong` |
| `xong` | `ổn` |
| `xong` | `tốt` |
| `xong` | `good` |
| `xong` | `nice` |
| `xong` | `golive` |
| `xong` | `ready` |
| `xong` | `merged` |
| `xong` | `lgtm` |
| `xong` | `deployed` |
| `cười` | `haha` |
| `cười` | `hihi` |
| `cười` | `hehe` |
| `cười` | `kk` |
| `cười` | `kkk` |
| `cười` | `lol` |
| `cười` | `hahaha` |
| `cười` | `hihihi` |
| `cười` | `hehehe` |
| `cười` | `kkkk` |
| `cười` | `lmao` |
| `cười` | `ahaha` |
| `đệm` | `a` |
| `đệm` | `e` |
| `đệm` | `anh` |
| `đệm` | `em` |
| `đệm` | `chị` |
| `đệm` | `mình` |
| `đệm` | `bạn` |
| `đệm` | `team` |
| `đệm` | `mọi` |
| `đệm` | `người` |
| `đệm` | `mn` |
| `đệm` | `sếp` |
| `đệm` | `ad` |
| `đệm` | `ạ` |
| `đệm` | `nha` |
| `đệm` | `nhé` |
| `đệm` | `nhe` |
| `đệm` | `nhá` |
| `đệm` | `à` |
| `đệm` | `á` |
| `đệm` | `ơi` |
| `đệm` | `luôn` |
| `đệm` | `nhiều` |
| `đệm` | `lắm` |
| `đệm` | `nè` |
| `đệm` | `zô` |
| `đệm` | `vô` |
| `đệm` | `đi` |
| `đệm` | `r` |
| `đệm` | `roi` |
| `đệm` | `rùi` |
| `đệm` | `nữa` |
| `đệm` | `vậy` |
| `đệm` | `nhỉ` |
| `đệm` | `nghen` |
| `đệm` | `nghe` |
| `đệm` | `hen` |
| `đệm` | `ha` |
| `đệm` | `há` |
| `đệm` | `cả` |
| `đệm` | `nhà` |
| `đệm` | `bro` |
| `đệm` | `boss` |

## Bảng: banter_only

Lọc local **trước khi gọi model**, cùng phạm vi với bảng `chat_only`. Khớp ⇒ `CHAT` ngay với luật `F5`. Xét sau các luật lọc nội dung và `reply_chat` (F6). Với nhóm nhiều tin, F5 yêu cầu **mọi** tin đều khớp F5. Bối cảnh lấy từ các tin đã lưu của chính group đó; không có bối cảnh (tin đầu tiên, bot mới chạy) ⇒ không khớp.

| # | Bước |
|---|---|
| B1 | Tin mới: không phải Reply, không forward, không command, người gửi không đính kèm ảnh hay tài liệu, không tag bot, có chữ |
| B2 | Bỏ ký tự vô hình và mọi `@tên`; chữ thường. Tin phải có ít nhất một dấu cười: một dấu loại `emoji` trong bảng `banter_signals` xuất hiện trong tin, hoặc một từ thuộc nhóm `cười` của bảng `chat_words`; và không có từ nào loại `vấn đề` của bảng `banter_signals` |
| B3 | Bối cảnh: tối đa 8 tin ngay trước tin đầu tiên đang xét trong cùng group, gửi trong 15 phút trước tin đó. Một tin bối cảnh là "đang đùa" khi thỏa trọn B2 (có dấu cười và không có từ loại `vấn đề`; tin cười về sự cố không tính) và người gửi biết được |
| B4 | Bối cảnh đang đùa khi có ít nhất 2 tin "đang đùa" do ít nhất 2 người gửi khác nhau |
| B5 | Khớp B1–B4 ⇒ `CHAT` (luật `F5`), không gọi model, không ticket, không hỏi; thiếu một điều kiện ⇒ đi tiếp như cũ. Tin không có dấu cười (vd "Thiếu tính năng fake mắt xem rồi") không bao giờ khớp ở đây: model đọc `read_only_context` theo hướng dẫn trong `facts.md` |

## Bảng: banter_signals

Dấu hiệu cho `banter_only` (Owner 2026-11-09). Loại `emoji`: khớp nếu chuỗi này xuất hiện trong tin. Loại `vấn đề`: từ chữ thường; có một từ này trong tin thì tin không bao giờ bị F5 chặn (báo lỗi thật vẫn tới model). Không thêm từ tả tính năng (thiếu, thêm, cần) vào loại `vấn đề`.

| Loại | Dấu |
|---|---|
| `emoji` | `😂` |
| `emoji` | `🤣` |
| `emoji` | `😆` |
| `emoji` | `😁` |
| `emoji` | `😄` |
| `emoji` | `😜` |
| `emoji` | `😝` |
| `emoji` | `🤪` |
| `emoji` | `😹` |
| `emoji` | `=))` |
| `emoji` | `:))` |
| `vấn đề` | `lỗi` |
| `vấn đề` | `bug` |
| `vấn đề` | `crash` |
| `vấn đề` | `treo` |
| `vấn đề` | `đơ` |
| `vấn đề` | `sập` |
| `vấn đề` | `hỏng` |
| `vấn đề` | `không` |
| `vấn đề` | `ko` |
| `vấn đề` | `chưa` |
| `vấn đề` | `chậm` |
| `vấn đề` | `sai` |
| `vấn đề` | `fix` |
| `vấn đề` | `sửa` |
| `vấn đề` | `kẹt` |
| `vấn đề` | `văng` |
| `vấn đề` | `k` |
| `vấn đề` | `hông` |
| `vấn đề` | `hong` |
| `vấn đề` | `khong` |
| `vấn đề` | `loi` |
| `vấn đề` | `chua` |
| `vấn đề` | `cham` |
| `vấn đề` | `mất` |
| `vấn đề` | `trừ` |
| `vấn đề` | `tiền` |
| `vấn đề` | `ví` |
| `vấn đề` | `nạp` |
| `vấn đề` | `rút` |
| `vấn đề` | `đơn` |
| `vấn đề` | `dư` |
| `vấn đề` | `âm` |
| `vấn đề` | `thanh` |
| `vấn đề` | `toán` |
| `vấn đề` | `trắng` |
| `vấn đề` | `lag` |
| `vấn đề` | `error` |
| `vấn đề` | `fail` |
| `vấn đề` | `failed` |
| `vấn đề` | `timeout` |
| `vấn đề` | `die` |
| `vấn đề` | `thất` |
| `vấn đề` | `bại` |
| `vấn đề` | `500` |
| `vấn đề` | `404` |
| `vấn đề` | `đứng` |

## Bảng: reply_chat

Lọc local, cùng phạm vi với các lọc trước model. Khớp ⇒ `CHAT` ngay với luật `F6`. Xét sau `chat_only` (F4), trước `banter_only` (F5). Lý do (live #121): tin 6508 "lát họp xong nói qua v3 này nha anh Mến" Reply vào tin 6506 đã là `CHAT` (F2) nhưng vẫn ra ticket vì bản thân nó không có `@tên`.

| # | Bước |
|---|---|
| K1 | Tin Reply (có `reply_to_id`), không forward, không command, người gửi không đính kèm ảnh hay tài liệu, không tag bot, có chữ |
| K2 | Tin đích đã lưu trong cùng group, do một người khác gửi (cả hai người gửi đều biết), không forward và được bot lưu `CHAT`. Chấp nhận (a) lý do `F2` khi chính tin đích có `@tên`, hoặc `F4`, `F5`; (b) lý do `F1` khi chính tin đích không Reply, không command hay đính kèm, khớp bộ lọc F1 và có link GitHub tới PR. Với (b), toàn bộ tin Reply sau khi chuẩn NFC, bỏ ký tự vô hình, xén khoảng trắng đầu cuối và đổi chữ thường phải gồm câu xác nhận `merge rồi`, `đã merge`, `đã merge rồi` hoặc `merged`. Có thể có một từ xưng hô ở đầu (`a`, `anh`, `e`, `em`, `chị`, `mình`), một từ đệm ở cuối (`nha`, `nhé`, `nhe`, `nhá`, `ạ`) và một dấu `.` hoặc `!` ở cuối. Giữa các từ dùng dấu cách hoặc tab. Các lý do khác và đích chưa quyết, đã tạo ticket, đang chờ bổ sung hoặc không tìm thấy đều nằm ngoài phạm vi |
| K3 | Tin không có từ nào loại `vấn đề` của bảng `banter_signals` (bỏ `@tên`, chữ thường, tách từ như B2) |
| K4 | Khớp K1–K3 ⇒ `CHAT` (luật `F6`), không ticket, không hỏi; tin đơn không gọi model. Nhóm nhiều tin chỉ thành `CHAT` khi mọi tin khớp. Reply vào tin đã tạo ticket không thuộc luật này (R5, R6); Reply vào câu hỏi của bot ở group xử lý không đi qua đây |

## Bảng: parent_pull

| # | Bước |
|---|---|
| J1 | Chỉ áp dụng khi `authority = "decide"`. `propose` không kéo và giữ nguyên luồng gốc. Xét trước F6 với Reply không forward, không lệnh, khi lô chưa khớp F7, F1, F3, F4 hoặc F5. Reply có link GitHub PR/issue theo P1 (kể cả có chữ khác) hoặc tự khớp F7/F3 không kích hoạt kéo, kể cả có đính kèm. |
| J2 | Tin cha đã lưu trong cùng nhóm, còn `CHAT/F2`, không forward, chưa gắn ticket hoặc case, không thuộc chủ đề `OPEN` và được gửi trong vòng 24 giờ trước tin Reply. |
| J3 | Kiểm tra trực tiếp nội dung từng ứng viên theo F7, F1, F3 và F4, kể cả tin đang lưu F2, là Reply hoặc có đính kèm. Tin cha tự khớp bộ lọc thì không kéo gì cho Reply đó. Nếu có đúng một chủ đề đã đóng chứa tin cha và quyết định cuối `CHAT/F2`, xét thêm các tin còn đủ điều kiện do cùng người gửi với tin cha. Nếu không, chỉ xét tin cha. Không lần tiếp Reply. Nếu lô vượt giới hạn số tin, giữ lô gốc. |
| J4 | Đưa tin kéo vào nguồn trước khi chuẩn bị ảnh và gọi model. `batch_context.parent_pull` ánh xạ ID Reply đến các ID tin kéo. Giữ tin đích của các Reply gốc không giới hạn tuổi. Chỉ áp giới hạn 24 giờ với ngữ cảnh bổ sung giữa cha và Reply. Nếu không giữ được `group_mood` hoặc tin đích Reply gốc trong giới hạn byte, chạy lại lô gốc. Không thêm `mood_examples`. «Tin kéo là yêu cầu gốc, chỉ để hiểu ngữ cảnh. Chỉ ra READY khi các tin Reply mới chốt việc cần làm hoặc cách làm (vd người giao: "sửa cho đồng bộ đi Mai cùng ý nghĩa"). Lời nhận việc, hứa làm, báo đã xong, hỏi lại hoặc nhờ review PR của người được giao KHÔNG biến tin kéo thành việc mới — khi đó giữ CHAT/F2. Trợ lý quyết cuối.» |
| J5 | Chỉ nhận tin kéo cùng nhóm với tin Reply đã kéo nó khi nhóm ra `READY` và tạo được ticket. Dùng ID nhỏ nhất trong `source_keys` của nhóm (không gồm tin kéo) làm khóa chủ đề, marker và đích reaction. Khi chuyển sang `propose`, bỏ checkpoint kéo chưa thực thi và chạy lại tin gốc chưa xử lý, không phát lại tác động đã hoàn tất hoặc chưa rõ kết quả. Lỗi kích thước, thiếu ID hoặc tách sai nhóm thì lưu quyết định xử lý lại lô gốc, kể cả khi lần chạy lại bị giữ chờ. Nếu trợ lý không nhận lô có Reply vốn khớp F6, xử lý lại lô gốc trước khi ghi giữ chờ hoặc báo leo thang. Nếu đã đặt chỗ gọi GitHub mà chưa biết kết quả, giữ tin kéo bằng dấu riêng để không kéo lại. Bot chỉ tự trả về `CHAT/F2` khi chưa đặt chỗ gọi GitHub. |
| J6 | Nếu nhóm không ra `READY`, tin được xét kéo giữ `CHAT/F2` và Reply vốn khớp F6 ở chế độ `decide` đi theo F6 như trước. Giao việc thuần (không ai Reply rồi chốt thành việc) vẫn là `CHAT/F2`. Phân nhóm các tin vốn cùng lô vẫn theo quyết định thông thường. |

## Bảng: image_split

Chỉnh phân nhóm sau model, không đổi bảng `decision`. Lý do (live #121): ảnh chụp lỗi timeout của Ngọc bị model dán vào tin trả lời về v3 của Mai Vo, hai tin không có Reply nối và khác người gửi.

| # | Bước |
|---|---|
| S1 | Xét sau khi model chia nhóm, trước bảng `decision`. "Ảnh trần" là tin có ảnh, không có tài liệu và không có chữ nào (sau khi bỏ ký tự vô hình và khoảng trắng) |
| S2 | Một ảnh trần X bị tách khỏi nhóm G thành một nhóm riêng khi G còn tin khác và X không có tin cùng người gửi trong G (người gửi không biết thì không tính là cùng) và không có Reply nối X với tin nào trong G (X Reply vào tin đó hoặc tin đó Reply vào X) |
| S3 | Trường dữ kiện của nhóm G có `source_ids` chứa X bị bỏ (thành không CÓ); X bị bỏ khỏi `media_ids`. Nhóm riêng của X không có dữ kiện nên ra `MEDIA_ONLY` theo R3. Nhóm có `task` hay `lifecycle`, hoặc lô đang có phân tích chỉ đọc, thì không tách |
| S4 | Ảnh trần có tin cùng người gửi trong nhóm, hoặc có Reply nối, giữ nguyên nhóm model chia: một người gửi ảnh rồi viết chữ ngay sau đó là chuyện thường. Không chia ra ngoài trường hợp S2 |

## Bảng: team_request

Xét **sau model**, sau bảng `intent_resolve`, **trước** bảng `decision`. Chỉ dựa vào dữ kiện code tính và `intent`; model không biết luật này. Khớp ⇒ `CHAT` với luật `F2`: không ticket, không hỏi. Không khớp ⇒ đi tiếp bảng `decision` như cũ.

Trong `decide`, nếu có `batch_context.parent_pull`, áp dụng J4. «Tin kéo là yêu cầu gốc, chỉ để hiểu ngữ cảnh. Chỉ ra READY khi các tin Reply mới chốt việc cần làm hoặc cách làm (vd người giao: "sửa cho đồng bộ đi Mai cùng ý nghĩa"). Lời nhận việc, hứa làm, báo đã xong, hỏi lại hoặc nhờ review PR của người được giao KHÔNG biến tin kéo thành việc mới — khi đó giữ CHAT/F2. Trợ lý quyết cuối.»

| # | Bước |
|---|---|
| T1 | Chủ đề mới: không có command, `extraction_ok` = `true`, `reply_target` = `none`; không phải tin nối vào chủ đề đang chờ trả lời câu hỏi của bot, không phải bước kiểm lại ticket liên quan (recurrence) |
| T2 | `intent` sau bảng `intent_resolve` là `task` (gồm `question` có `work` ở I1) |
| T3 | **Mọi** tin model lấy làm nguồn cho `work` (không có `work` thì cho `intent`; tin nguồn của `intent` không có `@tên` vẫn được miễn nếu cùng người gửi, biết được, với một tin nguồn của `work`, tức lời nối tiếp của chính người đó (tin forward là lời người khác nên không tính); khác người gửi thì vẫn phải có `@tên`) đều là tin **không forward** có `@tên` Telegram: `@` + chữ cái Latin + 4–31 chữ cái Latin, số hoặc `_`; không dính sau chữ, số, `@` hay `.` (email không tính). Trước khi tìm: bỏ ký tự vô hình, bỏ đoạn trong backtick, bỏ mọi cụm không khoảng trắng có `/` (link như `tiktok.com/@shop`, gói như `@org/pkg`) |
| T4 | Không tin nào của chủ đề tag tài khoản bot (cờ `mentioned` của Telegram) |
| T5 | Khớp T1–T4 ⇒ `CHAT` (luật `F2`). `bug`, `feedback`, lệnh `/task` và tin có tag bot vẫn đi bảng `decision` |

## Bảng: intent_resolve

Tính `intent` dùng cho bảng `decision` (Owner chốt 2026-10-29: command quyết trước model).

| # | command | intent (model) | cần CÓ | intent dùng |
|---|---|---|---|---|
| I1 | `∅` | `question` | `work` | `task` |
| I2 | `∅` | * | — | `=model` |
| I3 | * | * | — | `=command` |

`=model`: lấy `intent` model trả (ngoài danh sách ⇒ `unknown`). `=command`: tra `facts.md` · `command_intent`.

## Bảng: decision

| # | command | command_payload | text | media | extraction_ok | reply_target | intent | cần CÓ tất cả | cần CÓ ít nhất một | Kết quả | Ghi chú |
|---|---|---|---|---|---|---|---|---|---|---|---|
| R1 | `/question` | * | * | * | * | * | * | — | — | `CHAT` | TG-09 |
| R2 | * | `empty` | * | * | * | * | * | — | — | `CHAT` | Command không nội dung là noise (TG-04) |
| R3 | `∅` | * | `không` | `có` | * | `none` | * | — | — | `MEDIA_ONLY` | Ảnh không chữ: im lặng, giữ pending (TG-15). Không cần model |
| R4 | * | * | * | * | `false` | * | * | — | — | `HOLD` | Lỗi của bot, không hỏi người gửi |
| R5 | * | * | * | * | * | `ticket_open` | `chat` | — | — | `CHAT` | "Cảm ơn", "dạ" vào ticket: bỏ qua |
| R6 | * | * | * | * | * | `ticket_open` | * | — | — | `APPEND` | Luôn bổ sung, không xét R9–R11 (Owner chốt 2026-10-29) |
| R7 | * | * | * | * | * | * | `chat` | — | — | `CHAT` | |
| R8 | * | * | * | * | * | * | `question` | — | — | `CHAT` | Câu hỏi không kèm việc (có việc đã thành `task` ở I1) |
| R9 | * | * | * | * | * | * | `bug` | `object` `observed` | — | `READY` | Thiếu `expected` ⇒ mặc định "hoạt động đúng như trước", không hỏi |
| R10 | * | * | * | * | * | * | `task` | `object` `work` | — | `READY` | Redesign panel/mode đã nhận diện là `READY` |
| R11 | * | * | * | * | * | * | `feedback` | — | `problem` `proposal` | `READY` | |
| R12 | * | * | * | * | * | * | `bug` `task` `feedback` | — | — | `NEED_INFO` | Hỏi trường thiếu theo `questions.md` · `ask_order` |
| R13 | * | * | * | * | * | * | * | — | — | `NEED_INFO` | Gồm `unknown`: câu mặc định `questions.md` · `fallback` |

## Bảng: never_blocks

Thiếu những thứ dưới đây **không bao giờ** làm mất `READY`. Có thì ghi vào ticket; thiếu thì liệt kê ở mục "Cần làm rõ" của ticket, không hỏi.

| Thứ không chặn |
|---|
| thiết bị, trình duyệt, bản build |
| log, mã lỗi chi tiết |
| bước tái hiện |
| tài khoản thử |
| deadline, người phụ trách, thứ tự ưu tiên |
| bản thiết kế/layout tương lai (task redesign) |
| `expected` |
| ảnh model chưa xem (`media_unseen` > 0) |
| điểm `confidence` của model |

## Bảng: unseen_media

Owner chốt D7 = A (2026-10-29).

| # | Quy tắc |
|---|---|
| U1 | `media_unseen` không tham gia bảng `decision`; kết quả chỉ dựa trên trường CÓ từ chữ và ảnh đã xem |
| U2 | Ticket `READY`/`APPEND` đính **mọi** ảnh của chủ đề (kể cả ảnh model chưa xem) và ghi "model chưa xem N ảnh" |
| U3 | Giá trị chỉ đọc được từ ảnh chưa xem không tồn tại (V4), nên không thể làm trường thành CÓ |

## Bảng: confidence

Owner chốt = A (2026-10-29).

| # | Quy tắc |
|---|---|
| C1 | Điểm `confidence` của model **không** tham gia quyết định |
| C2 | Bot vẫn ghi `confidence` vào nhật ký quyết định để theo dõi chất lượng model |
