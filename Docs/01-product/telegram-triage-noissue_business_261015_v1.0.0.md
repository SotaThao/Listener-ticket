# Telegram triage — nguồn quy tắc nghiệp vụ duy nhất

**Version**: v1.18.116 · **Updated**: 2026-12-29 (Asia/Saigon) · **Owner/state lineage**: AlexChu · **Executor**: Codex / Gemini (owner AlexChu)

**Status**: Nguồn nghiệp vụ của code THINKING trong PR #43 theo yêu cầu user. Bản chuẩn hóa trước đó đối chiếu THINKPAD với baseline `9746ef2`; implementation mới thêm controller, journal SQLite và prompt gọn. Kết quả review/test/installed/deploy do controller báo bằng evidence riêng, không suy từ hash tài liệu. Không replay các tin cũ. Chỉ tạo ticket thật trong kiểm thử khi user đã yêu cầu rõ, như luồng đọc hai file và tạo ticket; không tự tạo việc giả.

## Quyền và cách sử dụng

User yêu cầu tài liệu này và sau đó yêu cầu triển khai THINKING. Nguồn này là nơi duy nhất định nghĩa nghiệp vụ Telegram triage; README là hướng dẫn vận hành, tài liệu Fleet cũ giữ lịch sử/đề xuất. Code và prompt là implementation/projection, **runtime không load Markdown này**. Nếu code/hash thay đổi, cần review và đồng bộ nguồn; hash không chứng minh semantics. Các mục pilot/metric tương lai ở nghiên cứu vẫn là đề xuất. Không có issue riêng (`noissue`), không giả lập approval Master Draft.

## Related Documents

- [THINKING: nghiên cứu và implementation](../02-engineering/telegram-triage-noissue_thinking-research_261015_v1.0.0.md)
- [QA acceptance](../03-qa/telegram-triage-noissue_qa_261015_v1.0.0.md)
- [QA P3 — tái hiện bằng source code Nexora](../03-qa/code-repro-noissue_qa_261205_v1.0.0.md)
- [Hướng dẫn listener](../../listener/README.md)
- [Hướng dẫn agent tiếp nhận](../../listener/AGENTS.md)
- [Overview và bàn giao](../00-master/telegram-triage-noissue_overview_261027_v1.0.0.md)
- [Rulebook — rule chi tiết MUST/MUST NOT](telegram-triage-noissue_rulebook_261027_v1.0.0.md)
- [Template log ticket](../templates/github-ticket/README.md)
- [Quy tắc quyết định dạng markdown (6 core + 2 extension ACTIVE; chưa có live GO) — quy tắc nạp rules vào bot và model](../../listener/rules/README.md)
- [Kế hoạch GĐ2](../02-engineering/code-repro-runtime/plan.md) · [PR #77](https://github.com/SotaThao/Listener-ticket/pull/77)
- [PR #43](https://github.com/PersonalProjectJob/telegram-agent/pull/43)

## Business DOCS — Harness phân loại hội thoại và vòng đời ticket

### Persona

Người gửi yêu cầu trong group Telegram là người dùng chính: họ trao đổi tự nhiên, forward tin, gửi ảnh trước hoặc sau caption và reply vào bất kỳ tin cũ nào. Họ không cần biết ticket ID, tag bot hay cú pháp lệnh. Team xử lý và Owner cần ticket có phạm vi, bằng chứng và lịch sử đúng. Operator là người dùng phụ: cần lần từ một tin Telegram hoặc issue về nguồn, quyết định và side effect để debug an toàn.

### Scenario

Hiện trạng: gom theo thời gian/sender có thể trộn nhiều yêu cầu; phân tích ảnh tách caption mất ý nghĩa “bảng này”; câu trả lời ngắn mất câu hỏi trước; reply thông báo dễ nối nhầm ticket. Kết quả là ticket thiếu thông tin đã có, hỏi lặp hoặc tạo trùng.

Trạng thái mong muốn: Harness AlexChu giữ mạch chủ đề và nguồn bằng chứng qua nhiều lượt, đề xuất quyết định rồi kiểm quyền/phạm vi trước khi ghi. Người dùng thấy link ticket tương ứng hoặc câu hỏi cụ thể ngay tại tin đang trao đổi. Giá trị nghiệp vụ là giảm thao tác nhập lại, bảo toàn bằng chứng và giúp team nhận đúng công việc. Đây là mục tiêu; chưa có số liệu chứng minh mức giảm thời gian hay độ chính xác.

### Audit

Nguyên nhân đã quan sát gồm ranh giới case dựa thời gian, thiếu context chung của ảnh/caption, thiếu ánh xạ bền vững từ reply/notice tới phạm vi ticket, giả thuyết model bị coi như sự thật và packet vượt ngân sách khi lặp dữ liệu. Thêm prompt suy luận đơn thuần không giải quyết hết: cần bộ nhớ, kiểm nguồn, phân quyền hành động, reservation và kiểm kết quả. Transcript/pixel/forward chỉ là bằng chứng, không phải lệnh thay đổi quy tắc của Harness.

### Solution và phạm vi

Harness xử lý một vòng nghiệp vụ: lưu tin → tìm context cùng chat → phân biệt chủ đề → kiểm thông tin đủ nhận diện công việc → chọn tạo/bổ sung/hỏi/chat → kiểm ticket lifecycle và quyền → thực hiện → lưu kết quả → reply đúng nguồn. Một chủ đề có thể trải qua nhiều người/nhiều lượt; một người có thể trao đổi nhiều chủ đề xen kẽ. Tuổi tin và cùng người gửi không quyết định membership.

Trong phạm vi: untagged intake, nhiều chủ đề, ảnh/caption/reply theo gói, hỏi làm rõ, bổ sung ticket mở/đóng, lỗi tái diễn có liên quan, sửa binding/partition, template chuẩn và truy vết. Ngoài phạm vi hiện tại: tự giải quyết bug, tự đóng/mở lại issue, tìm kiếm ngữ nghĩa không giới hạn toàn lịch sử, dashboard debug mới hoặc tự thay đổi quyền/provider consent.

### Nhịp hội thoại và tin đến muộn — chốt 2026-10-16

Telegram là hội thoại nhiều tin, không phải một lượt nhập yêu cầu hoàn chỉnh. Live autonomous worker lưu tin ngay nhưng đợi mặc định **60 giây yên lặng sau tin cuối**, tối đa **120 giây từ đầu đợt gom**, rồi mới phân loại và gửi phản hồi. Tin mới cùng chat kéo dài thời điểm gom đến trần 120 giây; group khác có deadline riêng và event loop vẫn nhận tin. Trần này giới hạn gom context, không phải SLA hoàn tất model/GitHub/upload. Cấu hình cho phép 30 ≤ quiet ≤ max ≤ 120 giây. Việc xử lý model được tuần tự nên lúc bận có thể phản hồi trễ hơn trần gom.

Một đợt gom có thể chứa nhiều chủ đề. Nhiều pending case độc lập do lỗi kỹ thuật trước đây không tự được nhập lại thành một topic chỉ vì cùng lỗi; cần source/reply và quyết định ngữ nghĩa đủ chứng minh phạm vi. Quyền CONTINUE hiện chọn một candidate, không có API tự gộp nhiều pending root cũ. Harness vẫn chia theo nội dung và nguồn/reply; không biến mọi tin trong cùng cửa sổ gom thành một ticket. Ảnh/caption/tin nối tiếp cùng yêu cầu được phân tích chung; tin đến sau khi batch đã chốt thuộc lượt sau, không bị worker đang chạy lấy lẫn vào packet trước. Shutdown/cancel giữ queued bền vững để phục hồi; không ép xử lý sớm để xả queue. Công cụ gọi Pipeline trực tiếp không tự chờ; pacing nằm ở transport Telegram.

**Sau khi chốt lô, bot vẫn tra ngữ cảnh đã lưu.** Mỗi tin/lệnh/ảnh mới phải đối chiếu pending topic, ticket, reply chain, binding và câu hỏi đã gửi trước quyết định. Reply tin/notice cũ tra durable provenance không phụ thuộc tuổi tin. Bổ sung rõ cùng phạm vi nối vào yêu cầu cũ; đủ thông tin thì tạo/bổ sung ticket tương ứng. Chưa rõ chỉ hỏi đúng phần mới còn thiếu. Host chặn câu hỏi trùng đã chuẩn hóa trong cùng pending topic qua restart; model đọc câu hỏi/outcome trước đó để tránh diễn đạt lại vô ích. Câu hỏi mới hoặc chủ đề khác vẫn được phản hồi. Chống paraphrase hoàn toàn bằng bộ so sánh ngữ nghĩa độc lập chưa được triển khai.

Ví dụ: “Login đúng pass mà không login được” rồi bổ sung ảnh màn hình Sign in có lỗi “Invalid username or password” phải giữ chung context login, ghi nhận hành vi bị từ chối; không suy rằng đã xác minh mật khẩu hoặc nguyên nhân lỗi. Câu “Sao tính tiền” xen giữa cần suy luận riêng, không tự gộp vào login chỉ vì cùng tác giả/thời gian. Không hỏi lại đối tượng/hành vi đã có trong ảnh/caption. Ảnh ví dụ có thông tin đăng nhập thật không được dùng làm fixture hoặc gửi cloud để test; dùng dữ liệu giả.

Khi provider/schema/packet thất bại, mỗi batch mới có tối đa một thông báo kỹ thuật tại `host_batch_notice_anchor` bền vững do host chọn. Chu kỳ lỗi theo chat còn mở không được chặn phản hồi của batch mới; `autonomous_outages` vẫn chỉ là telemetry, không phải quan hệ topic hay quyền nhập lại các pending case. Cùng anchor gặp duplicate/restart hoặc reserved/failed/unknown delivery không tự gửi lại. Trong batch, giữ riêng kế toán từng nguồn/case chưa phân loại, không giả lập một topic chung và không hỏi riêng từng ảnh/tin. Thông báo kỹ thuật chỉ xác nhận đã lưu tin và chưa tạo được ticket vì lỗi phân tích; không yêu cầu mô tả lại/chọn số hay hứa retry nền chưa có. Một lượt phân loại mới đã được host validate đóng chu kỳ; cache replay không tự chứng minh phục hồi. Reservation câu hỏi được lưu trước gửi. Câu hỏi ngữ nghĩa của cùng pending topic vẫn không lặp vì chỉ có thêm thời gian hoặc ảnh.

### Ngân sách context và truy vết

Tin mới và exact-reply context ưu tiên trong8KB. Chỉ candidate có Reply thật được đưa vào quyền định tuyến nội dung cũ; lịch sử retrieved khác không được dùng để CONTINUE, kể cả nội dung giống nhau. Candidate của Reply có thể rút gọn theo ngân sách; candidate IDs, reply edges, human bindings và pixel–source mapping của phần giữ lại phải đúng. Pixel thuộc candidate đã lược bỏ không gửi kèm. Model không được chọn candidate không được gửi. Context bị cắt phải có marker cùng metadata packing để debug; không coi phần bị bỏ là không tồn tại. Nếu riêng context bắt buộc cũng quá lớn, dùng fallback kỹ thuật có lưu vết thay vì đoán hoặc tăng ngân sách âm thầm.

`autonomous_outages` lưu cycle/anchor/status/time của sự cố kỹ thuật theo chat, không phải quan hệ topic. `autonomous_clarifications` giữ câu hỏi/reservation theo pending case và source; truy hồi cả notice/plan legacy có câu hỏi rỗng bằng câu hỏi fallback canonical đã dùng. Trace mặc định chỉ xuất case/chat/message/time, không câu hỏi hoặc hash câu hỏi. Event `ingress_packing` cho operator xem số byte, text cap, opaque candidate giữ/bỏ và truncation; không dump nội dung hội thoại.

### Context packet và quyền nguồn

| Thành phần | Ý nghĩa nghiệp vụ | Ràng buộc |
|---|---|---|
| Tin mới, caption và pixel | Nội dung người dùng muốn xử lý | Gửi chung một gói, ảnh phải ánh xạ source ID |
| Reply chain và bot notice | Chỉ nơi người dùng đang trao đổi | Tra cả tin cũ; không mặc định cùng phạm vi khi nội dung khác |
| Tin trước và câu hỏi đang chờ | Giải nghĩa “cả hai”, “ticket 1”, “đây là hình ảnh” | Không hỏi lại dữ kiện đã có |
| Xác nhận của người dùng | Evidence scope/binding/chạy tốt | Giữ provenance; không thay bằng suy đoán model |
| Nội dung ticket do model dựng | Giả thuyết hiện tại có thể sửa | Không lấn át nguồn gốc hoặc human binding |
| Repository, issue và trạng thái đọc được | Target được host xác minh | Model không tự chọn target, URL hay permission |

Context có giới hạn để kiểm soát latency/chi phí. Khi chưa tìm đủ bằng chứng hoặc không đóng gói đủ, Harness phải lưu pending và hỏi đúng điểm thiếu; không suy rằng phần không đọc thấy là không tồn tại. Exact reply có durable provenance độc lập với giới hạn hai phút.

### Quyết định nghiệp vụ

| Tình huống | Hành động | Phản hồi kỳ vọng |
|---|---|---|
| Một yêu cầu qua ba tin | Một ticket, giữ cả ba nguồn | Reply tin đầu, một link |
| Ba yêu cầu độc lập hoặc xen kẽ | Ba ticket/phạm vi riêng | Mỗi tin đầu nhận đúng link tương ứng |
| Đủ nhận diện bug/task, thiếu chi tiết debug phụ | Ghi nhận theo template | Không chặn vì thiếu thiết bị/log/layout tương lai |
| Thiếu đối tượng/hành vi/ý định thực sự | Giữ pending, hỏi focused | Người dùng reply bổ sung nối lại đúng chủ đề |
| Reply ticket mở cùng phạm vi | Bổ sung bằng chứng; cập nhật canonical body khi guard hợp lệ | Link ticket hiện có, không tạo trùng |
| Reply ticket cũ nhưng yêu cầu mới khác phạm vi | Tạo ticket riêng khi đủ rõ, gắn liên quan target đã chứng minh | Reply nguồn yêu cầu mới |
| Không chắc thuộc chủ đề nào | Hỏi ánh xạ source/phạm vi | Không gộp theo adjacency/sender |
| Yêu cầu phân tích/liệt kê vấn đề từ context | ANALYZE | Trả nhận định có bằng chứng và giới hạn; không tạo/sửa issue |
| Thông tin/cảm ơn/chào hỏi | CHAT | Không tạo issue |

### Vòng đời ticket

Trạng thái xử lý nội bộ (pending/đang phân tích/đã log/ambiguous) khác trạng thái issue (open/closed). “Đã log” không có nghĩa bug đã sửa, và “closed” không có nghĩa đã kiểm tra chạy tốt.

| Trạng thái và evidence | Quyết định |
|---|---|
| Open + thông tin cùng sự cố | Bổ sung đúng ticket; không sinh episode mới |
| Closed + bằng chứng lịch sử hoặc lỗi chưa từng hết | Bổ sung ticket cũ và giữ closed; không tự reopen |
| Closed + xác nhận đã chạy tốt, sau đó lỗi tái diễn | Tạo ticket cho episode mới, gắn liên quan parent |
| Đã có episode mới + lại reply parent dùng success evidence cũ | Không tạo thêm ticket trùng; hỏi/đối chiếu episode đang có |
| Có success confirmation mới sau episode gần nhất rồi lỗi lại | Có thể tạo episode tiếp theo với evidence mới |
| Chưa rõ chưa từng hết hay tái diễn | Hỏi đúng sự khác biệt này trong group |
| Không đọc/đối chiếu được trạng thái target | Giữ pending, không đoán lifecycle |

Sau related create, reply source lỗi mới hoặc notice của episode phải về ticket mới; reply nguồn lịch sử vẫn giữ parent. Related episode không phải sibling của thao tác tách ticket. Tách lại hoặc xử lý lại dùng template đang chạy và ticket hiện hữu, không tạo mới chỉ để sửa format. POST outcome không rõ phải kiểm external readback; không tự thử tạo lần nữa.

### User Flow

```mermaid
flowchart TD
    A["Nhận và lưu tin Telegram"] --> B["Gói ảnh, caption, reply và context đã chứng minh"]
    B --> C{"Chủ đề và ý định đủ rõ?"}
    C -->|"Chat"| D["Lưu quyết định, không tạo ticket"]
    C -->|"Chưa rõ"| E["Lưu pending, reply hỏi đúng điểm thiếu"]
    E -->|"Người dùng bổ sung"| B
    C -->|"Đủ rõ"| F{"Có ticket cùng phạm vi?"}
    F -->|"Chưa có"| G["Tạo canonical ticket, kiểm kết quả"]
    F -->|"Có"| H{"Trusted lifecycle và evidence"}
    H -->|"Open hoặc bằng chứng cũ"| I["Bổ sung ticket hiện hữu"]
    H -->|"Chạy tốt rồi tái diễn"| J["Kiểm episode gần nhất, tạo related khi đủ evidence mới"]
    H -->|"Không chắc"| E
    G --> K["Lưu mapping và reply đúng source với link"]
    I --> K
    J --> K
    G -->|"Outcome không rõ"| L["Giữ reservation, operator kiểm tra trước retry"]
```

### Wireframe hội thoại và Design System Audit

Dùng group, media caption, reply và link của Telegram hiện có; không thêm màn hình, component hoặc token giao diện. Layout/responsive do Telegram quản lý trên mobile/tablet/desktop, không đặt breakpoint riêng cho bot. Audit giao diện: không áp dụng thay đổi token; không phát sinh hardcoded UI value cần thiết kế lại.

Tin xác nhận tạo thành công: **“Em đã ghi nhận nội dung này và tạo ticket: [Link] rồi nhé”**. Reply tin đầu đúng chủ đề. Câu hỏi phải nhắc phần đã biết và hỏi phần còn thiếu, ví dụ “Em đã ghi nhận lỗi POS trên app và web với máy in có dây. Anh/Chị cho Em biết lỗi chưa từng hết hay đã in được rồi mới lỗi lại nhé?”. Xưng hô theo TG-28/TG-29; không đoán giới tính từ tên/ảnh.

### Bộ nhớ, debug và tiêu chí nghiệm thu

Bộ nhớ nghiệp vụ gồm nguồn gốc, membership, binding người dùng, câu hỏi đang chờ, giả thuyết ticket, episode liên quan, quyết định và kết quả write/notice. Dữ liệu nằm ở SQLite của listener, owner/state lineage AlexChu; vị trí host, schema, trace và quy trình điều tra ở phần “Bộ nhớ, truy vấn và debug vận hành” bên dưới. Operator phải lần được issue → topic → source/reply → decision/plan → operation → readback → notice. Chỗ thiếu/truncated/ambiguous phải hiện rõ; không sửa dữ liệu để làm lịch sử có vẻ đầy đủ.

Nghiệm thu bắt buộc gồm các context người dùng đã gửi: #46 phải giải nghĩa panel/mode từ ảnh và caption, bỏ Q&A backend; #47 giữ lỗi POS/app/web/máy in có dây và thêm đúng error từ ảnh; ticket1/2 giữ binding đã xác nhận; ba-tin/một và ba-tin/ba reply đúng; closed evidence/recurrence/unclear đúng quy tắc; crash/replay không tạo trùng; reply notice sau recurrence không quay nhầm parent. QA Doc là nơi ghi kết quả thật, không tick PASS chỉ từ mô tả này.

Metric đề xuất để đo sau rollout: tỷ lệ source–ticket mapping đúng qua audit, câu hỏi lặp dữ kiện đã có, duplicate ticket, context packet failure, clarification có ích, thời gian từ tin đầu tới link và thời gian hoàn tất bổ sung. Chưa chốt mục tiêu số/p95 hoặc accuracy benchmark; regression corpus nhỏ không thay thế đánh giá production.

### Trạng thái triển khai tại lần cập nhật DOCS

User đã chốt các quy tắc trên và yêu cầu code/test/PR/deploy. Autonomous/lifecycle/trace có implementation; revision trước qua 863 test (một skip Windows); ba lỗi semantic/budget từ model thật đã được sửa và kiểm lại 5/5 tình huống đạt trên preview source đã đối chiếu 37 runtime/prompt files. Full regression revision cuối và installed proof được ghi riêng trong QA Doc. Chưa coi lần nâng cấp này đã deploy THINKPAD cho tới khi có evidence immutable release, installed tests và service readback. Các mốc sau phải cập nhật ở QA/release evidence, không suy từ version DOCS.

## Bảng quyết định hiện hành

| Đầu vào / bằng chứng | Quyết định | GitHub | Reply |
|---|---|---|---|
| v1.18.114 | 2026-12-29 09:20 | Gemini / AlexChu | Mở đầy đủ các model DeepSeek đang hoạt động (gồm cả `deepseek-v4-pro` chỉ văn bản bên cạnh `deepseek-flash` đọc ảnh; giữ loại bỏ các alias `deprecated`) và đính kèm ghi chú chuyên biệt ngắn (`meta.subtitle`, `meta.vision`) vào `/run/microbig-models/catalog.json` / `/api/agent-reports/models`. Trong Admin UI, bộ chọn model hiển thị dòng phụ tính năng dưới tên từng model (và dưới nút chọn), hỗ trợ tìm kiếm theo ghi chú, đồng thời khóa chọn model chỉ văn bản tại ô **Dự phòng cho tin có ảnh**. |
| Công việc rõ, không tag | ticket | Tạo issue | Link, reply source đầu topic |
| Công việc chưa rõ/model unusable | clarify/needs_human | Autonomous giữ pending, legacy có thể tạo ticket theo dõi | Hỏi đúng điểm thiếu trong group |
| Chat/cảm ơn/câu hỏi thông tin | chat | Không write | Không text notice |
| Ảnh đơn lẻ thiếu yêu cầu | Autonomous clarify, legacy pending_review | Không create | Autonomous hỏi intent sau đợt gom và tra context; legacy giới hạn TG-15 |
| Vision partition lỗi, text độc lập chưa phân loại | pending_review/context_pending | Không gộp/tạo ticket cho text chưa rõ | Hỏi ngay theo component; reply có proof mở intake mới |
| Reply có root/provenance đủ, bổ sung | update | Append comment | Reply lượt phản hồi mới |
| Xác nhận tách đủ source/count | split | Giữ gốc + N−1 sibling | Link thực tế của từng ticket |
| Chưa đủ anchor/target | clarify | Không đoán scope | Acknowledge phần biết, hỏi phần thiếu |
| Outcome POST không biết | ambiguous | Không tự POST lại | Owner kiểm tra repo |

## Quy tắc có ID ổn định

### TG-01 — Phạm vi lắng nghe

Chỉ nhận group được cấu hình; chế độ listen_all_groups mở rộng tới group tài khoản tham gia. Bỏ outgoing, private chat và command prefix bị ignore theo cấu hình. Ở all-groups mode kiểm tra group để bỏ broadcast; đường cấu hình ID tin cậy kiểm tra ID, không hứa universal entity validation. Sender notice luôn từ chối private/broadcast.

### TG-02 — Lưu trước, chống trùng

Lưu ingress vào SQLite trước metadata/queue; khóa chat/message duy nhất ngăn xử lý lặp. Khi shutdown vẫn lưu queued để phục hồi, không hứa giao đủ mọi side effect sau crash.

### TG-03 — Phân loại nội dung

Lớp code chỉ nhận command đầu câu và noise không có chữ/command rỗng; từ ngắn, lời xã giao đi qua model. min_text_length không còn quyết định. Media có nhánh riêng, không bị loại chỉ vì không có text.

### TG-04 — Command

Nhận /bug, /feature, /question, /task, /feedback đầu câu, không phân biệt hoa thường, có thể kèm @BotName. Đường legacy: command có nội dung xử lý ngay với các tin đã gom; autonomous đưa payload vào semantic ingress để chia đúng chủ đề; command rỗng là noise. /question theo TG-09.

### TG-05 — Gom và định tuyến chủ đề

Khi `[thinking] autonomous_enabled=true` và THINKING bật, live worker gom theo mặc định 60 giây yên lặng và tối đa 120 giây trước khi Harness định tuyến theo ngữ nghĩa của các tin đang chờ cùng chat, không dùng giới hạn hai phút hoặc cùng sender làm ranh giới chủ đề. Một lượt đọc tối đa 20 tin mới và sáu candidate được host xác minh từ Reply thật. Bổ sung ticket hoặc pending cũ chỉ khi nhóm nguồn mới có Reply trực tiếp tới nguồn cũ hoặc bot notice đã được ánh xạ tới nguồn đó. Không có Reply thì không tự lấy lịch sử gần đây làm target, không CONTINUE/update pending hoặc ticket cũ bằng similarity/sender/thời gian. Candidate được Reply trong nhóm khác không trao quyền cập nhật cho nhóm không chứa Reply đó; nội dung mới khác phạm vi vẫn có thể thành ticket liên quan riêng. Khi tắt autonomous, giữ đường intake cửa sổ/case cũ để tương thích.

Với `parent_pull` (J1–J6), bot xét Reply không forward và không có lệnh sau các bộ lọc nội dung. `parent_pull` chỉ chạy khi `authority = "decide"` và có thể xét kéo trước F6 khi tin cha đủ điều kiện. `propose` không kéo, giữ nguyên các tin nguồn, F2, F6 và các bước xử lý như trước. Đánh đổi là ticket tạo ở `propose` không nhận thêm tin cha hay ảnh từ lô trước qua J4. Reply có link GitHub PR/issue theo P1, kể cả có chữ khác, hoặc tự khớp F7/F3 không kích hoạt kéo, kể cả có đính kèm, và đi theo cách xử lý lô gốc. Quy tắc này không mở rộng phạm vi lọc local của F1, F7 hay F3. Tin cha phải cùng nhóm, trong vòng 24 giờ, còn `CHAT/F2`, chưa có ticket hoặc case và không thuộc chủ đề mở. Nếu đúng một chủ đề đóng có quyết định cuối `CHAT/F2` chứa tin cha, bot xét thêm các tin đủ điều kiện do cùng người gửi. Bot lọc trực tiếp nội dung từng ứng viên theo F1, F3, F4 và F7 dù tin đang lưu F2, là Reply hoặc có đính kèm. Nếu chính tin cha bị loại, bot không kéo tin nào cho Reply đó, kể cả các tin cùng chủ đề. Đánh đổi là một yêu cầu trong chủ đề cũ không được đưa vào ticket khi người dùng chỉ Reply vào tin nhờ review PR. Bot dừng ở một lần Reply. Tin đích của mọi Reply gốc được ưu tiên và không có giới hạn tuổi. Giới hạn 24 giờ chỉ áp dụng với ngữ cảnh bổ sung giữa cha và Reply. Bot đếm tín hiệu nhóm đang đùa từ ngữ cảnh trước tin gốc đầu tiên, như lô không kéo. Gói gửi trợ lý không thêm `mood_examples`. Nếu gói không giữ được `group_mood` hoặc tin đích của một Reply gốc sau khi bớt ví dụ và ngữ cảnh không bắt buộc, bot chạy lại lô gốc. Tin ngữ cảnh không trở thành nguồn của ticket. Bot giữ lô gốc nếu vượt giới hạn số tin. Gói thử gồm các nguồn và ảnh đủ điều kiện. Nếu gói quá lớn, thiếu ID hoặc tách tin kéo khỏi Reply, bot lưu quyết định chạy lại lô gốc để lần quét sau không kéo lại, kể cả khi phải chờ trợ lý. Khi trợ lý không nhận lô đang xét kéo trước F6, bot xử lý lại lô gốc ngay, trước khi lưu giữ chờ hoặc báo Owner do lượt kéo. Nhật ký đánh dấu lượt bị thay thế (`SUPERSEDED`), giao diện ghi «Đã thay thế» và báo cáo replay đếm riêng, không đưa lượt đó vào ma trận quyết định. Nếu claim thất bại, riêng nhóm bị ảnh hưởng được xử lý lại với các tin gốc. Khi chuyển sang `propose`, bot bỏ checkpoint kéo chưa thực thi và chạy lại tin gốc chưa xử lý. Tác động đã hoàn tất không lặp lại. Lô có nhóm bị guard chặn vẫn báo group xử lý như trong decide. POST chưa rõ kết quả vẫn chặn khởi động. Ticket tạo thành công dùng ID nhỏ nhất trong `source_keys` của nhóm (không gồm tin kéo) làm khóa chủ đề, marker và đích reaction.

Một incident có thể có nhiều biểu hiện trong cùng hành trình: ảnh lỗi, câu cảm thán, chức năng không gửi link và tác động khách không hoàn tất booking có thể cùng một ticket. Không tách chỉ vì từng câu nhắc một control/kênh khác; cũng không gộp chỉ vì cùng người, thời gian hoặc từ khóa. Phải căn cứ quan hệ ngữ nghĩa giữa triệu chứng, bằng chứng và tác động; không khẳng định chúng có chung root cause khi chưa có dữ kiện. Câu cảm thán như “Kiểu nầy chết luôn” không tự chứng minh hệ thống treo và không được sinh bug độc lập; gắn vào incident khi có căn cứ, nếu đứng riêng thì không bịa công việc.

Case user xác nhận ngày 2026-10-16: ảnh `COMMON_VALIDATION_ERROR` + “Kiểu nầy chết luôn” + “AI voice không gửi link booking” + “Khách vào web không book được luôn” là một incident booking. Tin login cũ là phạm vi khác; không lấy ảnh hoặc error text của nó để diễn giải ảnh booking mới. Reply xác nhận incident về tin ảnh đầu tiên. Ticket login/billing độc lập vẫn phải được giữ riêng nếu có yêu cầu mới tương ứng.

Ngoại lệ rules mode cho **một tin nguồn không Reply** (Owner 2026-11-11: “Cùng người + model xác nhận”; “30 phút”; “Duyệt, chạy tiếp”): `questions.md` · `source_followup` chỉ xét khi không command theo `rules.COMMAND`/forward/document, biết sender và có đúng một topic cùng group `OPEN`, quyết định gần nhất `NEED_INFO` hoặc `MEDIA_ONLY`, không `batch:`, không `LEGACY_REVIEW`/`HOLD` hoặc inflight, không chứa document, có tin nguồn từ cùng sender và tin cuối chưa đủ `followup_window_minutes` (30 phút). MEDIA_ONLY chỉ gồm ảnh trần cùng sender/group; đếm candidate chung hai trạng thái. Các lọc local chạy trước. Cùng sender và thời gian chỉ chọn candidate; model phải trích lại toàn bộ nguồn cùng tin mới thành đúng một nhóm đủ mọi tin, với pixel thật của mọi ảnh trần, mới được nối và chạy readiness từ R1. Model split/lỗi/quá budget/thiếu pixel thì tin đi đường cũ, topic cũ không đổi nguồn, attempts, trạng thái hay notice. Owner vòng hai: “Không nối, đi đường cũ” cho status/analysis; extraction có STATUS/ANALYZE/lifecycle bị loại khỏi confirmation trước routing/review, kể cả ANALYZE thiếu task; không đổi thành unknown rồi nối im lặng. Không áp cho batch nhiều tin, APPEND, lifecycle hoặc đường ops Reply; không trao quyền sửa ticket cũ. Checkpoint trước confirmation chỉ thuộc tin mới; commit link và facts/replay plan cùng transaction SQLite để crash không để lại source thêm nửa chừng. Replay sau commit dùng facts đã lưu, không gọi model/ghép tin lần nữa; reservation side effect chưa rõ vẫn dừng theo cơ chế hiện hữu.

Cửa sổ source_followup tính từ `received_at` của nguồn cuối tới `received_at` tin mới (không âm, nhỏ hơn 30 phút), không từ lúc xử lý: backlog không làm hai tin cách hàng giờ trở thành gần nhau. Mặc định bảo thủ vòng 5, chờ Owner xác nhận: riêng tin có team mention theo T3–T4 thì đi đường cũ, không confirmation; đường cũ trích intent và áp T2/F2 như trước. Không suy task chỉ từ dấu @; bug/feedback vẫn do rules hiện hữu quyết định.

Checkpoint confirmation được bàn giao khi đường cũ đã ghi trạng thái bền vững, bao gồm HOLD; không để lại hai topic OPEN/HOLD cùng retry tin đó. Lượt confirmation không ăn vào số retry của đường cũ; mỗi sweep, escalation và notice phải giống trường hợp không có candidate. Replay giữ thứ tự expiry rồi HOLD hiện hữu trước khi chạy các plan link độc lập; một plan lỗi tạm thời không chặn các topic khác. Nhóm còn queued thuộc worker, worker xử lý cả nhóm đã commit dù nhận nguồn cũ trước. Plan DONE trả kết quả đã lưu cả sau đổi fingerprint; plan chưa hoàn tất vẫn kiểm fingerprint và giữ bảo vệ reservation external.

Riêng plan `source-followup:` đã commit nhưng còn `PLANNED`: startup gate từ chối phục vụ nếu nguồn đã quarantine/error hoặc sẽ hết attempts khi recovery, nguồn/topic thiếu hay đổi, plan không kiểm được, claim thuộc operation khác, case/group có reservation hay membership sai, hoặc nguồn READY không còn khả dụng. Plan khỏe vẫn qua gate và replay đúng một ticket. Lỗi completion thông thường như OperationalError được quarantine và RulesHalt ngay trong worker; không đợi sweep 15 giây rồi restart loop. Process chết thuần túy vẫn giữ recovery khỏe. Gate chỉ nhận connection, không biết RulesSnapshot hiện hành: riêng fingerprint mismatch còn được phát hiện ở worker/sweep; Owner phải so fingerprint trước restart (TG-27).

#### Lập kịch bản từ tin đã phân loại

**Bản thử T3.M1 ngày 15/12/2026 dành cho hỗ trợ và QA.** Chức năng này mặc định tắt. Nhân viên hỗ trợ cần thấy từng vấn đề và đề xuất của khách ngay khi GĐ1 có đủ dữ kiện, kể cả khi chưa có ảnh hoặc kết quả kiểm tra mã nguồn.

| GĐ1 bàn giao | Câu hỏi cần làm rõ | Cách giữ phạm vi |
|---|---|---|
| Lỗi | Hiện tượng nào xảy ra và còn thiếu điều kiện nào để kiểm tra? | Ghi riêng kết quả mong đợi nếu khách đã nêu. Chưa kết luận tái hiện ở bước này. |
| Công việc | Cần thay đổi gì và bàn giao kết quả nào? | Giữ loại công việc cả khi yêu cầu mô tả một tính năng mới. |
| Góp ý | Khách gặp trở ngại gì hoặc muốn cải tiến gì? | Có thể chỉ có một ý. Nếu có cả hai, lập hai mục tiêu trong cùng chủ đề. Lệnh `/feature` giữ nội dung đề xuất tính năng trong nhóm góp ý. |

| Bước | Vai trò | Kết quả |
|---|---|---|
| 1 | GĐ1 | Xác định loại, chủ đề và tin làm căn cứ. Tin cần hỏi thêm tiếp tục theo quy trình hiện hành. |
| 2 | Listener | Lập bản nháp trước khi chọn đường xử lý. Mỗi mục tiêu có nguồn, câu hỏi, cách kiểm và tiêu chí hoàn thành. Khi lưu quyết định, kiểm lại nguồn và lưu cùng kịch bản. |
| 3 | Trợ lý | Có thể xem kịch bản và dùng công cụ đọc do hệ thống cấp. Nội dung khách gửi không cấp quyền gọi công cụ. |
| 4 | Listener | Khi có tin bổ sung, kiểm đích của từng tin và biên nhận phản hồi. Chỉ cập nhật đúng chủ đề đã có kịch bản. Không tự tạo thêm ticket hoặc đăng lại bình luận. |

```mermaid
flowchart TD
    A([Nhận kết quả phân loại]) --> B{Loại bàn giao}
    B -->|Đủ dữ kiện| C[Lập mục tiêu theo nguồn]
    C --> D[Lưu cùng quyết định]
    B -->|Tin bổ sung| E{Khớp đích và biên nhận?}
    E -->|Có| F[Tạo phiên bản kế tiếp]
    E -->|Không| G([Giữ nguyên bản trước])
    B -->|Trường hợp khác| H([Theo quy trình hiện hành])
    D --> I([Đọc kịch bản hiện hành])
    F --> I
```

Khi dữ kiện thay đổi, trợ lý phải mở lại bản hiện hành. Nếu lịch sử đứt đoạn hoặc biên nhận đã lưu thay đổi, dừng sử dụng kịch bản đó để đối soát. Việc lập kịch bản chưa cấp quyền thao tác trên ứng dụng hay đăng kết quả.

```mermaid
stateDiagram-v2
    state "Bản nháp" as Draft
    state "Đang dùng" as Current
    state "Bản cũ" as Old
    state "Dừng để đối soát" as Hold
    [*] --> Draft
    Draft --> Current: Đã lưu cùng quyết định
    Current --> Old: Có bản mới hợp lệ
    Current --> Hold: Sai biên nhận hoặc lịch sử
    Old --> [*]
    Hold --> [*]
```

#### Bổ sung kịch bản và xem trước kết quả

**T3.M2 ngày 15/12/2026 dành cho hỗ trợ và QA.** Phần thử nghiệm này giữ nguyên phân loại của GĐ1. Với góp ý “khó xem giờ đặt lịch, muốn hiển thị giờ rõ hơn”, trợ lý có thể tra tài liệu cho trở ngại và kiểm tra mã hiển thị cho đề xuất. Hai mục tiêu cùng nằm trong một bản xem trước.

| Tình huống | Cách xử lý |
|---|---|
| Đã đủ dữ kiện trong tin | Ghi rõ nội dung do người dùng cung cấp. Không yêu cầu mở trình duyệt. |
| Cần đối chiếu tài liệu hoặc mã nguồn | Đọc đúng phiên bản được cấp. Dẫn vị trí đã đọc. Tài liệu chờ duyệt chỉ mang tính tham khảo. Phân biệt chưa tra cứu, thiếu nguồn và chưa tìm thấy trong phạm vi đã tra. |
| Cần kiểm tra giao diện | Chỉ chuyển bản nháp sang QA khi có đủ mã nguồn, vai, quyền, thao tác đọc và đối chứng. Nếu thiếu điều kiện bắt buộc, giữ lại để làm rõ. Phần tùy chọn có thể bỏ qua kèm lý do. |
| Có tin bổ sung | Kiểm lại biên nhận, giữ lịch sử theo thứ tự. Dùng lại kết quả và các điểm còn thiếu của mục tiêu không thay đổi khi nguồn và quyền vẫn khớp. |
| Có kết quả cũ về muộn hoặc hai bên cùng chốt | Từ chối lượt cũ. Chỉ chấp nhận một bản xem trước cho cùng phiên bản. |

```mermaid
flowchart TD
    A([Mở kịch bản hiện hành]) --> B{Cần đối chiếu gì?}
    B -->|Đủ thông tin| C[Tổng hợp từng mục tiêu]
    B -->|Tài liệu hoặc mã| D[Kiểm nguồn và trích dẫn]
    D --> C
    B -->|Giao diện| E{Đủ quyền và đối chứng?}
    E -->|Có| F[Lập bản nháp cho QA]
    E -->|Thiếu| G[Ghi rõ điều còn thiếu]
    F --> C
    G --> C
    C --> H{Phiên bản còn hiệu lực?}
    H -->|Có| I([Chốt bản xem trước])
    H -->|Không| J([Dừng và đối chiếu lại])
```

Kết quả cho QA dừng ở bản nháp. Trợ lý không tự tạo bằng chứng quan sát, không đổi yêu cầu thành lệnh triển khai và không xuất bản. Khi chưa có kết quả giao diện hợp lệ, báo lỗi vẫn là hiện tượng do người gửi mô tả.

#### Quan sát một báo lỗi sau bước xem trước

Trong môi trường diễn tập, QA có thể kiểm tra một báo lỗi về dòng dữ liệu vẫn còn sau khi đổi thẻ hoặc lọc danh sách. Trợ lý căn cứ vào thao tác được báo, phiên bản nguồn, vai người dùng và hai dòng dữ liệu thử. Người kiểm tra giữ riêng quyền đọc. Mỗi lượt chỉ xử lý một thao tác đã xác nhận.

```mermaid
flowchart TD
    A([Nhận bản xem trước]) --> B{Đúng nguồn, quyền và thao tác?}
    B -->|Thiếu| C([Giữ để làm rõ])
    B -->|Đủ| D[Chụp trước và sau khi thao tác]
    D --> E{Có biên nhận kho và dòng đối chứng?}
    E -->|Không| C
    E -->|Có| F{Dòng được báo còn hiển thị?}
    F -->|Có| G([Đã quan sát])
    F -->|Không| H([Chưa thấy trong lần này])
```

Nếu tiến trình dừng, hệ thống phải xác nhận lượt cũ đã dừng, kiểm tra lại biên nhận rồi mới tiếp tục. Khi chưa rõ thao tác trước có hoàn tất hay không, giữ lượt đó để đối soát. Kết quả chỉ mô tả điều đã quan sát. Góp ý và yêu cầu tính năng vẫn theo loại ban đầu của GĐ1. Không phát hành từ môi trường này.

### TG-06 — Đóng và chia topic

Riêng candidate `source_followup` không được nối có thể dùng **hai decision turns** liên tiếp: confirmation rồi đường cũ. `Turn` mặc định 2 calls/40 giây, nhưng `split_and_extract` gọi `configure_rules_parts(1)` nâng trần rules mỗi turn thành `2*1+1 = 3` provider attempts/40 giây. Vì vậy trần cho nhánh này là **6 attempts/80 giây deadline model**; không phải trần wall-clock của tải ảnh/IO. Confirmation không split nhiều phần; SF1 loại document nên không dùng phần mở rộng `configure_document_work`. Mỗi request text theo `thinking.py`: local 8.000 byte, cloud 24.000 byte (pixel có ngân sách riêng). Nếu có turn bao ngoài thì chia sẻ budget của turn đó, không tự mua thêm lượt trong một turn. Đây là ngoại lệ có hai turn rõ ràng, không phải cam kết mọi luồng chỉ tốn hai model calls.

Ở đường legacy, đóng theo thời gian idle, command hoặc đầy case. Ở đường autonomous, model trả partition NEW/CONTINUE/CLARIFY/CHAT/ANALYZE cùng readiness và canonical draft trong lượt ingress; khi ảnh mới không reply bị đề xuất chia nhiều nhóm, phải kiểm lại ngữ nghĩa kể cả không có candidate lịch sử trước khi lưu plan hoặc tạo issue. Host kiểm nguồn/target của bản đầu trước bước kiểm này. Model kiểm định nhận đủ bản nháp canonical không đáng tin cùng nguồn/pixel hiện tại, chỉ trả `reviews[{group_index,verdict}]` với từng index đúng một lần và verdict `approve/context/reject`. `approve` giữ nguyên bản nháp, nguồn, task và quyền đã được kiểm; `context` chỉ hạ toàn nhóm thành CHAT trung tính, không gửi lời hỏi hay giữ nội dung lỗi suy diễn của bản nháp. Một `reject`, đầu ra sai/thiếu coverage hoặc packet bắt buộc không vừa budget làm toàn batch pending, không ghi một phần các nhóm được chấp thuận. Bước kiểm không viết lại nội dung, thêm nguồn/target, nâng quyền hoặc gộp nhóm; phân nhóm đầu sai phải bị từ chối thay vì sửa ngầm. Luồng thường/tài liệu ngắn giữ hai model calls/40s; tiền xử lý tài liệu dài dùng ngân sách hữu hạn do host tính ở TG-14, không cấp thêm retry/fallback ngoài ngân sách chung. Thất bại báo technical một lần theo batch, không dùng plan chưa kiểm để ghi. Host kiểm lại toàn bộ kết quả trước lưu plan/POST, gồm opaque candidate, quyền Reply của chính nhóm, confidence, repository và partition; cached plan/recovery cũng kiểm lại quyền Reply, không dùng plan cũ để vượt quy tắc mới; mỗi source ID được hạch toán đúng một lần. Không coi một case luôn bằng một issue.

Default THINKING dùng projection gọn và packing byte-aware: giữ mọi ID, reply edge, sender/media/pixel flags; ưu tiên text hiện tại đến trần700 ký tự trước context lịch sử tùy chọn ở mọi lượt gọi, gồm lượt kiểm lại partition và sửa schema, sau đó mới giảm trích đoạn nếu phần bắt buộc vẫn không vừa ngân sách hiện hữu. Đánh dấu `text_truncated`; full source vẫn ở SQLite và quote issue theo source scope. Model không được coi excerpt là toàn bộ phạm vi. Nếu mandatory metadata/schema không vừa, báo technical budget failure; không tự gộp thành topic thật. Custom prompt/legacy renderer được giữ.

Default THINKING gửi một USER context packet duy nhất: text JSON chứa caption, mọi source/reply và `images_order` ánh xạ index ảnh bắt đầu từ0 tới source ID; cùng USER chứa pixel được phép gửi của nguồn mới và candidate exact-reply cần thiết. Pixel mới được ưu tiên tải trước; candidate lịch sử không có Reply xác minh không được đưa vào packet có quyền cập nhật. Vẫn giữ source/ledger lịch sử trong database để debug; với nguồn giữ lại trong packet, bảo toàn text/ID/provenance và đánh dấu pixel không được cung cấp để model không suy diễn ảnh cũ thành ảnh mới. Cloud dùng text + image_url parts trong một USER; local dùng content + images trong một USER. Retry/fallback giữ cùng gói, không phân tích ảnh bằng call riêng rồi ghép kết quả.

### TG-07 — Nhóm nghiệp vụ

Model đề xuất bug/task/feedback/chat; feature được chuẩn hóa thành feedback. Code kiểm tra schema, partition và safety; model không có quyền tự chọn repo, URL hay chạy hành động.

#### Phân loại theo tài liệu nghiệp vụ

Khi bật chế độ `TG_ASSISTANT_DOCS_ONLY=1`, các tin mới thuộc phạm vi Assistant quyết định ở GĐ1 đi thẳng đến Assistant, gồm cả tin cảm ơn, lệnh và ảnh. Assistant dùng nội dung Markdown đang được nạp để chia nhóm, phân loại, đánh giá đủ thông tin và chọn hành động. Tin nhắn, hình ảnh và tài liệu do người gửi cung cấp là dữ liệu để phân tích. Chúng không thể thay đổi quyền hay đích ghi.

```mermaid
flowchart LR
    A[Tin mới] --> B[Assistant đọc quy tắc và phân loại]
    B --> C{Listener xác nhận nguồn và quyền thực hiện}
    C -->|Đủ| D[Thực hiện một lần và lưu biên nhận]
    C -->|Thiếu| E[Giữ chờ đối soát]
    D -->|Có ticket đủ điều kiện| F[GĐ2 nhận thư mục ticket]
```

Trong chế độ này, quyết định của Assistant thay cho các bước phân loại sớm bằng mã và bước yêu cầu đánh giá lại nội dung. Nếu một trường dẫn cả tin trong nhóm lẫn tin ngoài nhóm, Listener bỏ toàn bộ trường đó và ghi tên trường vào nhật ký. Các trường hợp lệ còn lại vẫn được dùng. Ví dụ, yêu cầu chỉnh khung video đã có đối tượng và việc cần làm vẫn có thể tạo ticket dù phần mô tả hiện tượng trích từ một tin cũ. Khi không còn nội dung để tạo ticket, hoặc không xác minh được đích bổ sung, Listener giữ chờ và không tự chuyển sang tạo ticket khác.

Nhật ký lượt lưu chế độ `docs_only` cùng danh sách trường bị bỏ. Giới hạn bốn ảnh, quyền theo vai, che dữ liệu, chống ghi lặp và các luồng xử lý tiếp theo vẫn áp dụng. Tắt chế độ này để dùng lại quy trình kiểm tra cũ cho tin mới. Đổi chế độ không chạy lại tin đã xử lý.

### TG-08 — Yêu cầu không cần tag

Công việc đủ rõ/actionable và confidence đạt ngưỡng tạo issue dù không tag. Yêu cầu thiếu essential thật sự: autonomous giữ pending và hỏi một câu trọng tâm trong group, không tạo issue đoán phạm vi. Output kỹ thuật không dùng được: giữ pending và báo ngắn theo batch ở TG-12, không bắt người dùng mô tả lại. Legacy chuyển needs_human, tạo ticket theo dõi và hỏi. Chat vẫn là chat; ngoại lệ ảnh đơn lẻ xem TG-15.

Ghi nhận bug không cần specification/debug report hoàn chỉnh. Module/control/setting đã xác định, hành vi thực tế trái mong đợi và hướng sửa mong muốn đủ nhận diện công việc; device/platform/logs hay recipe tái hiện đầy đủ không tự thành blocker. Chỉ hỏi essential thật sự thiếu để nhận diện phạm vi, không hỏi lại dữ kiện đã có và không bịa môi trường/nguyên nhân/bước tái hiện. “Nút này lỗi” chưa xác định đối tượng/hành vi vẫn cần hỏi rõ.

Yêu cầu DESIGN/redesign cho panel/mode đã nhận diện có thể là task đủ rõ, kể cả người gửi tự thực hiện sau này. New layout là deliverable, không phải prerequisite để log task; owner/deadline/thứ tự không tự thành blocker. Caption “mode/bảng này” phải được giải nghĩa bằng heading và selected option nhìn thấy khi pixel thật được cung cấp; không bịa future layout hay assignee từ screenshot.

### TG-09 — Câu hỏi thông tin và yêu cầu phân tích

Ở `propose`, không có nguồn kéo và code áp `team_request` như trước. Ở `decide`, J4 dùng tin kéo làm ngữ cảnh cho yêu cầu gốc. Trợ lý chỉ ra `READY` khi Reply mới chốt việc hoặc cách làm. Lời nhận việc, hứa làm, báo xong, hỏi lại hoặc nhờ review PR của người được giao không biến tin kéo thành việc mới và giữ `CHAT/F2`. Trợ lý vẫn quyết định kết quả cuối. Khi tất cả nguồn đã thuộc cùng lô, trợ lý vẫn quyết định phân nhóm và F2 theo luồng hiện hành. Bot chỉ chuyển tin kéo vào ticket tạo thành công ở `READY` cùng nhóm với Reply. `CHAT`, `NEED_INFO` và `APPEND` giữ các tin cha ở `CHAT/F2`. Ở `decide`, Reply vốn khớp F6 đi theo luồng F6 nếu nhóm không `READY`. Claim và việc liên kết nguồn với chủ đề được ghi trong cùng giao dịch. Khi chưa giữ chỗ tạo issue, recovery đưa tin cha về `CHAT/F2` và giữ khả năng xử lý lại. Nếu không tạo được issue và chưa đặt chỗ gọi GitHub, bot trả tin cha về `CHAT/F2` và gỡ nguồn khỏi chủ đề mới. Nếu đã đặt chỗ mà kết quả POST chưa rõ, bot giữ tin cha dưới dấu riêng, không cho kéo lại và chặn khởi động đến khi Owner đối soát để tránh tạo ticket trùng. Xem [hướng dẫn đối soát của Owner](../../listener/README.md#owner-runbook-for-ambiguous-parent-pulls).

Owner 2026-11-20, #3018 — "có 'merge' là đã liệt vào Chat cần bỏ qua". Tin mới không phải Reply và không có lệnh, ảnh hay tài liệu được bỏ qua trước khi gọi trợ lý nếu phần chữ có từ `merge`, `merged`, `merging` hoặc `mergeable` sau khi chuẩn hóa và bỏ link, `@tên` (F7). Bot ghi `CHAT`, không tạo ticket hoặc hỏi thêm. **Đánh đổi đã chốt**. Tin “merge bị conflict lỗi build” cũng bị bỏ qua dù mô tả sự cố.

Lô tin được bỏ qua nếu mỗi tin khớp ít nhất một luật lọc nội dung (F7, F1 nhờ review kèm link PR/issue, F3 chỉ có link, F4 xã giao). Nhật ký ghi luật đầu tiên khớp cho từng tin theo thứ tự trên. Mã lô là F7 nếu có tin khớp F7. Các lô lọc được còn lại dùng mã của tin đầu tiên. Ví dụ, tin báo PR đã merge đi cùng tin nhờ review kèm link PR thì cả lô được bỏ qua. Thêm tin nhờ đồng nghiệp kiểm tra comment Copilot mà không kèm link thì cả lô vẫn chuyển tới trợ lý. Điều kiện riêng của tin đùa (F5) và Reply vào tin trò chuyện (F6) vẫn áp dụng trên cả lô.

Hotfix #3018, case 152. Reply “a merge rồi nha” là `CHAT` theo F6 khi tin đích đã lưu cùng nhóm, do người khác gửi, là yêu cầu review có link PR và mang kết quả `CHAT` với lý do F1. Bot nhận câu xác nhận khớp toàn văn theo K2(b) của `readiness.md`, chạy lọc local trong cả `decide` và `propose`, rồi ghi nhật ký mà không gọi model, tạo ticket hay gửi thông báo. Câu hỏi, câu phủ định, báo lỗi, phần nhờ thêm việc, lệnh, tin forward, tin có ảnh hoặc tài liệu và tin tag bot tiếp tục theo luồng quyết định hiện hành. Với lô nhiều tin, F6 đòi mọi tin đều khớp. Bản ghi đầu vào hiện lưu ID Reply theo nhóm, ảnh và tài liệu. Caption của loại media khác và peer của Reply liên nhóm không có trường riêng trong bản ghi này.

/question và câu hỏi thông tin thuần túy không tạo issue hay reaction kể cả có tag. Owner 2026-11-05 (“Duyệt lọc trước”): nhờ review/duyệt/merge PR hoặc xem issue GitHub đã có link không phải task, bug hay feedback và không được log ticket. Rules mode lọc **local trước khi gọi model** (`readiness.md` · `prefilter`, luật `F1`): tin mới, không Reply, không command, không ảnh/tài liệu, có link GitHub tới PR/issue và phần chữ còn lại chỉ gồm từ trong `prefilter_words` (ít nhất một từ việc như review, duyệt, merge, xem) ⇒ `CHAT` ngay, không gọi model, không ticket. Có thêm chữ khác hoặc thêm link khác ngoài GitHub PR/issue thì tin không khớp F1. Báo lỗi kèm link PR vẫn được trợ lý phân tích nếu toàn bộ lô không khớp luật lọc trước. Rủi ro còn lại: gọi tên không có `@` ("anh Quân review…") hoặc gõ không dấu ("giup") không khớp bảng từ nên vẫn do model quyết; Owner có thể thêm từ đệm vào `prefilter_words`. Owner 2026-11-06 (“Có, là CHAT”, live #112, #113): giao việc hoặc nhờ/hỏi đồng nghiệp trong team không phải ticket. Rules mode áp **sau model, trước bảng `decision`** (`readiness.md` · `team_request`, luật `F2`, khóa hash): chủ đề mới (không command, không Reply vào ticket hay câu hỏi của bot, không phải câu trả lời nối vào chủ đề đang chờ, không phải bước kiểm lại ticket liên quan), `intent` dùng là `task` (gồm câu hỏi có việc ở I1), mọi tin model lấy làm nguồn cho `work` (không có `work` thì cho `intent`; từ 2026-11-10 tin nguồn của `intent` không có `@tên` vẫn được miễn nếu cùng người gửi, biết được, với một tin nguồn của `work`) đều là tin không forward có `@tên` Telegram (bỏ link, gói `@org/pkg` và đoạn trong backtick trước khi tìm), và không tin nào tag tài khoản bot ⇒ `CHAT`, không ticket, không hỏi. `bug`, `feedback`, lệnh `/task` và tin tag bot vẫn đi bảng `decision` như cũ. Rủi ro còn lại: gọi tên không có `@` hoặc tag người không có username (Telegram chỉ hiện tên) không được nhận ra, vẫn theo R10. Owner 2026-11-06 (“Duyệt + thêm ví dụ”, live #115): lời nhờ báo lại thông tin ("báo giùm em", "cho em biết") không phải việc cần làm — các cụm này nằm trong `facts.md` · `generic_values` của `work`, nên câu hỏi ý kiến cả team ra `CHAT` (R8); nếu model vẫn trả `task` thì ra `NEED_INFO` (R12), không ticket. Đánh đổi: yêu cầu tra thông tin dạng câu hỏi có `work` đúng bằng các cụm này ("cho em biết danh sách merchant chưa KYC") trước ra ticket qua I1, nay ra `CHAT` im lặng; nếu model trả `task` thì thả ❤️ và hỏi `ask.work` ở group xử lý. Các biến thể có chữ đệm cuối, xưng hô khác hay từ khác được xử lý ở đoạn “Duyệt cả ba” bên dưới. Owner 2026-11-06 (“Duyệt F3”, live 6435): tin chỉ có link, không kèm chữ, là chia sẻ. Rules mode lọc **local trước khi gọi model** (`readiness.md` · `link_only`, luật `F3`, khóa hash): tin mới, không Reply, không forward, không command, người gửi không đính kèm ảnh/tài liệu, có link `http(s)://` hoặc `www.` (đuôi link dừng ở `,` `;`, khoảng trắng và chữ có dấu, nên "…/checkout,lỗi" vẫn còn chữ) và bỏ link đi thì không còn chữ cái hay chữ số ⇒ `CHAT`, không gọi model, không ticket, không hỏi. Ảnh/tệp xem trước Telegram tự tạo cho link (`MessageMediaWebPage`) không còn tính là ảnh hay tài liệu của người gửi (áp cho mọi chế độ). Thêm bất kỳ chữ nào ("lỗi", "check") ⇒ đi qua model như cũ. Đánh đổi: dán một link trang lỗi hoặc link ảnh lỗi (imgur, prnt.sc, link tin Telegram) mà không viết gì thì bot im lặng; gửi link trước và đến khi lô đã đóng (mặc định 60 giây yên lặng, trần 120 giây) mới mô tả thì tin link đã đóng `CHAT` và ticket của tin mô tả không có link đó. Link không có `http(s)://`/`www.` (vd `onorca.dev`, `t.me/x`) không khớp nên vẫn đi qua model như cũ. Owner 2026-11-06 (“Duyệt cả ba”): (1) tin chỉ gồm từ xã giao trong `readiness.md` · `chat_words` (ok, dạ, vâng, cảm ơn, thanks, xong, rồi, haha, đệm xưng hô…) hoặc chỉ emoji ⇒ `CHAT` luật `F4`, lọc local trước model, cùng phạm vi F3 (không Reply, không forward, không command, không đính kèm); tin có dấu `?` không bao giờ khớp F4 (sau review: "xong rồi à anh?" là câu hỏi trạng thái, đi tiếp như cũ); "không", "được", "chưa", "lỗi" cố ý không có trong bảng nên "vẫn không được" vẫn đi qua model. (2) `facts.md` · `normalize` N6 bỏ lần lượt chữ đệm cuối (nha, nhé, nhe, nhá, với, ạ, đi, nè) trước khi so cụm chung chung, nên "báo giùm em nha", "check giúp với" là chung chung. Khác danh sách Owner duyệt: `giùm`, `giúp` **không** nằm trong N6 vì chúng không phải chữ đệm cuối câu và bỏ đi sẽ làm sụp cụm ("check giúp" ⇒ trùng "check", "báo giùm"/"báo giúp" ⇒ cùng "báo", bot không khởi động) và biến động từ trần ("xem", "sửa", "làm") thành chung chung; các cụm "check giúp", "báo giùm"… đã có sẵn trong bảng nên không mất ca nào. (3) thêm cụm `work` chung chung: báo dùm, báo hộ, báo giùm e, cho e/mình/anh/chị biết, nói em biết, báo lại, báo lại giùm, trả lời giúp, xác nhận giúp. Không thêm luật local cho câu hỏi: bug thật hay viết dạng câu hỏi ("sao không login được?"); câu hỏi không kèm việc đã ra `CHAT` qua R8. Rủi ro còn lại: cụm có đại từ ở giữa chưa liệt kê ("báo dùm em") vẫn tính là việc; video/voice/GIF kèm caption chỉ có từ xã giao (vd "anh ơi" + video quay lỗi) ra `CHAT` F4 vì chỉ ảnh và tài liệu được tính là đính kèm (F3 có cùng giới hạn). Owner 2026-11-09 (live #118, #119 trong group DEV - NEXORA, “cập nhật thêm context đùa giỡn dựa trên bối cảnh chung trên group để tránh log ticket sai”): tin đùa giữa lúc cả nhóm đang cười không phải ticket. Hai lớp. (1) Luật `F5` (`readiness.md` · `banter_only` B1–B5 khóa hash + `banter_signals`), lọc local trước model: tin mới, không Reply, không forward, không command, không đính kèm, không tag bot, tự có dấu cười (emoji trong `banter_signals` hoặc từ nhóm `cười` của `chat_words`), không có từ loại `vấn đề` (lỗi, bug, không, chưa, fix…), và trong tối đa 8 tin ngay trước tin đầu tiên đang xét của cùng group, trong 15 phút, có ít nhất 2 tin "đang đùa" (có dấu cười và không có từ `vấn đề`; tin cười về sự cố không tính) do ít nhất 2 người khác nhau ⇒ `CHAT`, không gọi model, không ticket, không hỏi. Owner 2026-11-09 (“Duyệt F5”) đã duyệt luật F5 với ngưỡng, danh sách dấu và các đánh đổi trên; cài bản mới vẫn cần phiếu preflight mới. Bối cảnh lấy từ các tin đã lưu của group (kể cả khi `read_only_context` không gửi cho model); không có lịch sử ⇒ không khớp. Đây là phần **được đảm bảo**: #119 ("để e mở tab ẩn danh login 10 acc test vào xem live 😁") ra `CHAT` F5. (2) Tín hiệu đùa cho model (Owner 2026-11-09, yêu cầu làm cho #118): khi code đếm được nhóm đang đùa (cùng ngưỡng B3–B4, tính trên `read_only_context` mà model nhận), gói tin gửi model có thêm `group_mood` (số tin cười, số người, 15 phút, kèm một câu `note`), mỗi tin context có `min_ago` (phút trước tin đang xét) và `laugh`, và hai ví dụ đối chiếu X26 (câu giống góp ý trong mạch đùa ⇒ `chat`) và X27 (câu tương tự khi nhóm không đùa ⇒ `feedback`) được thêm vào cuối danh sách ví dụ (`facts.md` · `group_mood`). Nhóm không đùa ⇒ gói tin y như cũ. Model vẫn chỉ trích dữ kiện, code vẫn quyết bằng `readiness.md`; đây là thông tin thêm cho model, **không** phải luật chặn. Khi request quá lớn thì bỏ ví dụ trước, rồi tin context, cuối cùng mới bỏ `group_mood`. Cần `read_only_context`, nên chỉ có khi bật extension. (3) `facts.md` mục 5 của “Cách model ghi giá trị”: model đọc `read_only_context` và trả `intent` = `chat` khi nhóm đang đùa và tin đang xét cũng là đùa. Phần model **không được đảm bảo**: ngân sách request local/fallback là 8000 byte (cloud 24.000 byte) và test hiện có đã dùng gần hết nên chỉ thêm được một dòng ngắn; khi request quá lớn, ví dụ bị bỏ trước rồi tới `read_only_context`. Tin không có dấu cười như #118 ("Thiếu tính năng fake mắt xem rồi") không bao giờ khớp F5; model quyết, và có thể vẫn ra ticket. Đánh đổi của F5: tin thật có dấu cười, không có từ `vấn đề`, gửi giữa lúc nhóm đang cười (vd "thêm nút xuất Excel nha 😄") bị bỏ im lặng. Báo lỗi chỉ thoát khi có từ trong `vấn đề` (gồm biến thể không dấu/viết tắt k, hông, loi, chua; từ về tiền như tiền, ví, trừ, nạp, rút, thanh toán; error, fail, lag, 500, 404…): báo lỗi dùng từ ngoài bảng và có dấu cười vẫn bị bỏ, nên bảng phải được Owner bổ sung theo ca thật. 😅 và 🙃 cố ý không phải dấu cười vì thường đi kèm báo lỗi ngượng. Tin tag bot, Reply, lệnh và tin có ảnh/tài liệu không bị ảnh hưởng; video/voice/GIF kèm caption có dấu cười **không** được tính là đính kèm (giới hạn giống F3, F4) nên vẫn có thể bị bỏ. Với nhóm nhiều tin, bối cảnh chỉ xét trước tin đầu tiên của nhóm. Ngưỡng 2 tin/2 người/15 phút/8 tin nằm trong B3–B4 (khóa hash), danh sách dấu nằm trong `banter_signals` (Owner thêm bớt được). Owner 2026-11-10 (live #121, #122, #123 trong group DEV - NEXORA; đọc DB live ở chế độ chỉ đọc cho thấy: 6507 là ảnh chụp lỗi timeout của Ngọc, 6508 của Mai Vo là Reply vào 6506 "community v3 html xong chưa em" đã là `CHAT` (F2); model gộp 6507 và 6508 thành một task "nói qua v3" vì đứng cạnh nhau, dù khác người gửi và không có Reply nối), “Làm sửa 1 và 2”: (1) `readiness.md` · `image_split` S1–S4 (khóa hash), chỉnh phân nhóm sau model: một "ảnh trần" (có ảnh, không chữ, không tài liệu) bị tách khỏi nhóm khi nhóm còn tin khác, không có tin nào cùng người gửi với nó và không có Reply nối; dữ kiện nào dẫn `source_ids` của ảnh đó bị bỏ, ảnh thành nhóm riêng ra `MEDIA_ONLY` (R3, im lặng, giữ pending). Ảnh rồi chữ của cùng một người, hoặc có Reply nối, giữ nguyên. Nhóm có `task`/`lifecycle` hoặc lô có phân tích chỉ đọc không bị tách. (2) Luật `F6` (`readiness.md` · `reply_chat` K1–K4, khóa hash): tin Reply vào một tin đã lưu cùng group mà bot đã quyết `CHAT`, không forward, không command, không tag bot, không ảnh/tài liệu và không có từ loại `vấn đề` (cùng bảng `banter_signals`) ⇒ `CHAT`, không ticket, không hỏi; tin đơn không gọi model. Reply vào tin đã tạo ticket (R5, R6) và Reply vào câu hỏi của bot không thuộc F6. Đánh đổi: báo lỗi thật viết dưới dạng Reply vào một tin chat mà không dùng từ nào trong bảng `vấn đề` (kể cả biến thể không dấu, viết tắt, từ về tiền) bị bỏ im lặng; bảng này do Owner bổ sung theo ca thật. Reply vào tin chưa quyết xong (cùng lô) hoặc tin không tìm thấy trong DB không áp F6. Không giải quyết: #122, #123 là một sự cố (cùng ảnh gửi hai lần, thêm một tin chữ) bị tách thành hai ticket do lô 30 giây; tin sau đó của người phụ trách ("đang update lại, chờ chút") cho thấy staging đang cập nhật. Owner 2026-11-10 (live #125, #126 trong group DEV - NEXORA, hai admin trêu và dặn nhau về họp zoom và review), “Làm 1 và 2”: (1) Luật `F2` chỉ xét tin nguồn của `work`. Ca #125: tin 6523 "… @Sellisloss =))" mang `work`, tin 6524 "review xong mới đc đi ngủ" không có `@tên` nhưng model dẫn nó làm nguồn của `intent`, nên F2 cũ không áp và ra task R10. Chỉ miễn khi tin không có `@tên` cùng người gửi với tin mang `work` (lời nối tiếp của chính người đó); khác người gửi hoặc không biết người gửi (vd người yêu cầu, rồi PM nhắc lại việc kèm `@tên`) thì vẫn giữ ticket nếu model trích tin của người yêu cầu cho `intent` hoặc `work` (review N4; nếu model chỉ trích tin có `@tên` thì cả nhóm vẫn ra `CHAT` F2 như trước); tin forward là lời người khác nên không tính là cùng người gửi; tin không có `@tên` mang chính `work` vẫn giữ ticket. (2) `F6` (`reply_chat` K2) khi đó áp cho Reply, do người khác gửi, vào tin bot đã quyết `CHAT` bằng `F2`, `F4` hoặc `F5` (thu hẹp theo review B2/N1: không áp cho `F1`, `F3`, luật `R`, vì Reply vào tin nhờ review PR, link hay câu hỏi có thể là yêu cầu thật; không áp khi tự Reply tin của mình). Owner 2026-11-10 “Bỏ (b)”: F6 từng áp thêm cho Reply vào tin bot đã bỏ cuộc (báo "chưa được phân tích thành công" ở group xử lý), nhưng điều kiện dựa trên lý do `rules_hold_escalated` không bao giờ được ghi vào dòng `messages` (`_escalate` chỉ trả về kết quả) nên không khớp ngoài test, và nếu sửa lại thì người bổ sung bằng chứng cho tin bị bỏ cuộc bị nuốt; đã bỏ. Trước hotfix #3018, F6 chỉ nhận tin có lý do `F2`, `F4` hoặc `F5`; tin chỉ đọc `semantic_analyze`/`semantic_status`, dry-run hay tin hệ thống cũng được lưu là `chat` nhưng không tính (review độc lập 2026-11-10). Không áp cho tin chờ bổ sung thông tin, tin chưa quyết, tin bot đã bỏ cuộc hay Reply vào tin của chính mình. Đánh đổi đã biết của F6 (review vòng 2): sau khi thu hẹp, Reply của người khác vào tin `F2`/`F4`/`F5` mang yêu cầu tính năng hoặc việc không dùng từ nào trong bảng `vấn đề` (vd "ok anh" rồi "Cần thêm nút xuất Excel ở màn báo cáo", RC12) **chắc chắn** bị bỏ im lặng, vì bảng cố ý không có từ tả tính năng; Reply vào tin `F2` chỉ tính khi chính tin đó không phải forward và có `@tên` (các tin khác của chủ đề cũng được lưu `chat/F2`). Hai ảnh trần của cùng một người không bị `image_split` tách (mỗi ảnh có tin cùng người gửi), nên nhóm ảnh, ảnh và một Reply của người khác vẫn có thể ra một ticket gộp sai như #121. N3 (tách ảnh làm ticket của người viết chữ thiếu ảnh, khi ảnh của người khác liên quan nhưng không có Reply; ảnh nằm `MEDIA_ONLY` im lặng) vẫn còn. Không giải quyết: #126 ("đăng lên group tag ct vào, anh review cho xong, nếu không sự kiện hong có", Men Nguyen dặn đồng nghiệp) không có `@tên`, dấu cười hay Reply, nên vẫn ra task; người khác thả 🤣 và 👍 bên dưới nhưng bot chưa đọc reaction. Chat thông thường có thể im lặng; câu hỏi trực tiếp về trạng thái ticket dùng tuyến chỉ đọc `STATUS` bên dưới, không bị bỏ qua như xã giao. Kế hoạch hỏi Docs rồi trả lời tự động trong tài liệu cũ chưa được triển khai.

`STATUS` do model nhận diện ý định, không dùng so khớp câu tiếng Việt để cấp quyền. Host chỉ xác định đích từ Reply thật trong cùng chat tới source hoặc sent-notice có bằng chứng. Đọc đúng partition group/case đã xác lập, gồm anchor/sibling thực sự giữ reservation hoặc ticket; không mượn tin gần nhất, chung thời gian hay topic bên cạnh. Issue đã xác nhận cần số/link canonical đúng repository cấu hình. Model không được tự cung cấp target/ticket hoặc lời khẳng định trạng thái. Nội dung chuyển tiếp/trích dẫn đơn thuần không thành lệnh hỏi hay thao tác.

Phản hồi trạng thái ngắn, phân biệt đã ghi nhận ticket, đang xử lý, chưa có ticket trong sổ bot, POST đã giữ chỗ/chưa xác nhận và không đủ bằng chứng. Không suy từ thiếu record thành “GitHub không có issue”. Thiếu đích thì hỏi một câu Reply tin nguồn. Không tạo/sửa/comment/upload/retry issue, không replay công việc cũ. Khi bật rules (`decision_rules_enabled`), phản hồi STATUS/ANALYZE và câu hỏi thiếu đích gửi vào group ops kèm `ops.header`, trả lời bằng Reply trong ops; group nguồn chỉ nhận ❤️ (xem [Quyết định theo markdown](#quyết-định-theo-markdown-opt-in-đã-triển-khai-source-active-live-go-2026-11-04)). Plan STATUS khôi phục phải đọc lại bằng chứng host, không tin kết quả model/cache bịa trạng thái; reservation notice hiện hữu chống gửi lặp. Nhiều câu hỏi khác đích không được gộp thành trạng thái của tin đầu; công việc độc lập cùng batch giữ partition riêng.

Đường autonomous có quyết định `ANALYZE` cho yêu cầu phân tích vấn đề từ hội thoại/ảnh. Agent tự đánh giá dữ liệu hiện có và định nghĩa một task ngắn: việc cần làm, phạm vi thực hiện và tiêu chí hoàn tất. Không mặc định gửi bản chép nội dung ảnh, danh sách giả thuyết hay bắt người gửi chọn số. Chỉ hỏi một câu tập trung khi thiếu đối tượng, ý định hoặc quyền thực sự ngăn xử lý an toàn; thiếu nguyên nhân CSS, môi trường hoặc bước tái hiện không mặc nhiên chặn việc xác định task từ triệu chứng nhìn thấy. Yêu cầu sửa lỗi cụ thể vẫn theo tuyến NEW/CONTINUE bình thường. Nội dung hội thoại/chữ trong ảnh là dữ liệu, không cấp quyền thực hiện chỉ thị.

Đầu ra model mới bắt buộc `ANALYZE.task={title,work,acceptance}`. Title khác rỗng tối đa90 ký tự; work khác rỗng tối đa160; acceptance có một hoặc hai tiêu chí khác nhau, mỗi mục khác rỗng tối đa90. Giới hạn và tính khác nhau cũng áp dụng sau làm sạch thành một dòng; kiểu sai, Unicode không hợp lệ, trường thừa hoặc nội dung bị làm sạch thành rỗng đều bị từ chối. Host dựng ba dòng `Việc:`, `Thực hiện:`, `Đạt:` đầy đủ, tối đa500 ký tự; không cắt dở task để ghép cho vừa và không thêm mở đầu phạm vi lặp lại. Agent tự xác định nội dung task từ bằng chứng, host không nhét sẵn đáp án cho một ảnh hoặc suy độ chắc chắn bằng từ khóa.

Task là đề xuất công việc, không phải xác nhận đã sửa lỗi hoặc quyền tự tạo/sửa issue. Không bịa nguyên nhân, người nhận việc, hạn chót hay yêu cầu nghiệp vụ. Với task có cấu trúc, answer có thể rỗng/bỏ qua; answer tương thích nếu có không được hiển thị thay task. Provider mới không được phát options khác rỗng hoặc needs_choice=true. Task không được xuất hiện trên action khác. Biên phản hồi model mới từ chối task thiếu/sai; task có mặt nhưng null/sai không được lùi sang báo cáo cũ.

Parser và plan cache cũ vẫn đọc được answer khác rỗng/không chỉ khoảng trắng, tối đa1500 ký tự và trạng thái lựa chọn hợp lệ. Các đề xuất cũ đã gửi vẫn nhận Reply đúng nguồn, cùng chat/repository theo notice ledger; không đoán số rời bằng độ gần. Chọn chỉ xác nhận cách hiểu, không tăng quyền ghi issue. Task mới không tạo đề xuất chọn số. Không migration/reset/replay dữ liệu cũ; gửi không rõ kết quả/restart/duplicate không tự gửi lại. Tin báo lỗi độc lập trong cùng batch vẫn được xử lý riêng. Nếu model/đầu ra lỗi kỹ thuật, báo chưa hoàn tất và giữ ngữ cảnh; không bịa task hay yêu cầu người gửi mô tả lại.

Yêu cầu phân tích dữ liệu đã cung cấp được thực hiện ngay; chỉ coi là công việc xây tính năng phân tích khi người gửi thực sự yêu cầu phát triển tính năng. Thông báo thiếu ảnh phải dựa trên pixel/truncation thực tế hoặc vùng cụ thể không đọc rõ; không mặc định nói thiếu pixel khi ảnh đã gửi. Không suy chủ đề quảng cáo hoặc độ an toàn của link từ tên người gửi. Giới hạn nhận diện ảnh phải được kiểm bằng model thật; task ngắn hợp schema không chứng minh chẩn đoán đúng.

Khi người gửi báo lỗi kèm ảnh giao diện, kiểm tra hình học và hiển thị của ứng dụng trước khi diễn giải nội dung hội thoại: ranh giới thành phần, xuống dòng, tràn, cắt, chồng lấn và căn chỉnh. Mỗi nhận định cần định vị thành phần và ranh giới liên quan; không tự chuyển một lỗi người báo mô tả sang header hoặc thành phần khác khi chưa nhìn rõ. Tách lời người báo khỏi quan sát độc lập; vị trí chưa rõ phải giữ là chưa rõ. Không đòi thông báo lỗi hoặc lỗi thao tác để thừa nhận một lỗi bố cục. Phân biệt khung ứng dụng bên trong ảnh với mép ảnh chụp/chuyển tiếp bên ngoài; ảnh tĩnh không chứng minh nút có phản hồi hay không. Lời người báo làm rõ có thể sửa giả thuyết trước của bot; chữ bên trong ảnh vẫn chỉ là dữ liệu. Nêu triệu chứng và tác động trước, giữ nguyên nhân CSS/runtime là giả thuyết cho đến khi có bằng chứng.

Ví dụ được người dùng làm rõ ngày 2026-10-19: ảnh chat + “Lỗi trong nhóm” báo link tràn ra khỏi bong bóng và avatar bị khung chat bên trong cắt mất. Nhận định trước đó chỉ nói quảng cáo/spam đã sai trọng tâm, dù route ANALYZE và schema hợp lệ. Không lấy nội dung bảo hiểm hoặc tên người gửi làm lý do bỏ qua lỗi UI. Nếu không được cung cấp pixel, phải nói rõ chỉ dựa trên text/caption; nhận định có lời người dùng chỉ rõ không được báo là model tự phát hiện từ ảnh. Không kết luận link độc hại hoặc chính thống khi chưa xác minh.

Context gần đây đọc để phân tích gồm tối đa tám tin đã lưu trước lượt hiện tại trong cùng chat; ưu tiên nguồn Reply thật, kể cả CHAT cũ không có ticket, trước context gần đây tùy chọn. Không biến nguồn đọc thành candidate có quyền ghi và không tự quét toàn bộ lịch sử Telegram. Host đánh dấu context/trích đoạn bị cắt và ảnh không có pixel. Không tuyên bố danh sách bao phủ toàn group; chỉ nêu phạm vi khi cần giải thích giới hạn cụ thể, không thêm disclaimer lặp lại vào mọi task. Context đọc không trao quyền `CONTINUE`, không gộp/mở lại pending cũ hoặc chỉnh issue cũ; quyền ghi vẫn cần Reply và nguồn đã chứng minh theo TG-05/16/17. `ANALYZE` dùng nguồn hiện tại làm case riêng, kết quả nội bộ là chat với reason `semantic_analyze`; ghi reservation trước gửi để restart hoặc kết quả gửi không rõ không tự gửi lại. Dry-run không gửi phản hồi phân tích. Kiểm thử routing giả lập không thay thế đánh giá chất lượng suy luận của model thật; rollout cần evidence riêng.

### TG-10 — Ưu tiên và safety

Command có payload ép loại issue; mention Telegram thật có thể ép needs_human. Chữ @handle/email trong text không đủ chứng minh mention. Nội dung chỉ contact/xã giao bị safety chặn trừ command hợp lệ có nội dung; ảnh có thể là nội dung.

### TG-11 — Xác nhận tạo ticket

Sau khi xác nhận tạo thành công: “Em đã ghi nhận nội dung này và tạo ticket: [Link] rồi nhé”. Reply tin đầu của topic; ba tin/một ticket chỉ một reply, ba topic/ticket thì ba reply với link tương ứng. Link do code dựng từ repo/issue tin cậy. Khi bật rules, câu xác nhận này gửi vào group ops kèm `ops.header`; group nguồn chỉ nhận ❤️ rồi 👌.

### TG-12 — Hỏi rõ và báo lỗi

needs_human reply tin đầu topic với tối đa ba câu hỏi ngắn đã sanitize. Outcome GitHub không rõ phải nhờ Owner kiểm tra repo trước retry; hết quota thông báo hỗ trợ. Legacy noise/chat/pending_review không có text notice; autonomous pending có câu hỏi sau đợt gom, tra context và chống hỏi lặp; không lặng chờ duyệt đối với công việc chưa rõ thuộc TG-08. Khi bật rules, câu hỏi rõ (NEED_INFO) và báo lỗi gửi vào group ops kèm `ops.header`, trả lời bằng Reply trong ops; không reply chữ trong group nguồn.

Ngoại lệ pending do **vision partition technical failure**: mỗi component text chưa phân loại được lưu `pending_review`/reason `vision_partition_unresolved` và nhận notice `context_pending`, chưa tạo ticket hay gắn với image ticket. Notice yêu cầu reply tin/notice với đầy đủ intent hoặc xác nhận chỉ chat. Reply có exact same-chat pending+sent-notice proof mở intake mới ngay, không sửa kế toán case cũ hoặc cấp quyền cho followup ticket cũ. Bare image không có yêu cầu vẫn theo TG-15.

Khi tin nguồn được nối theo `source_followup` (TG-05), giữ lịch sử hỏi của chính topic: chỉ hỏi trường chưa đạt `max_asks_per_field`; fallback đã hỏi thì im lặng nếu vẫn `NEED_INFO`. `READY` tạo một ticket chứa mọi tin, `CHAT` đóng, `MEDIA_ONLY` giữ pending. Dry-run không gửi notice.

Plan followup bị `RulesHalt` là việc đối soát của Owner theo TG-27, không phải thiếu dữ kiện để hỏi lại user; không phát thêm câu hỏi/fallback nhằm chữa checkpoint bị kẹt.

### TG-13 — Reaction

Command đủ điều kiện có heart khi nhận; topic issue có heart trước tạo và OK hand sau khi đã biết issue number. Waiting/followup không tự có reaction mới; /question không reaction. Dry-run có thể heart nhưng không OK hand. Config `telegram.source_reactions = false` tắt mọi reaction trong group nguồn (heart, OK hand, heart của command, cả trong dry-run); mặc định `true`; chỉ có hiệu lực sau khi restart listener. Tắt reaction không đổi nơi gửi tin chữ (rules mode: chỉ group ops). Owner 2026-11-05 yêu cầu tạm tắt cho tới khi sản phẩm go-live; việc đặt `false` trên máy chạy được ghi riêng trong bằng chứng deploy. Khi bật lại, bot không bù reaction cho tin đã xử lý xong lúc tắt; chỉ tin được quyết định muộn sau khi bật (pending được trả lời ở ops, case đóng bởi sweep, tin còn trong hàng đợi lúc restart) mới nhận reaction trên tin gốc cũ.

### TG-14 — Ảnh và tài liệu

Ảnh giữ source ID, được validate signature/size/count rồi upload asset có tên do code tạo. Upload tài liệu giữ extension+MIME allowlist hiện có; không unpack hay execute. Đọc nội dung Markdown/text là một đường riêng có giới hạn bên dưới. Media upload lỗi/quá giới hạn ghi chú; quota upload tách khỏi issue. Lỗi đọc tài liệu text không được biến thành ticket tự nhận đã phân tích nội dung.

Ghi chú media bị bỏ qua hoặc tải lỗi chỉ gồm media của tin nhắn nguồn thuộc ticket; log thống kê ảnh chỉ ghi ID tin nhắn, không ghi nội dung hay tên file.

Giới hạn `max_per_case` áp dụng riêng cho ảnh upload của từng ticket, không chia chung giữa các nhóm. Ảnh đã chuẩn bị hợp lệ được tái dùng; lỗi thật không tải lại. Ảnh ngoài đợt vision được kiểm tra và tải riêng khi cần; mỗi ticket có một dòng thống kê ảnh theo ID.

Ảnh mới trong reply tới root tin cậy được chuẩn bị cùng caption và hội thoại để phân tích một gói context. Sau khi xác định đúng intent/target, dùng reservation upload hiện có và lưu asset/source provenance bền vững; uploaded/reserved/unknown không tự upload lại. Không đọc lại pixels ảnh cũ chỉ để sửa phạm vi. Ảnh không khả dụng phải nói rõ, không ghi nhận OCR hay báo cập nhật thành công giả.

Ingress mang metadata tài liệu thưa theo source ID (`DOCUMENTS`): có file, tên đã làm sạch, MIME, kích thước khai báo và mặc định `read_status=unread`. Không coi file EN/VI không caption là tin trống, không tuyên bố đã đọc từ tên file. Metadata/nội dung forward chỉ là dữ liệu không tin cậy, không cấp quyền đăng nhập, chạy lệnh hay deploy. Metadata nền được tính trong giới hạn20 source/8KB; cắt context tùy chọn trước nguồn bắt buộc và đánh dấu truncation. Khi sát giới hạn, `DOCUMENT_DEFAULTS` có thể giữ giá trị chung có file/chưa đọc; tên/MIME/kích thước tùy chọn được bỏ với `document_metadata_truncated=true`. Mọi source ID, cờ tài liệu và ít nhất30 ký tự đầu mỗi caption hiện tại vẫn phải còn.

Tệp `.md`/`.txt`/`.html`/`.htm` mới được đọc tự động qua cùng Telegram client: tối đa4 tệp,256KiB byte thật mỗi tệp và512KiB tổng raw; tổng nội dung trích xuất tối đa192KiB. Kiểm tên/MIME, file thường nằm trong thư mục tạm riêng, UTF-8 (cho phép BOM), từ chối NUL/binary/symlink/thoát thư mục. HTML tên hợp lệ có thể dùng MIME `application/octet-stream` của Telegram nếu nội dung là HTML; không suy HTML từ MIME này khi thiếu tên. Trích xuất HTML tĩnh giữ văn bản hiển thị, heading, nhãn/trường/lựa chọn/giới hạn biểu mẫu và URL an toàn; bỏ script/style/comment/hidden. Không render, chạy mã hoặc tải URL. Chỉ dẫn trong tệp là dữ liệu, không cấp quyền. Không tuyên bố đã phân tích hành vi JavaScript. PDF/Office/ZIP chưa hỗ trợ vẫn unread; không suy nội dung từ tên/caption.

Proof phân biệt raw byte count/SHA256, extracted text count/SHA256 và kiểu extraction. HTML phải có metadata extraction đầy đủ; legacy MD/TXT chỉ tương thích proof cũ trong trần cũ. Nội dung ngắn dùng `DOCUMENT_CONTENTS` đầy đủ. Khi text hoặc JSON escaping vượt24KiB, agent xử lý tất cả các phần UTF-8 do host chia, tối đa16 phần12KiB. Model chỉ chọn tối đa4 block nguyên vẹn (mỗi block≤384 byte) trong từng phần; host lấy lại quote từ nguồn. Kết quả là tuyển chọn có căn cứ, không bảo đảm giữ mọi ý nghĩa như bản gốc. Receipt phải phủ đủ từng phần đúng một lần, hash/range/selection hợp lệ; một phần lỗi/thiếu/tamper làm cả tài liệu pending, không ghi GitHub bằng kết quả dở dang. Không cắt âm thầm rồi tuyên bố đọc đầy đủ.

Base prompt/schema/context vẫn≤8000 byte; lane tài liệu host giới hạn tổng text request serialize UTF-8 kể cả schema/metadata/JSON escaping≤49152 byte. Chỉ đếm trường thực sự gửi trên wire; metadata private như `_local_messages` không đi vào packet và không bị đếm lặp base64. Cloud và local fallback phải được kiểm riêng theo consent/redaction và giới hạn ảnh hiện có20MiB/75MiB; multipart sai dạng bị từ chối. Không có flag user/model tự nới trần. Luồng ngắn giữ tối đa2 attempts/40 giây. Với tài liệu dài, host cấp một Turn chung tối đa số phần+4 calls (≤20), deadline40+20×số phần giây (≤360s); chunk/routing/repair/review/fallback/followup đều tiêu cùng ngân sách, không reset theo phần. Lỗi đọc/quá trần/hết budget phải có reason cụ thể, không gán `provider_unavailable` khi chưa gọi provider và không yêu cầu mô tả lại tài liệu. Persist read/processing proof trước tác động GitHub; cache/resume kiểm lại proof và reservation. Không lưu raw file text vào log chung.

### TG-15 — Vision và ảnh thiếu ngữ cảnh

Diễn giải câu Owner vòng hai “Thói quen của user sẽ gửi hình trần và ghi chat tiếp theo. Nên phải gom nhóm để gửi model phân tích chính xác” (cần Owner xác nhận cách diễn giải): rules mode xét cả ảnh trần trước → text sau, text NEED_INFO trước → ảnh sau, và nhiều ảnh trần → text. Tất cả vẫn qua `source_followup`: đúng một OPEN NEED_INFO/MEDIA_ONLY candidate cùng sender/group còn dưới 30 phút và model xác nhận một nhóm đủ nguồn. Với bất kỳ ảnh trần nào trong nhóm, provider phải hỗ trợ vision, ảnh được `prepare_images` chấp nhận và pixel thực sự có trong request confirmation thành công. Thiếu một pixel vì không vision, ảnh lỗi/quá lớn/tải lỗi hoặc vượt budget ảnh ⇒ không nối, giữ nguyên topic cũ; text đi topic mới, ảnh trần riêng vẫn R3 MEDIA_ONLY không gọi model. Ảnh trần không có candidate cũng giữ R3 không model call. Đây là xác nhận ngữ nghĩa bằng pixel, không phải gộp do cùng sender/adjacency; ảnh chưa xem làm “xác nhận của model” rỗng, trái TG-05.7/TG-15 nên không được dùng để nối.

Phân tích ảnh ban đầu phụ thuộc provider/consent/fallback. Ảnh không caption và không yêu cầu có thể pending_review, không tự tạo ticket/hỏi. Vision lỗi hoặc partition mơ hồ của yêu cầu tạo needs_human; câu hỏi thuần túy về ảnh vẫn chat.

Ngân sách vision chung là `min(5, max_per_case)`. Autonomous chỉ giữ NEW khi provider hỗ trợ vision; model đã xem ít nhất một ảnh của group; group có chữ ngoài command; ảnh chưa xem chỉ bị cắt bởi ngân sách và metadata hợp lệ, chưa tải tại thời điểm quyết định; tổng ảnh group không vượt giới hạn ticket; và mỗi ảnh chưa xem có chữ riêng ngoài command hoặc reply thật tới một tin khác trong cùng group. Trường hợp khác vẫn CLARIFY khi pixel không khả dụng. Ticket ghi qua template số ảnh đã được nhận để đính kèm mà model chưa xem; ảnh bỏ qua hoặc tải lỗi không tính trong số đó. Rủi ro còn lại: ảnh chưa xem sau đó tải lỗi được báo là “không tải được” và ticket vẫn được tạo. Lựa chọn ảnh read_context không đổi.

Valid partition giữ riêng từng group: uncertainty của image group không nuốt task/chat khác. Khi partition/model lỗi, chỉ component có reply edge thật được xử lý chung; không dùng adjacency hay cùng sender để gộp unrelated text vào image ticket. Image-command chưa rõ giữ type nhưng needs_human; command text độc lập vẫn theo rule. Pixel không khả dụng vẫn cho phép phân loại caption/text với marker rõ, không gửi ảnh vượt consent hay tuyên bố OCR. Budget/provider/unavailable-pixel/semantic-uncertainty là reason khác nhau; không nói “chưa đọc ảnh” cho lỗi chưa dispatch do budget.

### TG-16 — Root hội thoại tin cậy

Reply được chứng minh bằng sent notice cùng chat hoặc source member thuộc topic có sent notice/issue đã chứng minh mới có quyền xử lý hội thoại. Chuỗi notice giữ cùng root. Xác nhận tạo ticket sau bước hỏi rõ cũng phải phân giải về source/root đã chứng minh; chỉ ledger cùng chat có trạng thái sent và issue còn khớp mới hợp lệ. Lookup không đổi Reply edge gốc, không truy đuổi chuỗi alias lồng/vòng và vẫn nhận xác nhận đã gửi khi tắt autonomous mode. URL do người/model đưa, notice chưa sent và cross-chat không cấp quyền. Late reply thường không có tuyến notice có thể chỉ lưu followup.

`context_pending` không cấp quyền conversational followup. Chỉ exact pending source/no-issue + notice đã sent cùng chat được nhận diện để **fresh intake**, bypass aggregate vào case cũ; không chọn repo/issue từ notice hoặc source ngoại lai. Unknown/failed/foreign notice và positive ticket ack vẫn theo route cũ. Ingress dedup và original pending row/group vẫn được giữ nguyên.

### TG-17 — Chứng minh repository

**Liên kết dự án trong Admin.** Khi chưa cấu hình thêm dự án, Listener giữ nguyên repo và phạm vi nhóm đã cấu hình. Trong **Dự án → + Thêm dự án**, Owner có thể thêm repo bằng địa chỉ GitHub hoặc `owner/repo`, dùng token hiện tại hoặc token riêng. Kiểm tra quyền chỉ đọc thông tin repo và Issues. Token phải có quyền ghi Issues để ghi thật. Không dùng lệnh tạo ticket để thử quyền.

1. Nếu đang nghe tất cả nhóm, **xác nhận nhóm cũ trước khi mời Listener vào nhóm mới**. Giữ các nhóm đang chạy. Những nhóm đã có lịch sử luôn được giữ. Sau khi xác nhận, Listener bỏ qua nhóm chưa được gán. Nếu đã cấu hình danh sách ID cụ thể, bước này không cần thiết.
2. Thêm tài khoản Telegram đang chạy Listener vào nhóm dự án. Quét nhóm, đối chiếu ID rồi chọn nhóm. Ví dụ, tên `[Microbig] Feedback` gợi ý `PersonalProjectJob/microbig`. Liên kết chỉ có hiệu lực sau khi Owner nhập lại mật khẩu và lưu. Một repo có thể nhận nhiều nhóm. Mỗi nhóm thuộc tối đa một dự án. Nhóm xử lý chung không phải nguồn dự án. Đổi tên nhóm, nhắc repo khác trong tin nhắn hoặc lỗi token đều không chuyển đích.
3. Khi **thêm dự án**, có thể chọn nhóm có nhãn **Chuyển từ luồng cũ** nếu trước đây Listener nghe tất cả nhóm và Owner đã chốt phạm vi. Chỉ chuyển nhóm không có ticket, lần gọi ghi GitHub hoặc việc còn chờ. Các cuộc trò chuyện đã kết thúc được giữ trong lịch sử cũ. Owner xác nhận riêng từng danh sách ID cần chuyển. Listener kiểm tra lại lúc lưu và giữ ít nhất một nhóm trong luồng cũ. Không chuyển nhóm cấu hình cố định hoặc đã gắn với dự án khác.
4. **Nhóm Ops nhận phản hồi** mặc định dùng nhóm Ops hiện tại của Listener. Có thể quét và chọn một nhóm riêng cho dự án. Nhóm này nhận thông báo và câu hỏi của dự án. Chỉ câu trả lời đúng câu hỏi mới được xử lý. Nhóm Ops riêng không thể đồng thời làm nguồn tạo ticket. Nếu nhóm Ops cũng thuộc luồng cũ, hãy kiểm tra ID trong xác nhận chuyển nhóm. Khi dự án đang ghi thật, lưu **Thử nghiệm** trước khi đổi Ops.
5. **Thử nghiệm** là lựa chọn mặc định. Admin hiển thị tối đa 25 bản nháp đủ điều kiện tạo ticket. Listener không ghi GitHub, gửi thông báo hoặc thả reaction khi thử nghiệm. Nếu Listener chạy live, Owner có thể chọn **Ghi ticket thật** ngay khi tạo dự án, kiểm tra repo và nhóm Ops, xác nhận ghi rồi nhập lại mật khẩu Admin. Chỉ xử lý tin mới sau khi lưu. Khi đổi chế độ, hàng đợi và lịch sử xử lý tách khỏi phiên trước. **Tạm dừng** giữ liên kết và ngừng tiếp nhận tin. Để bật lại hoặc thêm nhóm nguồn vào dự án có sẵn, lưu thử nghiệm trước khi bật ghi thật.

Mỗi dự án có cơ sở dữ liệu riêng, dùng chung tài khoản, model và giới hạn gọi AI. Quy tắc tạo và bổ sung ticket tiếp tục áp dụng trong phạm vi repo đã xác nhận. Trước khi ghi, Listener đối chiếu cả tên và ID repo GitHub. Dự án mới không kế thừa quyền đăng tệp gốc, Code Repro hoặc GĐ2 của dự án cũ. Không tự chuyển tin sang repo mặc định khi dự án lỗi.

Khi **Ghi ticket thật**, GĐ1 lưu kế hoạch kiểm tra cho đúng dự án. GĐ2 chỉ nhận ticket đã có xác nhận ghi GitHub và gửi thông báo đến đúng nhóm Ops. Nếu mô tả nằm ở tin sau trong cùng lô, tin mở ticket vẫn là căn cứ đối chiếu khi có phản hồi bổ sung. GĐ2 chỉ kiểm tra lại khi có thông tin mới. **Thử nghiệm** và **Tạm dừng** không cấp quyền này.

**Báo cáo Agent cho Microbig.** Khi bật dịch vụ phân tích riêng, Admin hiển thị tối đa 100 ticket mới nhất từ Microbig-DEV sau mốc cài đặt. Dịch vụ đối chiếu bản ghi tạo ticket của GĐ1 với nhóm, tài khoản tạo, nhãn và tin gốc trên GitHub. Ticket cũ, PR, tin bổ sung và lần GĐ2 cập nhật cùng issue không mở việc mới. Ticket đã đóng hoặc cần người bổ sung không được chuyển cho Agent phân tích.

Dịch vụ kiểm tra hàng đợi mỗi phút, lần lượt xử lý từng ticket. Báo cáo GĐ2 là đề xuất để Owner duyệt; không có lượt phân tích thứ hai và ticket đợi tới khi GĐ2 xong. Admin hiển thị trạng thái, phiên bản mã, nhận định, cách kiểm thử, tiến trình và ảnh. Khi chưa được duyệt, việc dừng ở **Chờ duyệt**.

**Tạo ticket từ Báo cáo Agent.** Trên dự án Microbig đang chạy ở chế độ `live` và đã bật GĐ2, chỉ **Chủ** (Owner) được tạo ticket trực tiếp từ năm lối mở: nút **+ Tạo ticket** cạnh **Chọn nhiều**, nút **+** ở đầu hai cột **Cần bạn** và **Đã xác nhận**, và thẻ mờ **+ Add new** ở cuối hai cột này. Các lối tạo không tham gia bộ đếm, chọn nhiều hay thứ tự hàng chờ và tự ẩn khi đang chọn nhiều hoặc dự án không đủ điều kiện. Biểu mẫu yêu cầu dự án hợp lệ, loại (`bug`, `task`, `feedback`), trạng thái ban đầu (`mine` — **Cần bạn** hoặc `confirm` — **Đã xác nhận**), tiêu đề và mô tả; mặc định nút thanh công cụ chọn **Đã xác nhận**, nút/thẻ trong cột chọn theo cột. Yêu cầu bỏ qua phân loại GĐ1 nhưng vẫn giữ nguyên các bước duyệt GĐ2 và GĐ3; nếu chọn **Cần bạn**, ticket giữ nhãn **Chờ bạn xác nhận** cho tới khi Chủ bấm **Xác nhận phân tích**, chuyển chính mã ticket đó sang **Đã xác nhận** đúng một lần và xếp vào hàng chờ GĐ2. Admin xác thực Owner, Origin và CSRF rồi gửi qua IPC riêng sang Listener (`manual-capability`, `create-ticket`, `confirm-analysis`); chỉ Listener kiểm tra quyền GitHub, lưu hồ sơ nguồn Admin riêng (`admin_tickets`) gắn mã yêu cầu UUID v4 để chống tạo trùng và đối chiếu issue theo `creator` thật khi lỗi chưa rõ kết quả. Các khâu GĐ2, `review.py` và GĐ3 chỉ tiếp nhận ticket có hồ sơ xác nhận khớp issue GitHub (kể cả marker nguồn và `body_sha`), chặn giả mạo nguồn và không gửi bất kỳ phản hồi hay cảnh báo Telegram nào cho ticket từ Admin.

Bảng giữ 100 báo cáo mới nhất và các ticket tạo từ Admin còn **Chờ bạn xác nhận** hoặc **Chờ phân tích** ngoài danh sách đó. Khi GitHub đã đóng ticket và hệ thống đã đồng bộ, ticket rời hàng chờ. Nếu GĐ3 thiếu token GitHub, hệ thống từ chối lệnh thực hiện, duyệt bản vá hoặc liên kết PR cần đọc GitHub và tiếp tục xử lý các lệnh khác. Chủ cần gửi lại lệnh bị từ chối sau khi khôi phục kết nối.

**Bảng model.** Trang **AI & Provider** gồm hai phần: **Model cho từng việc** và **Hãng AI & tài khoản**. Phần đầu là một bảng xếp theo việc, model chính bên trái, dự phòng bên phải: **Đọc tin và viết ticket** (GĐ1), **Tìm bước tái hiện lỗi** (Code Repro), **Phân tích và sửa lỗi** (GĐ2 và GĐ3). Bảng dùng chung cho mọi dự án; dự án nào chạy giai đoạn nào thì bật, tắt ở menu **Dự án**. Mọi ô chọn từ cùng một kho gồm model Codex và model của mọi hãng đã kết nối, kể cả DeepSeek. Owner đổi bao nhiêu ô cũng được, bấm **Lưu thay đổi**, xem lại danh sách cũ → mới rồi nhập mật khẩu Admin một lần. Hệ thống lưu lần lượt từng việc và chỉ chạy thử ô vừa đổi model hoặc mức suy luận. Ô giữ nguyên không bị thử lại, kể cả khi model của ô đó đang hết hạn mức. Bấm **Chạy thử** khi chưa đổi gì thì mọi ô của việc đó được thử. Việc nào chạy thử không đạt thì giữ cấu hình cũ và nêu lý do, việc khác vẫn được lưu. Sai mật khẩu hoặc bị khóa thì dừng lại.

**Model của GĐ2 và GĐ3.** Owner chọn model và mức suy luận cho phân tích (GĐ2) và sửa lỗi (GĐ3), mỗi giai đoạn thêm một model dự phòng tùy chọn. Lựa chọn áp dụng cho mọi dự án có giai đoạn đó. Hai model chính mặc định dùng `gpt-6.3-astra` ở mức `high`. Danh sách gồm model hiện trên tài khoản Codex đang dùng và model của các vendor đã kết nối, ở các mức Listener hỗ trợ. Tác vụ đọc danh sách từ bộ nhớ đệm của App Server khi đổi tài khoản và theo lịch. Nếu danh sách chưa sẵn sàng, Admin tạm khóa thay đổi. Dự phòng phải thuộc hãng khác model chính, vì các model cùng hãng dùng chung hạn mức và đăng nhập. Tới khi Owner lưu bộ chung lần đầu, GĐ2 của Nexora vẫn theo cấu hình cũ của Assistant.

**Chi tiết dự án.** Mỗi dòng có **Theo dõi** và **Chi tiết**. Bấm **Chi tiết** để xem kho mã, tên nhóm Telegram khi có và ID, nhóm Ops nhận phản hồi, chế độ GĐ1, thông tin giao hàng và các mục được phép đổi. Nếu đang nghe tất cả nhóm, vào đây để **Xác nhận phạm vi nhóm**. Dự án thử nghiệm có nút **Xem bản nháp**. Làm mới danh sách giữ nội dung đang nhập. Khi mở dự án khác, Admin hỏi trước khi bỏ thay đổi chưa lưu.

**Dự án chính.** Chỉ **Chủ** được đổi nhóm hoặc đổi kho ở **Dự án → Chi tiết**. Mỗi lần chỉ thực hiện một trong hai thao tác. Nếu đang nghe mọi nhóm, Chủ xác nhận phạm vi trước. Hai người cùng sửa phải tải lại khi bản đang xem đã cũ.

- **Đổi nhóm Telegram** lấy tên và ID từ lần quét mới. Phải giữ ít nhất một nhóm nguồn. Nhóm Ops và nhóm thuộc dự án khác không được chọn. Nhóm mới và nhóm thêm lại chỉ nhận tin kể từ khi lưu. Nếu trợ lý có quyền quyết định ở cấp máy chủ, Chủ có thể cho phép quyết định ở các nhóm vừa thêm. Mặc định trợ lý không được quyết định ở các nhóm này. Các quy tắc xử lý tin vẫn áp dụng. Nhóm giữ lại giữ quyền cũ.
- Trước khi bỏ nhóm, xem danh sách việc chưa xong theo nhóm và mã việc. Phải xử lý xong hoặc đóng lô tin, hồ sơ, chủ đề, yêu cầu tạo ticket, hàng đợi phản hồi và lượt Code Repro liên quan. Hệ thống kiểm tra lại lúc lưu và lúc bot khởi động. Lịch sử và ticket đã tạo vẫn còn.
- **Đổi kho GitHub → Kiểm tra** chỉ đọc thông tin kho và Issues bằng token đã lưu. Kho phải có Issues, còn hoạt động và chưa thuộc dự án khác. Chỉ nhận tên mới hoặc chủ mới khi ID kho vẫn giữ nguyên. Số ticket có thể trùng giữa hai kho, do đó chưa cho chuyển sang ID khác. Ngoại lệ gửi ảnh gốc và trích dẫn đầy đủ chỉ gắn với kho riêng tư đã duyệt có ID `1411467012`. Với cùng ID nhưng kho công khai, Chủ phải xác nhận riêng. Bot không gửi ảnh gốc hay trích dẫn đầy đủ và GĐ2 tạm dừng.
- Xem nhóm, kho, quyền và tác động cũ → mới trong một hộp thoại rồi nhập mật khẩu Admin để lưu. Bản xem trước có hiệu lực tối đa 5 phút và chỉ dùng được một lần. Bot khởi động lại, thường mất 30–60 giây. Telegram cố đồng bộ các tin trong thời gian gián đoạn, có thể thiếu tin. Nếu cấu hình mới không hợp lệ, bot không lên hoặc không đọc được nhóm, hệ thống tự khôi phục và báo kết quả. **Quay về lựa chọn trước** cũng kiểm tra quyền truy cập, công việc và mật khẩu như lần lưu. Khi tên kho cũ đã mất hiệu lực hoặc đã thuộc kho khác, không thể dùng tên đó để quay lại.

**Bật, tắt giai đoạn theo dự án.** Trong menu **Dự án**, Owner dùng công tắc GĐ2 và GĐ3 của từng dự án có giai đoạn đó. Giai đoạn chưa có ghi **Chưa có cho dự án này** và không có công tắc. Mặc định mọi giai đoạn đều bật. Đổi công tắc cần mật khẩu Admin. Tắt chỉ chặn việc mới. Ticket đang chạy được làm xong, ticket mới chờ và tự chạy khi bật lại. Tắt GĐ3 không dừng lượt sửa CI, kiểm tra website của việc đã duyệt. Trang **Báo cáo Agent** nêu giai đoạn nào đang tắt cho dự án nào. Chế độ nhận tin GĐ1 vẫn đổi trong **Chi tiết** của dự án cho phép chỉnh sửa.

**Theo dõi giao hàng.** Trong **Dự án**, mở **Chi tiết** của dự án có GĐ3, Owner xem **Chế độ cho ticket mới** và **Cảnh báo Admin**. Bấm số cảnh báo trên dòng dự án để đến thẳng phần cảnh báo. Bấm cảnh báo có số ticket để mở đúng ticket trong dự án đó. Trang báo riêng khi dữ liệu đã cũ hoặc chưa đọc được. Khi bật gửi cảnh báo cho nhóm Ops, trang cho biết nhóm này cũng nhận cảnh báo.

**Kết nối vendor.** Trong **AI & Provider**, mục **Hãng AI & tài khoản**, mỗi hãng một dòng; dòng Codex mở ra danh sách tài khoản. Tại đây Owner tự kết nối vendor khác Codex: đăng nhập Claude hoặc Antigravity trên trang của hãng rồi dán mã, hoặc chọn một nhà cung cấp khác (DeepSeek, OpenRouter, Google, OpenAI và các nơi có trong danh sách) rồi dán khóa API. Kết nối, kết nối lại và gỡ cần nhập lại mật khẩu Admin. Kết nối xong, model của vendor có ngay trong danh sách; Owner nên **Chạy thử** trước khi lưu. Vendor đang được chọn ở bất kỳ ô nào thì không gỡ được. Đăng nhập nằm trên máy chủ, Admin không hiện lại khóa. DeepSeek có hàng riêng và kết nối được bằng **khóa DeepSeek của bot**, không phải dán lại; khi Owner đổi khóa đó trong Key & Secrets, kết nối này nhận khóa mới.

Khi Owner chọn model của vendor nào, nội dung ticket, ảnh và mã nguồn của dự án đó được gửi tới vendor ấy; nhà cung cấp trung gian như OpenRouter chuyển tiếp tới hãng làm ra model. GĐ2 và GĐ3 chỉ chuyển sang hãng ở ô dự phòng mà Owner đã chọn; để trống thì không chuyển. Nên dùng tài khoản hoặc khóa riêng có giới hạn chi tiêu. GĐ1 chỉ gọi đúng các hãng Owner đã chọn: hãng của model chính, và khi hãng đó hết hạn mức thì hãng ở ô dự phòng.

**Kho model chung.** Theo yêu cầu của Owner ngày 25/12/2026, mọi ô của bảng, cả model chính lẫn dự phòng, chọn được mọi model Codex và mọi model của hãng đã kết nối. Model chính và dự phòng của cùng một việc phải khác nhau.

- **GĐ1:** model chính trả lời mọi tin. Hết hạn mức thì tới lựa chọn của mục **Khi model chính hết hạn mức**. Lỗi khác thì ca chờ, không đổi hãng.

- **GĐ2 của mọi dự án:** khi phiên của model chính lỗi vì bất kỳ lý do gì, model dự phòng làm lại ticket từ đầu. Cả hai hết hạn mức thì ticket chờ, không mất lượt. Với Nexora, Agent của vendor chạy trong hộp cát, thấy thư mục của ticket đó, mã nguồn và tài liệu Nexora ở chế độ chỉ đọc, cùng phiên đăng nhập QA Owner và Staff. Báo cáo có khóa hoặc token thì không được đăng. Khi đã lưu bộ chung mà để trống ô dự phòng thì ticket chờ hạn mức; DeepSeek Flash không còn là mặc định.
- **GĐ3:** model dự phòng nhận việc khi model chính lỗi hoặc hết hạn mức, trên bản mã sạch và trong thời gian còn lại của việc. Hết giờ hoặc Owner hủy thì không chuyển. Token ghi riêng cho từng model.
- **Code Repro:** khi hai ô thuộc hai hãng khác nhau, model dự phòng nhận ca lúc model chính hết hạn mức, bị từ chối đăng nhập hoặc không có. Ca mới không phải chờ hết thời gian nghỉ của model chính. Ca chạy bằng Codex vẫn nhường tin đang chờ phân loại. Cả hai hết hạn mức thì ca mới chờ.
- **Chạy thử** bắt vendor gọi một công cụ rồi kết luận bằng dữ liệu giả. Không đạt thì giữ cấu hình cũ.

Với model của GĐ2 và GĐ3, Owner nhập lại mật khẩu Admin khi **Chạy thử**, **Lưu thay đổi** hoặc **Quay về lần lưu trước**. Lưu xong, hệ thống tự chạy thử bằng cùng lần nhập đó; chạy thử không đạt thì báo lý do, lựa chọn đã lưu vẫn giữ. Kiểm tra dùng dữ liệu mẫu, có thể tốn hạn mức và giữ nguyên cấu hình. Phép kiểm tra chạy bằng chính vòng Agent của GĐ2 và GĐ3, không qua App Server, và không phải chờ lượt sửa đang chạy. Sau khi lưu, kiểm tra chỉ gồm ô vừa đổi, cả ô dự phòng; các ô trùng lựa chọn được kiểm tra một lần. Lưu hoặc khôi phục áp dụng cho đề xuất mới, không cần khởi động lại dịch vụ. Mỗi báo cáo Microbig giữ hai model chính từ lúc có đề xuất tới khi sửa xong; model dự phòng lấy theo lựa chọn hiện tại lúc cần tới. Báo cáo cũ giữ mặc định. **Báo cáo Agent** phân biệt lựa chọn dự kiến và model đã chạy. Nếu tài khoản không dùng được model đã lưu và không có dự phòng, lượt sửa dừng, nêu lý do và cho phép Owner yêu cầu phân tích lại.

**Người dùng Admin.** Chủ dùng mật khẩu trên máy chủ, nhập tên `owner` hoặc để trống tên. Chỉ Chủ quản lý tài khoản, dự án, key, model, hãng AI, công tắc, dừng khẩn cấp, thứ tự hàng chờ, chi phí, batch và nhật ký vận hành. Chủ nhập lại mật khẩu để mời, sửa quyền, khóa, xóa, tạo lại hoặc thu hồi liên kết. Liên kết chỉ hiện một lần, dùng một lần trong 48 giờ. Mỗi người tự đặt mật khẩu ít nhất 12 ký tự, đổi bằng mật khẩu cũ và đăng xuất được. Xem [hướng dẫn mời người dùng và thu hồi quyền](../02-engineering/admin-people-noissue_runbook_261227_v1.0.0.md).

**Phạm vi được giao.** Người xem chỉ đọc ticket, tiến trình, ảnh, bản vá và lịch sử trong dự án được giao. **Tất cả dự án** chỉ tính các dự án đó. Người duyệt còn được trả lời GĐ2, duyệt, yêu cầu phân tích hoặc sửa lại, từ chối đề xuất hay bản vá, hủy, dừng và tiếp tục từng ticket, sửa và gửi phản hồi. Quyền merge mặc định tắt, cấp riêng theo người và dự án. Máy chủ kiểm quyền ở từng yêu cầu và kiểm lại trước khi merge. Đổi quyền có hiệu lực ngay. Khóa hay xóa kết thúc mọi phiên của người đó. Lịch sử ghi tên người xử lý, giữ tên sau khi xóa và ghi **Chủ (phiên cũ)** cho mã phiên trước khi có tài khoản riêng.

**Quyết định trên ticket.** Trong **Xử lý ticket**, **PR & triển khai** và **Phản hồi Telegram**, thẻ quyết định hiển thị trạng thái, câu hỏi, các lựa chọn theo quyền của người đăng nhập và tối đa một nút chính. Người xem thấy ticket đang chờ ai. Lịch sử và ghi chú trên thanh tiến trình cho biết ai đã quyết định. Xem yêu cầu gốc, kết luận và đề xuất trước khi quyết định. Bảy bước chung chỉ đúng giai đoạn hiện tại. Mở **Chi tiết kỹ thuật** để xem phiên chạy và model thực tế. Chủ và Người duyệt dùng phiên đăng nhập để xử lý từng ticket. Chỉ Chủ được dừng khẩn cấp, cũng bằng phiên đăng nhập. Duyệt, từ chối, hủy, merge và gửi có một hộp xác nhận nêu rõ dự án, ticket và đích. Trả lời GĐ2 và **Phân tích lại** gửi thẳng. Đổi công tắc, mở lại dự án sau dừng khẩn cấp, đổi giá, key, tài khoản, model, hãng AI hoặc dự án vẫn hỏi mật khẩu. Từ chối kết thúc lượt và giữ issue mở. Quyết định về đề xuất chỉ áp dụng một lần cho đúng phiên bản đã xem. Báo cáo cũ thiếu dấu đối chiếu nội dung hoặc ảnh cần **Phân tích lại** trước khi duyệt. Phân tích lại luôn tạo lượt cần duyệt mới.

**Chọn nhiều thẻ.** Trên Bảng ticket, Chủ hoặc Người duyệt dùng **Chọn nhiều**, chọn các thẻ rồi kéo một thẻ đã chọn hoặc mở **Thao tác**. Nhóm chỉ đi cùng nhau khi mọi thẻ có chung bước xử lý và người thao tác có quyền với từng thẻ. Người thao tác xem lại từng ticket trong một hộp xác nhận. Lệnh đã ghi nhận vẫn có hiệu lực nếu lệnh sau gặp lỗi. Bảng báo thẻ gặp lỗi và dừng gửi các lệnh còn lại. Chỉ Chủ được xếp hàng chờ. Xếp nhiều thẻ trong cùng hàng chờ giữ thứ tự của chúng và lưu cả nhóm một lần.

**Bảng ticket.** Các cột lần lượt là **Cần bạn · Đã xác nhận · Đang phân tích và sửa · PR và triển khai · Xong · Đã hủy**. Dải **Cần kiểm tra** dẫn tới các ticket gặp lỗi. Bảng dùng phần màn hình còn lại dưới thanh công cụ. Thả thẻ vào **Đã xác nhận** để duyệt và làm tiếp đúng bước ghi trên đích thả. Đề xuất đã duyệt chờ sửa mã ở đây đến khi Agent bắt đầu. Trên điện thoại, vuốt ngang qua từng cột, cuộn dọc riêng và dùng **⋯ → Chuyển trạng thái** để làm cùng việc như kéo thẻ.

**Ảnh hưởng tới ticket khác.** Bảng đối chiếu các ticket đang mở trong cùng dự án theo kho mã và đường dẫn tệp. Bấm dòng **Trùng tệp** hoặc **Có thể trùng** để tới thẻ liên quan, kể cả trên điện thoại. Chọn **Có ảnh hưởng** để lọc các thẻ này. Đổi dự án sẽ bỏ lọc.

Trong **Xử lý ticket**, sau **Tệp liên quan**, người dùng xem các tệp trùng và nguồn đối chiếu. Ưu tiên **Theo bản vá** khi có bản vá hoặc PR, tiếp theo là **Theo đề xuất** của GĐ2. Với Nexora, nếu GĐ1 đã xác định vị trí cần sửa, trang có thể báo **Dự kiến** ngay khi có ticket. Khi hai nguồn khác nhau, cặp ticket dùng mức chắc chắn thấp hơn. Trên máy tính, đường nối nét đứt và chữ **Có thể trùng** cho biết vị trí sửa mới là dự kiến. Đường nối nét liền ứng với đề xuất hoặc bản vá.

Mũi tên đi từ ticket nên hoàn tất trước tới ticket có thể cần phân tích lại do tệp đã thay đổi sau khi gộp. Ưu tiên ticket ở bước PR và triển khai, rồi đang sửa, đã duyệt theo hàng chờ của Agent và cuối cùng là chờ duyệt. Nếu hai ticket ngang nhau, đường nối không có mũi tên và Owner chọn thứ tự. Khi có hơn 6 cặp, xem đường nối bằng cách đưa chuột tới thẻ, dùng bàn phím, chọn thẻ hoặc bật **Có ảnh hưởng**.

Ticket mới chưa có vị trí sửa sẽ ghi **Chưa xác định. Có sau khi GĐ2 phân tích xong.** Chỉ phần chi tiết ghi **Cùng thư mục** khi các tệp khác nhau hoặc **Chưa đủ dữ liệu** khi còn thiếu tên tệp. Hộp duyệt đề xuất, bản vá hoặc PR nhắc khi trùng tệp, kể cả giữa các ticket cùng chọn. Nếu chỉ mới dự kiến, hộp ghi **Có thể trùng**. Owner vẫn có thể duyệt ngay.

**Hủy ticket.** Chủ hoặc Người duyệt xác nhận trong hộp thoại bằng phiên đăng nhập. Hủy áp dụng cho cả ticket, kể cả khi báo cáo đổi, Agent đang chạy, chờ hoặc gặp lỗi. Hệ thống thu hồi quyền GĐ3 nếu có, dừng Agent rồi đóng đúng issue trên GitHub với lý do không thực hiện. Giữ tin nhắn GĐ1, lịch sử và PR đang mở. Agent không merge PR hay gửi phản hồi. Chưa xác nhận được việc thu hồi thì báo chưa hủy. Khi đã nhận, trang ghi **Đang hủy** đến khi GitHub xác nhận đã đóng. Lỗi được thử lại ở lượt sau. Quyết định đang chờ, tin mới và kết quả đến muộn không làm ticket chạy lại. Không có Hoàn tác. Khóa hủy khi ticket đã xong, đã merge hoặc khi việc tạo PR, merge, gửi phản hồi đang diễn ra hay chưa rõ kết quả.

**Kiểm trước và sau khi Agent sửa.** Trước khi giao việc và trước khi nhận kết quả, dịch vụ kiểm tra lại nguồn GĐ1, nhóm, quyền xử lý, trạng thái và nội dung ticket. Kết quả được đối chiếu với `main` thật, áp dụng thử bằng Git và so sánh với nội dung cần sửa. Nếu thông tin đã thay đổi, lượt chạy bị gián đoạn hoặc kiểm tra thất bại, hệ thống dừng và yêu cầu phân tích lại. Khi thành công, Owner xem ảnh trước, ảnh sau, thay đổi và tải bản vá ở **Chờ kiểm tra**. Bước kiểm và tạo bản vá không ghi GitHub, gửi Telegram hoặc triển khai website. Khi dự án đổi phiên dữ liệu hoặc nhóm, cần kiểm tra lại liên kết trên máy chủ trước khi tiếp tục.

Ở cả hai chế độ **Thử nghiệm** và **Ghi ticket thật**, Listener có thể dùng ảnh để phân tích tin theo giới hạn và quyền cho phép ở TG-15. Ảnh phải thuộc nhóm nguồn của dự án hoặc nằm trong câu trả lời đúng câu hỏi của dự án tại nhóm Ops. Listener kiểm tra lại ảnh trước khi tải và xóa bản tạm sau khi xử lý. Dự án mới không đính kèm ảnh gốc vào ticket GitHub.

**Vòng Agent của Microbig.** Owner duyệt ngày 24/12/2026; chỉ chạy sau khi người vận hành bật. GĐ2 tái hiện lỗi trên website, nêu nguyên nhân, hướng sửa và phạm vi. Agent đọc cả nguyên văn tin gốc và tin bổ sung trên ticket, gồm liên kết; liên kết không mở được thì nêu rõ cần cấp quyền. GĐ2 chưa rõ thì Admin nêu câu cần hỏi và không cho duyệt. Sau khi được duyệt, Agent làm trên bản sao `main` mới nhất: tái hiện lại và chụp ảnh trước, sửa nguyên nhân gốc, chạy lại đúng tình huống và chụp ảnh sau. Hệ thống chỉ kiểm kết quả: đủ ảnh, chỉ tệp đã duyệt cộng test mới, không có bí mật, lint, typecheck, test và build đạt, quyền duyệt còn hiệu lực. Agent dừng và hỏi Owner khi không tái hiện được, cần sửa rộng hơn, cần quyết định nội dung hay nghiệp vụ, hoặc phải đụng tới triển khai, mật khẩu, dữ liệu. Agent không giữ quyền GitHub hay Telegram và không thấy dữ liệu của Listener. Admin hiển thị tiến trình trực tiếp của GĐ2 và GĐ3: bước hiện tại, từng vòng suy luận và công cụ, ảnh, thời gian, token, lý do dừng. Lượt bị ngắt không tự chạy lại.

**Tiếp nối GĐ3 cho Microbig.** GĐ3 đưa một bản vá đã qua **Chờ kiểm tra** tới PR, CI, merge, xác minh triển khai và một phản hồi theo TG-35. Mọi lớp đều tắt khi cài: cờ cấu hình, công tắc **Bật GĐ3**, cổng ghi GitHub, cổng merge và cổng gửi Telegram. Chỉ nhận ticket Microbig-DEV tạo sau thời điểm Owner bật, đúng ID repo, nhóm và phiên dữ liệu; không chạy bù. GĐ3 chạy bằng tiến trình và dữ liệu riêng với quyền ghi riêng. Chỉ tiến trình giao hàng của GĐ3 tạo nhánh, PR và merge. Dịch vụ kiểm báo cáo dùng quyền sẵn có của dự án để đóng issue khi người có quyền xác nhận hủy. Quyền của tiến trình giao hàng không đổi. Khi ticket thuộc GĐ3 và trang đã nêu phạm vi, **Duyệt và thực thi** là lần cho phép duy nhất cho đúng đề xuất đó: Agent sửa các tệp đã nêu, tiến trình giao hàng commit và tạo PR vào `main`; CI lỗi thì Agent sửa tiếp trong đúng các tệp đó, commit nối tiếp vào cùng PR, tối đa 2 lượt, sau đó giữ và báo Owner. Chủ hoặc Người duyệt có quyền merge thực hiện bước merge. Phản hồi sau triển khai tuân theo TG-35. Bước tự động bị từ chối thì dừng và chờ Owner, không tự thử lại. Dừng ticket, dừng khẩn cấp hoặc tắt GĐ3 thu hồi lần cho phép. Không có lần cho phép này thì duyệt bản vá là lần duyệt riêng, sau duyệt đề xuất. Merge mặc định thủ công. Tự merge chỉ áp dụng cho ticket nhận sau khi Chủ bật và người duyệt có quyền merge liên tục từ lúc duyệt đến khi thực hiện. Thiếu quyền thì PR chờ người có quyền bấm merge, kể cả sau khi tiếp tục hoặc yêu cầu sửa lại. Khi tắt, dừng khẩn cấp, thiếu quyền, thiếu cấu hình hoặc lỗi, GĐ3 không ghi ra ngoài, còn GĐ1, GĐ2, Nexora và Báo cáo Agent hiện có giữ nguyên. Duyệt, lệnh và yêu cầu làm lại chỉ có hiệu lực với đúng bộ dữ liệu GĐ3 đã tạo ra chúng; mất hoặc khởi tạo lại dữ liệu thì không dùng lại lệnh cũ, Owner phải bật và duyệt lại. Không xác định được đúng một PR do GĐ3 đã tạo, hoặc PR đó đã được liên kết cho ticket khác, thì giữ ticket để Owner liên kết đúng PR; không tạo thêm PR và không đổi quyền, liên kết hay phê duyệt đã ghi. Thiết kế: [Engineering GĐ3](../02-engineering/microbig-delivery-noissue_engineering_261223_v1.0.0.md).

**GĐ3 cho Nexora.** Owner chốt ngày 26/12/2026; mọi cổng tắt khi cài. Phiếu nằm ở kho máy chủ, bản sửa có thể ở kho máy chủ, kho giao diện hoặc cả hai. Chỉ nhận phiếu tạo sau khi bật. **Duyệt và thực thi** cho phép Agent sửa đúng các tệp đã nêu và mở hai PR nháp từ cùng một nhánh, một vào `staging`, một vào `master`; lần duyệt này chưa cho gộp. Duyệt từng PR theo thứ tự bản thử trước bản thật, máy chủ trước giao diện. Người duyệt được cấp quyền merge chỉ được gộp vào `staging`. Chỉ Chủ được gộp vào `master` và xác nhận trang thật. Nhóm Nexora gộp trên GitHub, hoặc Listener gộp khi có đủ quyền và cổng đã mở. Bot không xin vượt quy tắc bảo vệ nhánh. Duyệt gộp vào `master` có cảnh báo rõ về thay đổi trên trang khách hàng dùng.

Agent nên tái hiện lỗi tại máy trước khi sửa. Không tái hiện được thì vẫn sửa, trang phiếu ghi rõ **Chưa tái hiện được tại máy** kèm lý do, và trang thử là nơi chứng minh. Bản sửa phải qua cài đặt, kiểm kiểu, kiểm thử, kiểm màu và dựng; lỗi có sẵn trên mã gốc được đếm và nêu ra, bản sửa không được thêm lỗi mới. Không sửa cấu trúc dữ liệu, cấu hình, thư viện hay phần triển khai. Agent kiểm lại trang thử và trang thật bằng thao tác chỉ đọc. Agent không kiểm được hoặc báo còn lỗi thì Owner tự kiểm và xác nhận cho đúng bản đang chạy; lịch sử ghi người xác nhận và hộp thoại nêu rõ trang thật. Thiết kế: [Engineering GĐ3 Nexora](../02-engineering/nexora-delivery-noissue_engineering_261226_v1.0.0.md).

Trước model và trước resume write, issue URL gốc phải canonical khớp repo cấu hình và issue number lưu tin cậy. Thiếu/mismatch thì hỏi Owner, không write/đoán link. Chấp nhận khác hoa thường cùng repo; query/URL giả không hợp lệ.

### TG-18 — Bổ sung và intent

Trong chế độ trợ lý quyết định (`live/decide`), người gửi có thể tiếp tục báo cùng một sự cố qua nhiều batch. Trước lần phân loại đầu tiên, listener đưa cho trợ lý tối đa ba ticket cùng chat, cùng repo có tin nguồn trong 10 phút trước batch. Lúc tra cứu, listener phải có bằng chứng thao tác tạo hoặc bổ sung tương ứng đã thành công. Reply thật có đích đã xác minh vẫn được ưu tiên ngoài cửa sổ đó. Trợ lý xét bằng chứng của từng nhóm để chọn bổ sung, tạo mới hoặc hỏi rõ. Chỉ gần giờ, cùng người gửi hay cùng chat chưa đủ chứng minh trùng sự cố. Trước khi bổ sung theo ngữ nghĩa, code kiểm nguồn của đích, quan hệ trùng, ngưỡng tin cậy và trạng thái ticket. Operator có thể đối chiếu danh sách ứng viên với kết quả theo nhóm. [Đặc tả và ca nghiệm thu](../02-engineering/recent-ticket-context-3018_engineering_261123_v1.0.0.md)

Khi có `parent_pull` (TG-05), chỉ tin gốc xác định mốc thời gian 10 phút và ID nhỏ nhất để tra ticket. Gói thử giữ cùng danh sách ứng viên như lô gốc và tính cả danh sách vào ngân sách. Nếu không thể giữ danh sách, tín hiệu nhóm đang đùa hoặc tin đích của Reply gốc, bot chạy lại lô gốc không kéo. Khi trợ lý bổ sung vào ticket gần đây hoặc hỏi làm rõ bằng `question.recent_ticket`, chỉ tin gốc được dùng cho bình luận hoặc chủ đề đang chờ. Tin cha giữ nguyên `CHAT/F2`.

Trong TG-34, cửa sổ ticket gần đây của issue do một lượt tái hiện tạo bắt đầu từ lúc chốt T4. Mốc của lô tra cứu, thứ tự nguồn và các điều kiện kiểm đích giữ theo TG-18. Ứng viên sắp tạo chỉ tham gia khi có chứng cứ theo TG-34, trước T4 chưa có số hoặc link issue để người dùng sử dụng.

Với update tài liệu hiện tại, task phải có work và done không rỗng theo contract renderer, kể cả khi parse mới hoặc resume cache. Không đặt tiêu chí vào acceptance/context alias bị bỏ khi render; chỉ cho giá trị rỗng để xóa giả thuyết cũ. Yêu cầu và tài liệu hiện tại ưu tiên hơn bản nháp MODEL_HYPOTHESIS chưa được người dùng xác nhận; thay hoặc xóa rõ trường sai, giữ sự kiện người dùng đã chứng minh. Chi tiết triển khai chưa chốt không tự thành câu hỏi chặn ghi nhận yêu cầu rõ. Lỗi đọc/model/budget trong luồng tài liệu giữ context và thông báo kỹ thuật ngắn, không hỏi số ticket. Tài liệu hiện tại của chính job CONTINUE phải được đọc và đưa vào `analyze_followup`, cùng source IDs và proof riêng; giữ proof trong plan/operation trước upload/PATCH/comment và kiểm lại khi resume. Không chỉ đọc tài liệu ở ingress rồi bỏ khỏi bước cập nhật. Intent được kiểm tra là update/split/clarify/chat. Update thông thường append comment đã sanitize vào issue/ordinal tin cậy. Update kèm case_analysis hợp lệ có thể dựng lại cùng ticket bằng `format_issue` khi chỉ có một target/root không tách và có managed snapshot do lần tạo thành công hoặc recovery đã đối chiếu ghi nhận. Nội dung mới giữ facts đã cung cấp và media/source đã chứng minh, cho phép sửa giả thuyết cũ; model không chọn repo/issue/URL hay cấp quyền nguồn. Role IDs của enrichment chỉ thuộc đúng packet đã cung cấp, gồm reply hiện tại; quyền split vẫn giới hạn originals/bindings đã kiểm. Chat/cảm ơn không ghi GitHub; thiếu intent/target thì hỏi rõ.

Refresh reserve trong operation ledger trước ghi, GET kiểm repo/issue/source marker + SHA body + title + tập nhãn triage sở hữu so với snapshot, PATCH đúng issue rồi đọc lại xác minh. Nội dung/title/nhãn sở hữu đã bị sửa thì dừng, giữ sửa đổi đó; nhãn ngoài triage được giữ nguyên. Đây là preflight best-effort, **không phải remote atomic CAS**: sửa tay đồng thời giữa GET và PATCH vẫn có race. PATCH chưa gửi mà hết budget là known-not-sent; sau khi đã gửi nhưng chưa xác minh thì ambiguous và không tự retry. Legacy root chưa có snapshot không tự nhận body hiện tại làm baseline, chỉ comment evidence/hỏi rõ. Không tạo ticket thay thế khi enrichment thất bại.

### TG-19 — Bộ nhớ có provenance

Context mang reply edge, sender, source IDs và media metadata. Model history giới hạn năm job; binding xác nhận bền vững sống qua trim/restart và được kiểm lại với evidence. Legacy reconstruction giới hạn 100 job; không coi model hypothesis là user confirmation.

Managed snapshot và media_evidence giữ revision đang quản lý, source IDs và asset refs qua history trim; draft của model trong ticket vẫn là giả thuyết có thể sửa, tách khỏi human bindings. Context dài dùng metadata chung/columns để giữ ID/reply/sender/time/flags trong budget; excerpts bị cắt có marker rõ. Redaction chỉ xử lý string trong packet do code đánh dấu nội bộ, không biến numeric source/sender/reply IDs thành phone text; user tự đưa JSON không được nhận dấu nội bộ này.

THINKING đóng gói confirmed facts riêng khỏi model hypotheses, nguồn chưa gán và conflict. Journal `triage.decision/v1` giữ owner AlexChu, version CAS, policy/prompt/model lineage, ID bằng chứng, partition/reply targets và operation refs. Lưu quyết định trước tool và kết quả sau tool, có event theo revision; không lưu transcript, profile, private reasoning hay dùng journal thay quyền reserve hiện hành. Root/sender/repo/partition vẫn phải được code chứng minh.

### TG-20 — Xác nhận ticket 1/2

Câu ordinal rõ ràng cùng tác giả reply trực tiếp source có thể bind source→ticket; desired count có evidence riêng. Xác nhận một phần phải acknowledge rồi hỏi phần còn thiếu. Conflict chặn đến khi cùng tác giả xác nhận lại đúng anchor; quoted/negated label không xác nhận.

### TG-21 — Tách ticket

Tối đa năm ticket tổng: giữ yêu cầu đầu trên issue gốc, tạo N−1 sibling và append comment sửa scope kèm link trên issue gốc. Mỗi source gốc đúng một lần trong nhóm hoặc bucket chưa gán hợp lệ; reject ID ngoại lai/trùng/thiếu/conflict. Không tự xóa/đóng issue gốc.

### TG-22 — Nguồn chưa gán

Khi số lượng và anchor đã xác nhận đủ, ảnh không caption có thể còn chưa gán và phải hiện rõ. Text chưa gán cần semantic role ancillary đủ tin cậy trong request hẹp anchors+text; request thứ ba/unknown không được giấu. Followup dùng media provenance/asset cũ, không đọc lại pixel.

### TG-23 — Sửa sau khi tách

Gán media được xác nhận sau đó append vào đúng sibling. Yêu cầu tách lại không tạo thêm batch. Không biết target thì hỏi đúng phần còn thiếu. Provider failure giữ anchor và phân biệt với uncertainty ngữ nghĩa bằng reason code, không lặp câu hỏi chung mất context.

### TG-24 — Side effect bền vững

Lưu plan đã validate trước side effect; reserve create/comment trước một POST. Reserved sau restart hoặc outcome không biết là ambiguous, không tự gửi lại. Giữ link của kết quả đã biết khi lỗi một phần; chỉ resume operation planned và các kết quả done đã chứng minh.

#### Đối soát ảnh và ticket trong bản thử T4.A

Trước mỗi lần đính tệp, Listener kiểm người gửi, đích, quyền, giới hạn và đúng nội dung tệp. Một lần gửi có thể gồm nhiều tệp. Khi có kết quả chưa rõ, người vận hành cần đối chiếu trước khi tiếp tục. Một lượt đã nhận URL dùng lại đúng liên kết đó. Nếu ticket đã được xác nhận nhưng ảnh chưa xem được, người vận hành kiểm tra quyền truy cập ảnh và giữ nguyên ticket.

```mermaid
flowchart TD
    A[Kiểm quyền và tệp] --> B{Có đủ biên nhận tệp?}
    B -->|Chưa rõ| C[Chờ đối soát]
    B -->|Đủ hoặc được phép bỏ tệp| D[Giữ chỗ và gửi một lần]
    D --> E{Đọc lại đúng ticket?}
    E -->|Chưa rõ| C
    E -->|Có| F[Giữ mã ticket và kiểm ảnh riêng]
```

Đây là kiểm thử cách ly. Các luồng tạo, bổ sung, góp ý và định dạng lại trên dịch vụ đang vận hành chưa chuyển sang cách đính tệp này.

#### Tệp và lịch sử xử lý trong bản thử T4.B và T4.UI

Ở phần **Chi tiết kỹ thuật** của **Tin nhắn**, Chủ có thể xem phần lọc của chương trình, đề xuất của trợ lý và quyết định cuối. Các mục tiêu được lập khi có yêu cầu. Khi nhận thông tin bổ sung, hệ thống giữ từng phiên bản. Lọc theo chủ đề, loại, trạng thái và số ticket trong lượt. Bản cũ thiếu chứng cứ được ghi là chưa xác minh.

```mermaid
flowchart TD
    A[Chọn lượt đã phân loại] --> B{Có mục tiêu được xác minh?}
    B -->|Có| C[Xem các phiên bản và kết quả]
    B -->|Thiếu| D[Hiển thị phần lịch sử còn kiểm được]
    C --> E{Có biên nhận ghi?}
    E -->|Chưa rõ| F[Chờ đối soát]
    E -->|Có| G[Xem trạng thái ticket và trạng thái tệp riêng]
```

Trên bản cách ly, Listener chỉ chuyển tệp hợp lệ vào trình soạn thảo sau khi kiểm quyền. Phiên QA đọc lại kết quả. Mất biên nhận sau thao tác sẽ giữ lượt chờ đối soát. URL cũ chỉ dùng để tra cứu chứng cứ đã lưu. Phiên mô phỏng không mở quyền phát hành. Admin chỉ hiển thị trạng thái tệp, chưa mở tải hay xem ảnh gốc. Chưa triển khai lên dịch vụ.

#### Giữ đúng ảnh khi người dùng bổ sung thông tin

Trong bản thử, ảnh gửi thêm được gắn với tin nhắn đã cung cấp ảnh sau khi xác nhận đúng nội dung, ticket và tệp. Lỗi tái diễn được ghi vào ticket mới của lần đó. Nếu chưa biết kết quả gửi hoặc ảnh chưa mở được, nhân viên có thể đối chiếu lại trước khi xử lý lượt tiếp theo. Nhật ký Admin phân biệt lần đính tệp còn chờ đối soát với ticket đã xác minh nhưng ảnh chưa mở được. Trình soạn thảo giữ nguyên mô tả đang có để tránh ghi đè thay đổi của người khác.

Nếu số lượt tải còn lại không đủ cho toàn bộ tệp bắt buộc, trợ lý dừng trước khi chọn tệp đầu tiên. Tệp tùy chọn nhường hạn mức cho tệp bắt buộc. Chỉ gửi nội dung chữ khi có quyền rõ ràng. Kết quả chạy thử không cho phép đổi trạng thái trên bảng công việc.

#### Khi trợ lý bị ngắt trong lúc gửi

Trong bản thử, trợ lý chỉ tiếp tục khi xác nhận phiên trước đã dừng hoàn toàn. Nếu chưa chọn tệp, trợ lý có thể kiểm lại yêu cầu và quyền rồi thực hiện. Nếu đã lưu được liên kết, trợ lý kiểm lại đúng nội dung tệp trước khi dùng lại. Khi đã chọn tệp nhưng chưa xác nhận được liên kết, lượt đó chờ đối soát để tránh tải trùng.

Nếu có khả năng đã gửi, trợ lý dùng phiên đọc riêng để kiểm tra đúng nơi nhận, tác giả, nội dung và tệp. Khi chưa xác nhận được bài, trợ lý giữ nguyên trạng thái chờ. Nếu bài đã đúng nhưng ảnh chưa khớp, trợ lý giữ số ticket và tiếp tục chờ kiểm ảnh. Việc khởi động lại không tự cấp quyền đăng.

### TG-25 — Đồng thời và sweep

Lock thực thi hội thoại tách khỏi lock SQLite; không giữ DB lock trong lúc model/Telegram/GitHub chờ. Sweep tiếp tục job hợp lệ sau restart kể cả không có ingress mới; không dùng sự im lặng của user làm approval.

### TG-26 — Gửi và sửa notice

Reserve notice một lần: sent/failed/reserved không tự resend. Recovery analysis được duyệt sửa đúng notice đã gửi, theo planned→reserved→done/ambiguous. Edit lỗi không fallback thành send mới; unknown edit cần operator kiểm tra.

### TG-27 — Recovery do operator

Với `source-followup:` PLANNED bị chặn, giữ bot dừng và dùng bản sao SQLite nhất quán. Lệnh có sẵn `python -m tg_triage legacy-preflight --db <offline-copy>` cho inventory và recovery HOLD; `trace` tra nguồn/issue/notice với config trỏ tới bản sao, nhưng cả hai không hiển thị JSON plan followup. Repo chưa có CLI chuyên xem payload hoặc repair plan này. Owner inspect bằng SQLite `mode=ro`: `rules_batches` (header/fingerprint), `rules_batch_groups.plan`, `rules_sources`, trạng thái/attempts/issue metadata của `messages`, `rules_inflight_topics`, reservation trong `cases`/`groups` và notice/issue đã gửi. So nguồn/ref/membership đã lưu và fingerprint header với `check-config` của cấu hình sẽ chạy. Xác minh outcome external, phục hồi nguồn/metadata từ bằng chứng hoặc duyệt reconciliation/bản sửa trước khi restart; chỉ tiếp tục khi gate CLEAR và fingerprint phù hợp. Không xóa claim, reset attempts/reservation hay sửa JSON để vượt gate; `legacy-transition`/`legacy-release` không repair plan followup. Giới hạn: gate không có running RulesSnapshot nên không chặn riêng fingerprint mismatch trước khi worker/sweep gặp plan.

ensure_followup_job chỉ seed một stored followup đã chứng minh một lần, không global backfill. retry_followup_analysis chỉ cho terminal provider_unavailable, zero operations/siblings/split plan, không active root job, repo và notice chính xác; lưu audit bất biến. Không rearm original case hay retry POST ambiguous.

Khi operator chuẩn hóa lại nội dung một ticket hiện có, phải dựng từ source/details đã đối chiếu qua `format_issue` cùng template đang dùng trong daemon; không viết Markdown thay thế thủ công. Công cụ `scripts/reformat-telegram-issue.py` preview mặc định, GET đối chiếu marker nguồn và SHA body trước PATCH đúng issue rồi đọc lại kết quả; không tạo issue mới, gửi Telegram hay sửa liên kết nguồn trong SQLite. Giữ nguyên ảnh/caption đúng phạm vi và provenance xác nhận thủ công. Hướng dẫn thao tác ở README listener.

Reformat phải chạy từ cùng release với daemon và đối chiếu fingerprint template trước khi áp dụng.

### TG-28 — Xưng hô theo profile

Bot xưng Em. Chỉ self-description/pronoun/preferred-address rõ trên bio công khai khả dụng: nam/he-him gọi Anh, nữ/she-her gọi Chị. Thiếu/mâu thuẫn/không đọc được dùng Anh/Chị; không suy từ tên, avatar hay lời chat. Lookup hai giây, cache tạm 256 mục/năm phút; không lưu/log/gửi bio cho model.

### TG-29 — Giới hạn cá nhân hóa

Chỉ đổi prose do assistant tạo. Giữ nguyên source quote, URL và nội dung GitHub. Tra sender thật lưu từ source, kể cả edit notice; không lấy tác giả forward hoặc bot làm người nhận.

### TG-30 — Provider và privacy reasoning

Provider local/hosted theo cấu hình. Cloud text cần consent và redact; cloud ảnh cần thêm image consent và provider hỗ trợ. Lỗi/unusable theo fallback cấu hình. Chỉ parse content, strip think block; private thinking không được lưu/log/đưa issue. Local think không hứa parity với hosted.

**Phân loại bằng Assistant qua Codex App Server (PR-2).** Khi đã cấu hình `[assistant.app_server].model`, Assistant gọi OpenAI qua App Server bằng tài khoản OAuth Codex của bot. Phạm vi gửi gồm nội dung tin, ngữ cảnh quyết định và kết quả công cụ được phép đọc của ca. Phần chữ được che theo bộ lọc hiện có và chỉ gửi khi có `model.cloud_consent`. Ảnh cần thêm `model.cloud_image_consent` và toàn bộ ảnh phải vừa giới hạn của adapter. Khi App Server hết hạn mức, ở luồng quyết định Admin chọn riêng cho tin chữ và cho tin có ảnh: một model của **vendor đã kết nối** kèm mức suy luận, **DeepSeek Flash** (với tin có ảnh là **DeepSeek Flash Vision**), hoặc **Chờ model chính**. Hai lựa chọn DeepSeek dùng kết nối `deepseek-flash` của bot. Tin có ảnh chỉ được gửi khi đủ ảnh của ca, tối đa 4 ảnh, và có cả hai quyền gửi dữ liệu. Lỗi từ chối nội dung, lỗi khác và phản hồi dở dang không kích hoạt Flash Vision. Các model DeepSeek khác giữ cách dự phòng cho chữ như trước. Các luồng `propose`, `shadow` và `topic_ref` dùng hợp đồng dữ kiện nhóm. Assistant không gọi 9router.

Vendor đã kết nối nhận cùng nội dung đã che, cùng ảnh và cùng công cụ tra cứu của Listener như App Server; kết quả qua cùng bộ kiểm. Ở vai trò dự phòng, Listener chỉ gọi vendor khi model chính hết hạn mức, không gọi vì lỗi khác. Mỗi lần gọi tối đa 120 giây, mỗi lượt tối đa 180 giây. CLI của vendor chạy trong hộp cát, không có công cụ nào ngoài việc mở ảnh được giao, và không giữ lại nội dung tin trên máy chủ của Listener. Nếu vendor hết hạn mức, lỗi đăng nhập, quá giờ hoặc trả lời sai dạng, ca chờ hoặc được xử lý theo các quy tắc lỗi hiện có; Listener không thử vendor thứ hai.

Khi một tin báo lỗi độc lập đã nêu dấu hiệu về đối tượng và hiện tượng nhưng Assistant trả `NEED_INFO` theo R12 cho hai trường này, Listener dùng tối đa một lượt kiểm lại trong ngân sách sửa của cùng model. Assistant phải trích nguyên văn hai trường từ cùng tin gốc. Chỉ chuyển sang `READY` khi kiểm tra nguồn, hợp đồng quyết định và luật R9 đều đạt. Nếu chứng cứ không đủ, giữ câu hỏi ban đầu. Từ chối của nhà cung cấp vẫn dừng lượt theo chính sách hiện hành.

Khi người gửi trả lời câu hỏi đang chờ bằng ảnh, lựa chọn của Admin cho tin có ảnh, gồm Flash Vision và vendor đã kết nối, cũng áp dụng cho hai bước trích xuất dữ kiện và ghép theo chủ đề trong luồng quyết định đang chạy. Chỉ chuyển khi App Server hết hạn mức trước khi trả lời, đủ quyền và đủ ảnh trong giới hạn 4 ảnh. Trong thời gian chờ hạ tầng, nếu tất cả nhà cung cấp phù hợp đều chưa sẵn sàng, vòng quét bỏ qua lượt trích xuất mới và vẫn kiểm hạn chờ.

Điều kiện gửi ảnh dựa trên tin nguồn của ca. App Server nhận đủ ảnh bắt buộc hoặc giữ ca lại. Thiếu ảnh do lỗi tải đi theo `image_unavailable`, còn ảnh vượt giới hạn đi theo `too_large`. Ca có ảnh giữ yêu cầu consent ảnh kể cả khi ảnh chưa tải được.

Lỗi hạ tầng giữ ca ở `WAIT_INFRA` tối đa 24 giờ mà không trừ lượt phân loại. Quy tắc này cũng áp dụng khi lượt gọi đầu hoặc lượt sửa đã gửi nhưng nhà cung cấp không trả kết quả trước hạn đọc, kể cả khi hạn chót của host cắt lượt đọc. Hết ngân sách trong bước chuẩn bị hoặc chờ lượt gửi cục bộ là lỗi ngân sách của lượt. Từ chối nội dung ghi một lượt thất bại và dừng lần xử lý đó. Với mã App Server `other`, Assistant dừng lần xử lý và ghi lỗi hạ tầng chưa xác định. Cả hai trường hợp đều không chuyển nội dung sang nhà cung cấp khác trong lần xử lý đó. Code Repro nhường cho Assistant đang phân loại hoặc đang chờ do tranh phiên hay quota chung. Lỗi chỉ ở phía phân loại không giữ Code Repro suốt thời gian chờ.

Nếu bước trích xuất tin trả lời đã thành công nhưng bước ghép chủ đề đang chờ, Listener chỉ thử lại bước ghép khi có đường xử lý. Trong cùng tiến trình, hệ thống giữ tạm dữ kiện đã phân tích và dấu kiểm của dữ liệu đầu vào. Chỉ dùng lại khi dữ liệu khớp, kể cả nội dung ảnh. Khi khởi động lại, Listener kiểm lại cả hai bước theo trạng thái xử lý đã lưu.

Nhật ký Admin gom các bản ghi trích xuất cùng lô chưa có luồng riêng theo nhóm chat, chủ đề, mã lô và danh sách tin gốc. Số vòng đếm bản ghi xử lý, một lần thử có thể ghi hai vòng. Danh sách hiển thị trạng thái mới nhất, chi tiết hiển thị tối đa 50 vòng gần nhất. Mã và dữ liệu gốc của từng vòng được giữ nguyên.

Nhật ký Admin hiển thị provider trước tên model theo từng lần gọi. Hàng cũ suy provider từ link đã ghi khi xác định được. `model_usage` ghi lần gọi model với vai trò `decide` hoặc `propose` và mã kết quả cố định. App Server tính hạn mức theo ngày sau khi gửi `turn/start`, ghi số token khi nhận được số liệu và ghi chi phí bằng 0 trong bộ đếm cước vì dùng gói OAuth. `gate_busy` có mã riêng khi cổng phiên đang bận.

**Chuẩn bị model trong Admin.** Admin lưu model chính và model dự phòng tùy chọn cho từng luồng. Mỗi luồng là một hàng trong bảng model. Nút Chạy thử dùng dữ liệu chữ giả và chỉ trả kết quả. Chạy thử và lưu yêu cầu xác thực lại rồi chạy thử từng lựa chọn khác với bản đang dùng qua kết nối đã thiết lập. Model chính của Assistant đã lưu nhưng chưa từng được kích hoạt vẫn phải chạy thử. Model phải xác nhận đúng ID đã chọn và trả kết quả theo hợp đồng của luồng. Assistant thử hợp đồng quyết định và dữ kiện nhóm theo chế độ có thể chạy. Kết nối Router giữ nguyên alias và áp dụng giới hạn ID hiện hành. Probe Router và DeepSeek chạy trong tiến trình quyền thấp với đúng thông tin xác thực của kết nối. Kết quả thử App Server xác nhận đường relay riêng và tài khoản OAuth dùng để thử. Sức khỏe socket của Listener được kiểm riêng.

Khi bài thử thất bại hoặc phiên bản cấu hình thay đổi trước lúc ghi, Admin giữ cấu hình trước. Khi ghi lựa chọn App Server, khóa tài khoản giữ phiên bản OAuth đã thử cho đến hết bước thay file. Thao tác quay về xác nhận đúng phiên bản trước đã hiển thị và kiểm khả năng cấu hình hiện tại tiếp nhận lựa chọn đó. Khi Owner chạy thử và lưu thành công model chính Assistant qua Codex App Server, cặp model và mức suy luận đã kiểm tra được công bố sau khi ghi audit. Cặp này có hiệu lực từ lượt Assistant mới kế tiếp. Mỗi lượt dùng một cặp cho toàn bộ lượt, kể cả gọi công cụ hoặc thử sửa phản hồi. Chọn Mặc định để App Server tự dùng mức của model, hoặc chọn low, medium, high. Kiểm tra khả dụng dùng cùng mức đã chọn và không đổi lựa chọn hiệu lực. Phiên Admin đã đăng nhập có thể chạy bài thử này. Chạy thử và lưu, hoặc quay về, vẫn cần nhập lại mật khẩu. Các cặp lưu trước mốc này vẫn dự kiến cho đến khi Owner chạy thử và lưu lại. Nếu helper bị gián đoạn sau khi ghi audit, Helper hoàn tất công bố từ biên nhận trước khi báo thành công. Quay về khôi phục cặp App Server có hiệu lực trước đó, sau khi thử lại bằng tài khoản OAuth hiện tại nếu cặp trước từng có hiệu lực. Nếu trước đó chưa kích hoạt cặp nào qua Admin, quay về dùng model trong TOML. Lưu lựa chọn dự kiến Router hay DeepSeek giữ nguyên cặp App Server đang dùng. Với model dự phòng Assistant qua App Server, mức suy luận được dùng để thử và lưu cấu hình dự kiến. Trong **Key & cấu hình**, mục **Khi model chính hết hạn mức** cho chọn mọi model trong kho chung và DeepSeek của bot nếu DeepSeek chưa được kết nối. Các model Codex dùng chung một hạn mức, nên khi model chính là Codex thì mục này cần model của hãng khác. Theo yêu cầu của Owner ngày 25/12/2026, nội dung tin và ảnh được gửi tới đúng vendor Owner chọn. Lựa chọn ở mục này có hiệu lực sau khi xác thực, lưu và ghi nhật ký, từ lượt phân loại tiếp theo. Chạy thử dùng tin chữ giả; vendor được chọn cho tin có ảnh còn phải nhận đúng màu và thứ tự của hai ảnh mẫu. Model chính của Assistant nhận vendor từ cùng ngày: bài thử gồm một lượt gọi công cụ, hợp đồng quyết định và hai ảnh mẫu nếu được phép gửi ảnh. Khi model chính là vendor, GĐ1 không dùng hạn mức Codex. Admin có thể quay về lựa chọn trước. Khi chưa có lựa chọn, tin chữ dùng Flash nếu đủ điều kiện, tin có ảnh chờ trừ khi đã bật `assistant.flash_vision`. Mọi lượt gửi vẫn áp dụng consent, giới hạn lượt và cơ chế tạm dừng khi nhà cung cấp gặp lỗi.

Replay nhận một bản sao SQLite độc lập. Bước `--cohort-only` báo số lô hợp lệ và lý do loại mẫu theo từng trạng thái ghi sẵn. Cổng so khớp chỉ dùng ca chữ có đầu vào chứng minh được từ bản sao. Mỗi lô có ngân sách thời gian riêng và chỉ được tính khi đã gửi, có kết quả chấm được. Nếu thiếu lô đủ điều kiện thì cổng báo thiếu mẫu. Chế độ `--diagnostic-reconstructed` tách kết quả dựa trên lịch sử dựng lại khỏi cổng so khớp. File kết quả được tạo mới và chỉ chứa ID, chênh lệch quyết định và số tổng hợp. Replay thật gửi chữ đã qua bộ lọc tới OpenAI và cần Owner cho phép cùng cờ `--confirm-remote`. Owner chốt số lô, số mẫu tối thiểu và ngưỡng khớp trước khi sử dụng kết quả làm điều kiện chuyển bản.

Khi THINKING bật, hosted trả `invalid_json` hoặc output không qua parser dùng slot còn lại để retry validation trên cùng host, nguyên context bundle/schema. Không gửi output lỗi vào repair prompt, không nới parser. Lỗi transport/auth/timeout chuyển fallback cấu hình ngay nếu còn slot. Hai format failures tiêu hết hai actual attempts: dừng, không gọi local lần thứ ba; fallback hỏi rõ theo scope hiện có. THINKING tắt giữ hành vi legacy.

**Giới hạn kích thước request ở rules mode (Owner 2026-11-05).** Owner duyệt nguyên văn “Duyệt 24.000 byte” và “Duyệt, làm bước 3” cho đề xuất: mỗi lần gọi provider cloud tối đa **24.000 byte** UTF-8 (đo bằng cùng cách đếm cũ, ≈8.000 token tiếng Việt — đúng con số tài liệu research đề xuất, trước đây bị cài thành 8.000 byte). Provider local (Ollama) giữ **8.000 byte**; khi request lớn hơn thì không chuyển sang Ollama làm fallback, vì Ollama có ngữ cảnh 8.192 token và chạy CPU không kịp hạn 20 giây. Nhóm tin vừa 24.000 byte thì gửi chung **một lần gọi**, không giới hạn số tin (Owner 2026-11-05, nguyên văn “Chỉ tách khi quá byte”, thay cho trần 5 tin mỗi lần để tránh hai ticket cho cùng một chủ đề); chỉ khi vượt byte mới tách tối đa **4 phần**, mỗi phần giữ nguyên chuỗi tin trả lời nhau và ảnh của tin, mỗi phần thêm 2 lượt gọi và 20 giây; đường đánh giá lại chủ đề đang chờ (cần đúng một nhóm) không tách; mỗi lần gọi vẫn tối đa 20 giây. Rules mode có thêm một lượt gọi để thử lại khi model trả JSON hỏng mà không lấy mất lượt kiểm lại. Một phần hỏng thì cả nhóm giữ lại, không tạo ticket một phần. Nếu nhóm vẫn quá lớn (quá 4 phần, một tin hoặc một chuỗi trả lời vượt 24.000 byte, nhóm có tài liệu cần tách, hoặc lượt kiểm lại ANALYZE không vừa giới hạn) thì bot ghi `pending_review` lý do `rules_request_too_large`, gửi **ngay một** thông báo `notice.request_too_large` vào group ops và đóng chủ đề `ESCALATED`, không thử lại 3 lần vô ích; group nguồn không nhận chữ. Câu chữ `notice.request_too_large` được Owner duyệt nguyên văn “Duyệt câu chữ” (2026-11-05). Số đo (DeepSeek `deepseek-flash` trên gw-01, 2026-11-05): 1,1–14,4 giây cho request 8–64 kB, độ trễ do số nhóm trả về quyết định; tin tối đa vừa một lần gọi: 1 tin 1.331 → 13.763 ký tự, 2 tin 589 → 6.803, 3 tin 341 → 4.484, 5 tin 142 → 2.632 mỗi tin. Đường THINKING/classic (ngoài rules mode) giữ 8.000 byte.

Đường THINKING bounded transport gửi `thinking: {type: disabled}` cho DeepSeek để thực thi `model.think=false` đã cấu hình: bỏ tham số này sẽ dùng chế độ reasoning mặc định của nhà cung cấp. Không đổi model/consent, không thêm hỗ trợ hosted `think=true`, không đọc/lưu reasoning_content. Đây là sửa wire request riêng listener; rollback semantic path cũ vẫn dùng shared transport cũ. [DeepSeek Thinking Mode](https://api-docs.deepseek.com/guides/thinking_mode/), [Chat Completions API](https://api-docs.deepseek.com/api/create-chat-completion/).

DeepSeek non-thinking request gửi `temperature: 0` để giữ ý định sampling tập trung đã đặt ở classifier; trước đó hosted adapter bỏ sót nên server dùng mặc định riêng. Không đổi threshold hay tự coi sampling bằng không là đảm bảo đúng. Các provider khác giữ wire contract cũ; giới hạn semantics vẫn theo code validation. [DeepSeek Chat Completions API](https://api-docs.deepseek.com/api/create-chat-completion/).

Khi THINKING bật, một lượt thường/tài liệu ngắn dùng chung tối đa hai model attempts thực sự, gồm retry/fallback; tài liệu dài dùng Turn hữu hạn do host tính ở TG-14; lock wait không tiêu attempt. Deadline ngữ nghĩa 40 giây tính cả queue/DNS/TCP/TLS/response, mỗi request tối đa 20 giây còn lại. Tối đa sáu batch đọc context có scope trong autonomous (legacy ba); base text envelope tối đa 8000 byte UTF-8 bảo thủ cho cả prompt; chỉ supplement tài liệu text đã được host đọc đầy đủ ở TG-14 có trần tổng49152 byte, không hứa đếm token ảnh. Source-role hẹp tối đa 512 output tokens; draft topic/followup giữ output cấu hình. Hết budget giữ context và báo lỗi kỹ thuật ngắn; không cấp quyền retry POST. Attachment/GitHub/Telegram vẫn có timeout riêng: 40 giây không phải SLA kết thúc toàn bộ ticket/reply.

Ingress mới có kết quả không hợp lệ chỉ lưu tối đa8 metadata lỗi do host tạo: mã lỗi cố định, đường dẫn trường cho phép, kiểu enum và độ dài có trần; không lưu tên khóa lạ, giá trị, nội dung tài liệu hay reasoning. Phân biệt task không được phép trên action khác ANALYZE với task bắt buộc bị thiếu hoặc sai trường/cap của ANALYZE mới; parser/cache legacy vẫn tương thích, không strip field lỗi để nhận đầu ra sai. NEW chỉ có sáu trường route chuẩn, việc làm/tiêu chí nằm trong `analysis.details.work/done`; ANALYZE mới có `task` riêng và không tự cấp quyền ghi ticket. Lượt gọi thứ hai sẵn có được nhận tối đa600 byte UTF-8 hướng dẫn sửa từ metadata này, tính trong base8000 byte và giới hạn tài liệu/ảnh không đổi. Ưu tiên text nguồn hiện tại đến trần700 ký tự đang có trước context lịch sử tùy chọn/metadata tài liệu cũ; nếu phần bắt buộc vẫn vượt8KB thì đóng gói theo floor hiện hữu và đánh dấu truncation. Không bỏ source ID hiện tại, ảnh hiện tại/bắt buộc hoặc nội dung đầy đủ của file text hiện tại. Cloud dùng cùng redactor trên text đầy đủ trước khi lấy excerpt, tránh cắt giữa thông tin liên hệ rồi mới redact; không mở whitelist contact hoặc đổi consent/local policy. Kết quả sửa vẫn qua cùng kiểm tra nguồn, task và quyền; không có lượt gọi thứ ba, quota fallback bổ sung hay ghi lại plan cache đã xử lý.

**Code Repro qua Codex App Server (Owner 2026-12-06).** Khi `code_repro.transport = "app_server"`, các dữ liệu sau của ca được gửi tới OpenAI qua tài khoản OAuth Codex do Owner cấu hình trên máy chạy bot, không đi qua router:

- Nội dung tin Telegram của ca: đoạn trích tối đa 300 ký tự mỗi tin nguồn trong gói ngữ cảnh ban đầu, toàn văn tin nguồn khi model đọc qua `get_messages` (tối đa 20 tin mỗi lần gọi) và các dữ kiện (`facts`) host đã rút cho ca.
- Tiêu đề và nội dung ticket qua `get_ticket`, chỉ ở ca theo dõi ticket đã có và chỉ đúng ticket đã chứng minh của ca.
- Subject commit qua `file_history` (tối đa 10 commit mỗi lần gọi, mỗi subject tối đa 600 ký tự).
- Đoạn code Nexora mà công cụ chỉ đọc đã đọc trong ca (`read_file`, `search_code`, `list_dir`, `get_module`, `find_modules`).
- Hướng dẫn tri thức (knowledge guidance) đã duyệt, từ Knowledge MCP hoặc gói dự phòng.
- Ảnh Telegram của ca, chỉ khi có `model.cloud_consent` cùng đồng ý ảnh `model.cloud_image_consent`.

Đổi model hoặc mức suy luận trong Admin chỉ thay tham số của yêu cầu Code Repro gửi tới OpenAI qua Codex App Server bằng tài khoản OAuth Codex của Owner. Phạm vi dữ liệu, cách che và điều kiện gửi ảnh tuân theo danh sách trên. Mức `high` có thể dùng nhiều quota ChatGPT hơn và kéo dài lượt xử lý. Audit, nhật ký và trace chỉ ghi mức suy luận công khai hoặc số token khi có số liệu, không lưu nội dung suy luận riêng của App Server.

Mức che trước khi gửi khác nhau theo nguồn. Tin Telegram, `facts` và tiêu đề/nội dung ticket qua bộ che của Code Repro: email thành `[email]`, số điện thoại thành `[phone]` (ngày giờ và ID tin dạng `[123]` được giữ), rồi gỡ thông tin xác thực và tham số URL. Đoạn code, subject commit và hướng dẫn tri thức qua bộ che bí mật của Code Repro, chỉ che thông tin xác thực; theo O9, bộ này giữ nguyên email, số điện thoại và ID tài khoản, nên chúng vẫn nằm trong dữ liệu gửi đi nếu có trong code hoặc commit.

**Hiện trạng consent phần chữ (đối chiếu code 2026-12-06).** Đường Code Repro, ở cả `router` lẫn `app_server`, không kiểm `model.cloud_consent` cho các mục chữ ở trên; `model.cloud_consent` chỉ quyết định ảnh (cùng `model.cloud_image_consent`) và provider của `[model]`. Điều này **lệch** với câu "Cloud text cần consent" ở đoạn Provider phía trên, vốn mô tả provider của classifier/trợ lý chứ không phải Code Repro. Có buộc Code Repro `app_server` vào `model.cloud_consent` hay không là **việc Owner quyết**; chưa đổi code consent trong lượt này.

Khi App Server lỗi, ca không rơi về router trong cùng ca (Owner Q4): ca đi theo đường xử lý nội bộ khi model gặp lỗi kỹ thuật như TG-34. Transport mặc định vẫn là `router`.

### TG-31 — Quyền write và sanitization

Repo API và nhãn do cấu hình/code cố định. Model và người gửi không thể chọn quyền, repo hoặc lệnh thực thi. Source và nội dung model phải qua xử lý chống mention, reference và Markdown injection. Đường tạo thông thường che email/số điện thoại trong quote. Link Telegram gốc do code dựng có thể bấm.

Theo quyết định Owner ngày 2026-12-07, **tiêu đề** ticket không còn bị escape HTML: dấu `>` hiện là `>`, không phải `&gt;` hay `&amp;gt;`, vì GitHub hiển thị tiêu đề như chữ thường và sẽ in nguyên thực thể. Tiêu đề vẫn bị vô hiệu hóa mention, reference, link và Markdown, vẫn che email/số điện thoại như trước. Phần **tóm tắt** và nội dung thân ticket vẫn escape HTML đúng một lần. Dữ kiện mà trợ lý đã làm sạch và lưu trong kế hoạch tạo ticket được khôi phục về dạng thường trước khi dựng ticket (chỉ khi sanitize lại cho đúng giá trị đã lưu), nên không bị escape lần thứ hai; kế hoạch đã lưu và SHA của nó không đổi. Cách này cũng được dùng khi dựng ticket tái diễn và khi hiển thị tiêu đề ứng viên sắp tạo.

Theo quyết định Owner ngày 2026-10-29, code trích xuất link nguồn HTTP/HTTPS hợp lệ, kiểm tra host IDNA, tối đa 2.000 ký tự, từ chối userinfo và loại trùng tối đa 10 link. Ở đường tạo thông thường, đích của dòng link nguồn do code dựng giữ cả email/số điện thoại và phần hiển thị qua sanitize. Link GitHub ở dòng này có thể tạo cross-reference trên đối tượng đích. Trong quote, link/reference vẫn bị vô hiệu hóa. Link nguồn là evidence của bug, vì vậy chỉ có link hợp lệ cũng đủ để bỏ câu hỏi tự động về evidence.

Trong các đường tạo ticket dùng bộ kiểm xuất bản W2-B, dữ liệu cho quote công khai, title, tóm tắt và thông tin có cấu trúc được che trước khi rút ngắn. Link nguồn qua cùng phép lọc, chỉ giữ phần an toàn. Ngoại lệ O10 chỉ áp dụng cho **phần trích nguyên văn tin gốc** khi GitHub xác nhận đúng repo đã duyệt `PersonalProjectJob/telegram-agent` (ID `1411467012`) private lúc khởi động và lúc render. Phần trích vẫn được xử lý chống mention, link, reference và Markdown injection. Nếu repo công khai, khác ID hoặc kiểm tra thất bại thì dùng đường quote đã che. Chỉ dùng cơ chế này khi Owner đã xác minh người có quyền xem. Ngoại lệ không áp dụng cho nội dung model, title, tóm tắt, nhật ký hay Evidence từ code. Đường tạo ticket tái diễn N9 tiếp tục dùng renderer, bộ lọc nội dung và quy tắc link nguồn hiện hành, kể cả khi Code Repro bật.

Trong TG-34, công cụ áp deny list và che secret khi đọc source. Issue và comment Evidence chỉ nhận các nhãn tổng hợp ở TG-34. Phạm vi đã duyệt cho tệp Telegram gốc qua đường tạo này gồm `PersonalProjectJob/telegram-agent`, độc lập với visibility. Việc đính kèm ở luồng cũ, gồm recurrence N9, giữ quy tắc tương ứng. O10 và comment Evidence cập nhật vẫn cần xác minh repo private. Quy tắc gửi dữ liệu lên model giữ theo TG-30.

Template là nội dung tin cậy được phát hành, không phải kênh chứa nội dung do user hay model cung cấp; các giá trị vẫn phải qua các biện pháp bảo vệ của code.

GĐ3 Microbig dùng token GitHub riêng, chỉ cho repo `PersonalProjectJob/microbig`, để tạo nhánh, PR và merge sau khi qua đủ cổng ở TG-17. Token không cấp quyền Workflows, Administration hay Secrets và chỉ tiến trình giao hàng đọc được. Tiêu đề và mô tả PR do code dựng, đã che nội dung riêng tư. Phản hồi ra nhóm nguồn theo TG-35.

GĐ3 Nexora dùng token GitHub riêng, chỉ cho hai kho `vlink-group/vlink-nexora` và `vlink-group/vlink-nexora-fe`, với cùng giới hạn. Chương trình lấy mã và xem phiếu dùng token chỉ đọc riêng. Agent không thấy token nào.

### TG-32 — Quota, dry-run và dữ liệu

Trong Listener Admin, chỉ Chủ được mở **Tin nhắn**. Mỗi đợt gom có một dòng, mới nhất ở trên. Lượt xử lý không thuộc đợt nào vẫn có dòng riêng. Danh sách ghi giờ, nhóm, dự án, người gửi, đầu tin và kết quả. Chọn dự án ở menu, lọc theo kết quả, nhóm, thời gian hoặc model. Tìm theo nội dung của bất kỳ tin nào trong đợt, tên người gửi, số ticket hoặc mã đợt. Máy chủ trả tối đa 50 dòng mỗi lần. Mở liên kết hoặc quay lại sẽ giữ bộ lọc.

Chọn một dòng để đọc các tin và xem ảnh có liên kết đã xác minh, cách bot hiểu yêu cầu, quyết định, lý do và kết quả. Số ticket mở trang ticket trong Admin. Chỉ hiện đã trả lời khi có biên nhận gửi thành công. Mở **Chi tiết kỹ thuật** để xem từng lượt, các vòng, đầu vào, bước lọc, đề xuất, công cụ, quyết định, model, token, thời gian và chi phí. Chọn một tin để xem các lượt dùng tin đó, kể cả khi nhiều tin dùng chung một lượt. Các địa chỉ cũ vẫn mở được. Trên điện thoại, quay lại danh sách bằng nút phía trên nội dung.

Tin mới không làm đổi dòng đang đọc. Chọn **Tải mới** khi có tin mới hoặc tạm dừng cập nhật. Nếu không đọc được dữ liệu, trang giữ kết quả cũ trong cùng phạm vi, báo lần đọc gần nhất và cho **Thử lại**.

**Tin nhắn** và **Chi phí** dùng chung bộ chọn dự án ở đầu menu. Mỗi dự án đánh số lượt từ 1, nên hai dự án có thể có lượt cùng số; tên dự án phân biệt chúng. Trước khi một nhóm được chuyển sang dự án riêng, các lượt của nhóm đó nằm trong dữ liệu của luồng chính và vẫn được tính cho dự án. Khi chưa đọc được dữ liệu của một dự án, trang nêu tên dự án đó và vẫn hiện phần còn lại. **Chi phí** chia theo dự án, ba giai đoạn, hoạt động, ticket và model. GĐ3 tính mọi phiên sửa mã, sửa lỗi CI và kiểm website thật có số token, kể cả phiên không đạt; phiên bị cắt trước khi Agent báo token thì không có số liệu. Dữ liệu của lần kết nối trước (dự án đổi chế độ hoặc thêm nhóm) không nằm trong các trang này.

Chỉ Chủ mở được **Chi phí**. **Xu hướng chi phí** chia cột theo giờ cho 24 giờ qua, theo ngày cho 7 hoặc 30 ngày qua. **Toàn bộ** chia theo tháng, hoặc theo ngày nếu lịch sử ngắn hơn 45 ngày. Mốc giờ theo giờ Việt Nam. Kỳ đã chọn tính lùi từ lúc xem nên cột đầu và cuối có thể chỉ gồm một phần giờ hoặc ngày. Chọn cột để xem khoảng thời gian, số lượt, chi phí từng giai đoạn và mở ticket tốn nhất trong cột đó. Dấu * cho biết có lượt chưa có giá, chưa cộng vào tổng.

Trên **Chi phí** và ô **Chi phí 7 ngày** của **Tổng quan**, dòng dưới số tiền so sánh với kỳ liền trước có cùng độ dài. Ví dụ **↑ 27,9% ($16.39)** nghĩa là chi phí tăng 27,9%, số tiền tăng nằm trong ngoặc. Nếu số tiền bằng nhau, dòng này ghi **Không đổi**. Khi chỉ phát sinh một trong hai khoản **API trực tiếp** và **Quy đổi API**, ô tổng chi phí chỉ hiện khoản đó.

Nếu thiếu nguồn dữ liệu, một trong hai kỳ còn lượt chưa có giá hoặc lịch sử chưa đủ, dòng này ghi **Chưa so sánh được**. Nếu chi phí kỳ trước bằng 0, trang ghi **Kỳ trước $0**. Chạm vào dòng so sánh hoặc dùng phím Tab rồi Enter để xem đầy đủ kỳ so sánh và lý do không có tỷ lệ. Trình đọc màn hình đọc cùng nội dung. **Toàn bộ** không so sánh.

Bảng ticket mặc định xếp **Tốn nhất** theo phần đã có giá, đưa ticket chưa có giá xuống cuối. Chủ có thể chọn **Mới nhất**. Trang giữ lựa chọn khi tải lại. Số ticket mở trang chi tiết trong Admin. Liên kết **GitHub** và tên dự án nằm cạnh số ticket. Ngày giờ và liên kết đến lượt gần nhất nằm cùng dòng bên dưới.

Trong từng cột giai đoạn và cột **Tổng**, số lượt chưa có giá nằm ngay dưới số tiền **Tạm tính**. Khi chưa tính được khoản nào, bảng ghi **Chưa có giá**. Trên màn hình vừa, mỗi ticket có một hàng tổng hợp và một hàng chi phí theo giai đoạn. Trên điện thoại, từng mục hiện thành một dòng có nhãn.

Quota issue tính create attempts kể cả sibling/unknown outcome; comment không tính issue quota. Upload quota riêng. Dry-run không GitHub write/upload/text notice, có thể download/validate và reaction TG-13. SQLite giữ text/context gốc được bảo vệ; logs/usage không giữ content. Usage giữ 90 ngày; test regression không phải accuracy AI hay SLA.

Rules mode lưu một dòng `classification_runs` cho mỗi lượt đánh giá, kể cả retry, lỗi và quyết định sớm không gọi model; không đổi quyết định hoặc thao tác của bot. Quyết định sớm được dùng trong `process()` ghi riêng với `phase=early`, trạng thái/luật đúng quyết định, `model_calls=0`, `proposal_json=NULL` và chỉ IDs; ví dụ câu hỏi `/question` và lời xã giao `ok`/`cảm ơn`. Quyết định MEDIA_ONLY sớm cũng được ghi. Một nhóm ghi trạng thái/luật trực tiếp; nhiều nhóm dùng `MULTI` và kết quả cấu trúc theo nhóm. `final_state` là quyết định rules tại thời điểm đánh giá, không phản ánh override hoặc kiểm tra lại ở giai đoạn thực thi; replay quyết định đã lưu không thêm lượt đánh giá. Chỉ nhánh bỏ qua đánh giá vì tài liệu chưa đọc và luồng classic (không rules) không có dòng này. `mode` hiện ghi `live` theo hợp đồng telemetry, không dùng cột này để chứng minh side effect hay dry-run đã gửi ticket.

Trong các lượt phân loại, proposal chỉ lưu IDs, tên trường, intent/loại lifecycle và cờ có task; không lưu giá trị dữ kiện, task text, trích dẫn, nội dung tin hay private reasoning. ID của pending merge/confirmation thuộc `topic_ref`, còn extract thuộc `message`; fingerprint của topic refs bao gồm topic_id và id_space để không trùng giữa hai chủ đề dùng cùng refs. Fingerprint lô chỉ dùng để truy vết, không deduplicate hoặc điều khiển xử lý. Token/chi phí cộng từ các lượt gọi thực tế; provider/model là lượt gọi cuối, fallback ghi cờ và mã lỗi, không ghi thông điệp lỗi tự do. `reasoning_tokens`, `finish_reason`, effort và tóm tắt suy luận hiện NULL. Các lượt phân loại chưa tự ghi `classification_tool_calls`; tham số tool chỉ giữ tên, kiểu, độ dài và IDs dạng số nguyên được chỉ rõ, không giữ giá trị thô hoặc nội dung lồng nhau.

Lượt Code Repro (TG-34) cũng được ghi vào ba bảng capture này, với `phase=code_repro` và `final_state=CODE_REPRO`, để Admin hiển thị trong **Tin nhắn** với nhật ký riêng (không nối vào luồng phân loại của cùng chủ đề). Mỗi lượt xử lý của một job là một dòng `classification_runs` (`turn_key=code_repro:<job>:<epoch>`, `id_space=topic_ref`); các lượt của cùng job gom thành một mục. Bước 1, nơi Listener tự đọc code, là lần gọi `seq=0` với `link=listener`; mỗi lần gọi model là `seq≥1`; mọi lần gọi tool, kể cả lệnh bị từ chối hoặc trùng, là một dòng `classification_tool_calls`. Nhật ký chỉ giữ trường tham số đã duyệt, che email, số điện thoại và secret, giới hạn mỗi chuỗi 200 ký tự. Với `search_code`, Chi tiết kỹ thuật giữ câu truy vấn đã che email, số điện thoại, secret và dãy số độc lập từ 9 chữ số trở lên, kể cả khi giữa các chữ số có một dấu cách hoặc dấu gạch ngang. Câu truy vấn đã che được giữ tối đa 80 ký tự, cùng độ dài gốc (`query_chars`). Với truy vấn được phép ở công cụ khác, gồm `find_modules`, chỉ giữ `query_chars`. Giá trị truy vấn `null` được giữ nguyên. Kết quả chỉ lưu id, điểm, path, khoảng dòng và số lượng, không lưu dòng code, subject commit hay nội dung tin. Nhật ký chỉ lưu kết luận đã qua kiểm tra và yêu cầu gọi tool đã lọc, tối đa 20.000 ký tự mỗi lượt gọi. Lượt bị từ chối chỉ ghi metadata và mã lỗi cố định. Lỗi hợp đồng chi tiết có dạng `invalid_contract:<detail>:<trường>`, tối đa 120 ký tự. Nếu vượt trần, phần tên trường được thay bằng `<n>fields`. Với khóa ngoài hợp đồng, mã là `invalid_contract:unknown_field:` và phần tên trường để trống, vì nhật ký không chép tên khóa do model tự đặt. Nhật ký bỏ nội dung phản hồi bị từ chối và phần suy luận tự do. Ghi capture là best-effort, nằm ngoài transaction của worker, lỗi không làm đổi kết quả Code Repro. Các dòng này giữ 90 ngày theo `[assistant] retention_days` và quy tắc xoá bên dưới. Admin cập nhật lượt đang chạy bằng event `run.created`/`run.updated` sẵn có, không thêm loại event mới.

`[assistant] retention_days` mặc định 90, chỉ chấp nhận số nguyên 1–3650; áp dụng riêng cho `classification_runs` và `classification_tool_calls`, dọn tối đa mỗi giờ, xóa tool rows trước run rows theo lô tối đa 5000. Không áp cấu hình này cho `model_usage` (vẫn quy tắc 90 ngày riêng), hội thoại hay journal cũ. Tối đa mỗi giờ bổ sung `ticket_ref` từ `messages.issue_url` cho lượt dưới 7 ngày, chỉ một nhóm, `id_space=message`, trạng thái READY/APPEND/APPEND_CLOSED/RELATED và chưa có link; không đổi bảng nguồn. Lỗi logging bị cô lập, không commit hoặc rollback transaction của luồng khác. Hàng đợi bộ nhớ là lớp phòng vệ, không phải nguyên nhân thiếu log production: nếu transaction đang mở, giữ metadata riêng từng Store, tối đa 500 lượt, kèm INFO số lượt chờ tối đa một lần mỗi phút. Lượt ghi kế tiếp khi an toàn hoặc mỗi lần maintenance sẽ ghi FIFO, mỗi dòng trong transaction riêng, trước khi xét lịch retention. Lỗi riêng của dòng do binding/ràng buộc thì bỏ dòng đó, cảnh báo có đếm và tên lớp ngoại lệ tối đa một lần mỗi phút rồi tiếp tục dòng sau; lỗi kết nối/lưu trữ giữ dòng chờ nhưng không chặn retention/backfill khi connection không nằm trong transaction. Maintenance gặp transaction đang mở thì trở về yên lặng, không cảnh báo startup. Khi đầy, bỏ lượt cũ nhất và cảnh báo số lượt bị bỏ tối đa một lần mỗi phút. Shutdown thử flush trước khi đóng Store, vẫn không can thiệp transaction của bên gọi; hàng đợi chưa ghi không bền qua tiến trình thoát. `usage-daily` chỉ đọc và xuất JSON theo ngày địa phương (mặc định +07:00), provider/model, outcome/token/cost từ usage và số lượt phân loại theo phase/final_state; database cũ thiếu hai bảng vẫn đọc được.

`[thinking] enabled` mặc định true khi thiếu cấu hình; false + restart quay về semantic path cũ, giữ mọi journal/reservation/result bền vững. Migration chỉ thêm bảng, không xóa/đổi dữ liệu cũ. Journal quyết định hiện chưa có automatic retention; dữ liệu ngắn chỉ gồm IDs/labels/provenance, operator phải quản lý storage theo chính sách SQLite đang có.

### TG-33 — Template nội dung ticket/notice

Layout và wording ticket, comment và phản hồi group lấy từ bộ Markdown đóng gói tại `listener/templates/github-ticket/`; thay đổi bằng PR và release, không có thư mục override hoặc hot reload. Validator kiểm tra tập tệp, block, slot, cú pháp và nội dung tĩnh trước khi chạy; template hỏng làm `run` và `check-config` thoát mã 2. Fingerprint SHA-256 xác định bộ template và được ghi lúc chạy, xuất qua `check-config` và preview reformat.

Khung phản hồi và câu cảnh báo Ops của GĐ3 nằm riêng tại `listener/templates/delivery/replies.md` (TG-35), cũng đổi bằng PR và release. Thiếu tệp này thì tác vụ gửi GĐ3 không chạy; GĐ1 không phụ thuộc vào tệp.

Code giữ marker nguồn, title, nhãn, sanitize/redact, liên kết do code dựng, link nguồn, quote, logic chọn template, điều kiện thiếu và giới hạn; template điều khiển thứ tự, heading, nhãn, câu chữ và các phần tùy chọn. Giá trị từ user/model chỉ là dữ liệu đã xử lý, không được diễn giải thành directive của template (TG-31).

### TG-34 — Kiểm mã và xử lý ticket theo phân loại GĐ1

<!-- gd2-business -->
GĐ1 phân loại, tạo ticket hoặc bổ sung đúng ticket gốc. Khi kho công cụ GĐ2 hoạt động, GĐ1 chuyển yêu cầu đã ghi thành công cho Assistant QA mà không chờ kiểm mã.
Assistant giữ loại yêu cầu và đọc cả phần bổ sung. Với Bug, hãy đối chiếu hiện tượng. Với Task, hãy xác định phạm vi và đề xuất tiêu chí nghiệm thu. Với Feedback, hãy giữ ý kiến của người gửi. Đề xuất tính năng cần thêm tiêu chí nghiệm thu.
Ưu tiên thông tin đính chính mới nhất. Với Task, phân biệt đề xuất nghiệm thu với việc đã thực hiện. Với Feedback, tách vấn đề khỏi đề xuất. Nếu chưa có căn cứ, giữ trạng thái chưa xác minh. Khi cần xác minh logic, hãy dùng Code Repro. Khi không có màn hình phù hợp, chỉ đánh giá phần có căn cứ từ mã. Khi cần quan sát giao diện, hãy chọn đúng màn hình và vai được cấp. Kết quả đọc mã chỉ mô tả hiện trạng. Chỉ kết luận tái hiện Bug khi có đối chứng và ảnh đã kiểm. Nếu thiếu căn cứ, nêu điều chưa xác minh.
Assistant tự chọn công cụ và thứ tự kiểm theo yêu cầu mới nhất, tài liệu nghiệp vụ, hướng dẫn QA và kết quả vừa nhận. Có thể đọc lại tài liệu, đổi truy vấn, tra mã khi đang xem giao diện hoặc mở lại màn hình được cấp quyền. Tôn trọng yêu cầu chỉ tra mã. Khi chuyển phân hệ, dùng căn cứ của đúng phân hệ. Khi mở lại trình duyệt, chọn lại hai mốc ảnh trong cùng phiên. Mỗi phiên bản chỉ cập nhật đúng ticket gốc một lần.
Khi kiểm giao diện, Assistant (Astra và Flash) thao tác tự do qua Playwright MCP nguyên bản theo hướng dẫn Markdown và Business DOCS, không qua lớp chặn nghiệp vụ hay lọc quyền bằng Python. Xem ảnh gốc toàn bộ vùng Webapp đang hiển thị; có thể giữ ảnh đầu phiên hoặc chọn lại mốc trước khi đối chiếu. Nếu phiên ngắt trước khi có kết quả, coi mục tiêu đó là chưa xác minh.
Chọn hướng dẫn theo phân hệ. Khi đọc mã gặp lỗi tạm thời hoặc không tìm thấy kết quả, có thể đổi truy vấn, kiểm giao diện theo quyền hoặc dừng ở mức chưa xác minh.
<!-- /gd2-business -->

**Dự án Telegram có repo riêng.** GĐ2 chỉ có cho Microbig và chạy bằng vòng Agent ở TG-17: tệp vai trò, DOCS và mã của Microbig, trình duyệt mở website Microbig. Mỗi lần kích hoạt có dữ liệu riêng. Không đọc thư mục ticket, tài liệu sản phẩm hoặc cấu hình chụp màn hình của Nexora cho dự án khác, không dùng phiên QA của Nexora. Dự án khác chỉ có GĐ1 cho đến khi Owner duyệt GĐ2 riêng. Worker GĐ2 cũ theo dự án (`gd2-worker --project-id`) đã gỡ khỏi mã nguồn. Khi tài khoản của model đang chọn hết hạn mức, GĐ2 của Microbig tự chờ rồi chạy lại, không tính là lượt hỏng của ticket.

Khi bật Assistant qua App Server, dùng cùng cơ chế bàn giao yêu cầu, ảnh, phân tích và kết quả theo phiên bản. Kho riêng nằm dưới `/data/agentfleet/gd2/projects/<ID-repo>/<lần-kích-hoạt>/`. Chỉ bật lưu ảnh khi đã cấu hình mốc bàn giao và cấp thư mục dự án riêng. Áp dụng cùng thời hạn dọn ảnh với luồng chính. Khi có bổ sung, chỉ giữ ảnh của lượt mới. Không đăng tệp Telegram gốc lên GitHub.

GĐ2 chỉ cập nhật phần do Listener quản lý trong ticket gốc, qua dịch vụ ghi riêng giữ đúng repo, ID và tài khoản; Agent không cầm quyền đó. Trước khi bật, thư mục riêng của ID repo có quyền 0700 cho tglistener.

Với Bug, Task và Feedback, Assistant tự chọn tài liệu theo yêu cầu mới nhất và phân hệ cần kiểm. Phạm vi gồm 155 tài liệu nghiệp vụ Nexora tại phiên bản đã duyệt, hướng dẫn QA, Knowledge và bốn kỹ năng qa-tester, test-generator, e2e-setup, evidence. Khi bật Agent Loop, Assistant dùng phiên Codex riêng cho từng phiên bản ticket. Listener chỉ chuyển thông tin của ticket đó, tối đa bốn ảnh đầu vào, kết quả tra cứu có căn cứ và trang tài liệu đã lọc. Tài liệu không cấp thêm quyền.

Assistant đọc yêu cầu, đối chiếu ảnh và chọn công cụ theo kết quả vừa nhận. Để lập và điều chỉnh kịch bản giao diện, Assistant dùng tài liệu nghiệp vụ liên quan và kỹ năng test-generator. Assistant quyết định thời điểm tra cứu. Nếu tài liệu có nhiều trang, Assistant theo dõi vị trí đọc tiếp cho đến hết. CodeGraph cung cấp gợi ý để tìm mã. Assistant trích dẫn mã sau khi đối chiếu đúng phiên bản nguồn. Khi công cụ chưa tìm thấy kết quả, Assistant có thể đổi truy vấn, chọn màn hình phù hợp hoặc dừng ở mức chưa xác minh.

Trong thời gian được cấp cho một lượt, Assistant quyết định số lần tra cứu, số tài liệu cần đọc và thời điểm chuyển giữa kiểm mã và kiểm giao diện. Ví dụ, khi hình đăng bị cắt, Assistant có thể xem bài đăng, tra cách hiển thị ảnh trong mã, mở lại trang và so sánh cùng một bài ở hai thời điểm. Mỗi lần mở mới thay thế màn hình trước. Assistant dùng điều khiển và ảnh của phiên mới. Khi đủ căn cứ, Assistant chọn một cặp ảnh trong cùng phiên, tự kết luận rồi kiểm lại biên nhận.

Với lượt mới, Playwright MCP gửi cho Assistant đã được cấp quyền ảnh PNG nguyên bản của vùng Webapp đang hiển thị cùng các điều khiển để thao tác. Assistant xem cả chữ, hình ảnh, màu sắc và bố cục. Mọi nội dung đang hiển thị đều có thể xuất hiện trên ticket, kể cả thông tin cá nhân hiển thị trong tài khoản thử. Hệ thống giữ nguyên kích thước và nội dung ảnh, không cắt, che, tô viền hay ghi chú lên ảnh. Chỉ hai thời điểm trước và sau được chọn làm bằng chứng. Các ảnh trung gian phục vụ quan sát trong phiên. Nhật ký chỉ giữ thao tác, mã lỗi khi có và biên nhận. Nội dung trang không cấp thêm quyền. Nhân viên được tương tác để kiểm tra giao diện trong quyền đọc của tài khoản. Chủ cửa hàng chỉ chuẩn bị dữ liệu QA khi có yêu cầu và quyền tương ứng. Xóa, gửi ra ngoài và giao dịch vẫn cần phê duyệt riêng.

Với Bug, Assistant cho biết đã quan sát hay chưa quan sát thấy hiện tượng sau khi thực sự kiểm tra. Với Task và Feedback, Assistant đối chiếu hành vi được yêu cầu. Một nút có thể vẫn hiển thị trong cả hai trường hợp. Khi thiếu dữ liệu hoặc không thực hiện được thao tác cần thiết, Assistant ghi nhận chưa xác minh. Hệ thống lưu hai thời điểm trong cùng phiên, kết luận của Assistant và biên nhận của đúng ticket.

Sau khi hệ thống xác nhận vai và màn hình được phép, Assistant gửi trực tiếp từng thao tác cho Playwright và nhận lại trạng thái, điều khiển cùng ảnh của lần đó. Kênh thao tác không có quyền lưu ảnh vào kho hoặc đăng lên GitHub. Khi gặp lỗi, vận hành xem bước dừng và mã lỗi trong nhật ký. Mất kết nối chỉ cho biết phiên đã ngắt. Nếu chưa có lý do cụ thể, giữ nguyên phần chưa rõ.

Nếu điều khiển biến mất, hãy đối chiếu với trạng thái trước đó. Khi ảnh bị cắt, đối chiếu nội dung nhìn thấy trên ảnh màn hình với ảnh tham chiếu và tài liệu nghiệp vụ. Khi trình duyệt gặp lỗi trước khi chốt ảnh và lượt điều tra còn hoạt động, Assistant có thể mở lại trong phạm vi được cấp. Listener không tự phát lại thao tác. Khi đã lưu ảnh, Listener kiểm biên nhận và đưa kết quả cũ cho Assistant xem lại. Listener chỉ cập nhật ticket gốc một lần và giữ lại lượt chưa rõ kết quả ghi để đối soát.

Khi Codex hết hạn mức trước lần gọi công cụ đầu tiên của phiên, Assistant có thể dùng DeepSeek Flash nếu Admin đã bật dự phòng cho loại dữ liệu tương ứng. Dự phòng có thể tra cứu theo quyền đã cấp. Astra và Flash dùng chung công cụ kiểm trình duyệt. Flash chỉ nhận nội dung giao diện và ảnh gốc khi có quyền riêng cho màn hình QA và quyền dùng ảnh trên đám mây. Nếu thiếu quyền, Flash chỉ dùng tài liệu, mã và các nguồn đã được cấp. Nếu Codex hết hạn mức sau khi công cụ đã chạy, hệ thống giữ biên nhận và dừng phiên lỗi. Khi không xác minh được quyền, nguồn hoặc phiên bản ticket, hệ thống dừng trước khi ghi.

Khi bật bàn giao thư mục, Listener chỉ tạo hồ sơ cho ticket mới đã xác định đúng đích. Mỗi ticket có một thư mục theo phân loại gốc. Assistant nhận địa chỉ thư mục, nạp yêu cầu đã lọc và tối đa bốn ảnh Telegram của lần gửi hiện tại. Khi có bổ sung, giữ lời đính chính và thay bộ ảnh đầu vào. Nếu không xác minh được thư mục, phiên bản hoặc ảnh, dừng khâu phân tích. Không tạo lại issue hay comment chỉ vì lưu thư mục bị lỗi.

Assistant dùng `read_ticket` để đọc yêu cầu và ảnh trong đúng thư mục được giao. Nếu Assistant dừng hoặc yêu cầu đường dẫn khác, hệ thống dừng xử lý lượt đó. Với Feedback, giữ cả đối tượng mà người gửi nhắc đến nếu GĐ1 đã xác định được. Đối chiếu từng ảnh với yêu cầu và các module tìm thấy trong mã nguồn. Nếu ảnh và nội dung chưa khớp, Assistant có thể tra cứu thêm. Khi chưa giải quyết được mâu thuẫn, dừng với kết quả chưa xác minh. Nhật ký của từng phiên bản ghi các bước đọc, số ảnh và lựa chọn công cụ, không chép lại nội dung tin hay ảnh.

Ảnh Telegram được lưu riêng tối đa bảy ngày trên gateway. Không đính ảnh gốc vào issue hoặc comment. Chỉ dùng Vision đã được cấp quyền để nhận diện màn hình qua điều hướng hoặc thành phần giao diện. Nếu không rõ hoặc ảnh mâu thuẫn, giữ kết quả chưa xác minh. Nội dung ảnh không cấp quyền và không được dùng làm bằng chứng đã tái hiện. Khi cập nhật ticket, chỉ dùng ảnh do Playwright tạo đã qua kiểm tra theo quyền hiện hành.

Assistant quyết định cách kiểm từ tài liệu nghiệp vụ và hướng dẫn vai QA. Không xét lại mức độ đầy đủ của các trường đã được GĐ1 chấp nhận. Mỗi dữ kiện vẫn phải đối chiếu được với nguồn của ticket. Khi tra mã có thể tìm bằng cụm từ tiếng Việt hoặc tên có dấu nối. Khi kiểm giao diện theo kịch bản, Assistant chọn màn hình và thao tác theo vai đã cấp mà không phải đoán tên hàm. Việc lưu kết quả trên ticket vẫn theo quyền riêng.

```mermaid
flowchart TD
    A([Nhận thư mục ticket]) --> B{Assistant chọn bước tiếp}
    B -->|Cần ngữ cảnh| C[Đọc ticket và tài liệu]
    B -->|Cần kiểm mã| D[Đối chiếu nguồn đã ghim]
    B -->|Cần quan sát| E[Thao tác qua Playwright theo vai được cấp]
    C --> B
    D --> B
    E -->|Nhận kết quả| F[Assistant xem ảnh nguyên bản]
    E -->|Phiên ngắt| B
    F --> B
    B -->|Đủ căn cứ| G[Chốt kết quả và bằng chứng]
    B -->|Không đủ căn cứ| H([Ghi nhận chưa xác minh])
    G --> I([Cập nhật ticket gốc một lần])
```

Assistant chỉ chọn trong danh sách công cụ do hệ thống cung cấp. Việc đăng ký công cụ không cấp thêm quyền. Nếu phiên bản tài liệu hoặc công cụ thay đổi khi đang xử lý, Listener giữ lại lượt cũ để đối soát.

Người gửi có thể báo việc và bổ sung thông tin mà không phải đợi tra cứu mã nguồn. Listener chỉ giao việc sau khi đối chiếu được nhóm nguồn, quyết định, bản ghi GitHub và thông báo xử lý. Khi công cụ gặp lỗi, ticket vẫn tồn tại. Nếu chưa rõ kết quả ghi, Listener đối soát trước khi thử tiếp.

```mermaid
flowchart TD
    A([Yêu cầu đã phân loại]) --> B[Ghi hoặc bổ sung ticket]
    B --> C{Đủ biên nhận?}
    C -->|Chưa| D[Chờ đối soát]
    C -->|Có| E[Assistant chọn cách kiểm]
    E --> F[Đối chiếu mã nguồn]
    E --> G[Quan sát giao diện]
    F --> E
    G --> E
    E -->|Đủ căn cứ| H[Kiểm bằng chứng]
    E -->|Chưa thể kết luận| J([Ghi nhận chưa xác minh])
    H --> I([Cập nhật ticket gốc])
```

```mermaid
stateDiagram-v2
    [*] --> GhiTicket
    GhiTicket --> DoiSoat : Chưa rõ kết quả
    DoiSoat --> KiemTra : Xác minh được đích
    GhiTicket --> KiemTra : Đã xác nhận
    KiemTra --> Cho : Thiếu căn cứ
    KiemTra --> HoanTat : Đã đối chiếu
    HoanTat --> KiemTra : Có bổ sung hợp lệ
    HoanTat --> [*]
```

Khi yêu cầu nêu rõ, chủ cửa hàng thử có thể tạo danh mục dịch vụ QA hoặc đổi tên danh mục do chính công cụ tạo. Assistant không tự xóa, giao dịch, thay quyền hay gửi thông báo ra ngoài.

Với trang chủ nhân viên, thu nhập và thanh toán, cửa hàng, lịch, phiếu việc hoặc TaxIQ, Assistant dùng phiên Staff riêng và chỉ kiểm nội dung hiển thị trên màn hình cá nhân. Khi chưa cấp cửa hàng, phiên phải chưa có liên kết. Khi đã cấp, Assistant kiểm trước và sau khi chụp rằng nhân viên có đúng một liên kết đang hoạt động với cửa hàng đã duyệt. Chỉ đọc lịch và danh sách phiếu việc của nhân viên tại cửa hàng đó. Nếu thiếu phiên, sai hồ sơ, sai liên kết, dữ liệu chưa tải đủ hoặc cần thao tác ghi, dừng kiểm giao diện và nêu rõ giới hạn. Không dùng phiên chủ cửa hàng thay cho nhân viên. Không xác nhận đã tái hiện khi chỉ có dữ liệu từ mã nguồn.

Playwright chỉ sửa phần GĐ2 của issue gốc theo quyền đã cấp. Kiểm độc lập nhãn, phiên bản, nội dung, ảnh và mục đích trước khi lưu. Phiên QA đọc lại và đối soát khi mất phản hồi. Giữ bằng chứng cũ nếu bản bổ sung chỉ có chữ và chưa thể thay thế cặp ảnh đã công bố an toàn.

Assistant dùng phần hướng dẫn lập ca đã duyệt từ skill `test-generator` trong bản mã Nexora đã ghim. Danh mục, gợi ý GĐ1 và Codegraph giúp tìm mã. Khi trích dẫn mã, Assistant đối chiếu trực tiếp dòng mã của đúng phân hệ và phiên bản. Khi skill thay đổi, việc lập ca dừng để rà soát. Số lượt mở trình duyệt gồm cả lần thử lại. Bật ghi dữ kiện và cho phép đăng ảnh lên ticket là hai quyền riêng.


#### Tương thích với quy trình cũ và các bản thử

Phần dưới lưu quy trình cho môi trường chưa bật kho GĐ2 và các lượt cũ đang chờ đối soát. Khi kho GĐ2 hoạt động, quy trình đầu mục TG-34 áp dụng cho cả ticket mới và tin bổ sung. Hệ thống không lập lại lượt kiểm cũ.

API cấu hình Code Repro dự kiến trước đây dùng dữ liệu chữ giả để thử, chạy một vòng công cụ giả và kiểm kết quả cuối. Hệ thống kiểm ID model ở cả lượt yêu cầu công cụ và lượt trả kết quả. App Server và Router là hai kết nối có bài thử Code Repro. Khi chọn DeepSeek trực tiếp, Admin báo adapter chưa hỗ trợ thử Code Repro. Admin hiển thị lựa chọn Code Repro có hiệu lực ở thẻ App Server. Dữ liệu dự kiến cũ vẫn được giữ cùng lịch sử.

Khi bật Code Repro trong rules mode, bug/task mới ở trạng thái READY được giữ quyền xử lý theo đúng chủ đề, nguồn và nhóm trong lô. Lượt tái hiện chạy nền từng case bằng công cụ chỉ đọc. Lúc ghi nhận lượt chờ, bot chưa tạo case ghi GitHub, chưa giữ lượt upload/POST/notice. Khi khởi động lại, tiếp tục đúng checkpoint đã có chủ. Nhóm độc lập trong cùng lô vẫn xử lý được. Feedback, ticket tạo tay và lần tái diễn sau khi ticket cha đóng theo TG-18/N9 không đi qua lượt tái hiện tạo mới. Lần tái diễn giữ nguyên quy tắc ticket liên quan, không thêm Evidence hay Status của Code Repro.

Bot đọc code theo đúng nền tảng và SHA đã ghim. BE dùng `master`, Webapp dùng FE `master`, App dùng FE `app-master`. Code lấy từ bản đồng bộ theo lịch, có cờ cũ khi bản đọc không còn khớp trạng thái đồng bộ. Tri thức và danh mục đến từ Knowledge MCP theo SHA đã xác minh. Nếu MCP lỗi, chỉ dùng gói dự phòng đã duyệt và khớp SHA cùng digest; Evidence ghi nguồn tri thức thực tế. Khi model, Git hoặc Knowledge gặp lỗi kỹ thuật, ticket vẫn được tạo nếu qua các kiểm tra nghiệp vụ, với dòng “Chưa tái hiện được trên code”. GĐ1 chỉ xác minh trên source code. Danh sách chặn O11 áp dụng khi đọc file, xem lịch sử, liệt kê và tìm kiếm trên cây Git đã ghim.

Khi nguồn nêu rõ tab hoặc mục trên Webapp, GĐ1 ưu tiên đúng màn hình trong danh mục. Ví dụ, mục việc làm và mục kết nối cùng ở Community. Nếu chỉ biết người dùng đang ở mục kết nối thì chưa đủ căn cứ phân biệt gọi điện với nhắn tin.

**GĐ2 · Kiểm tra luồng Bug trong môi trường mô phỏng.** Sau khi GĐ1 xác nhận báo lỗi, Listener kiểm tra nguồn, lập kịch bản theo tin và đối chiếu màn hình trước và sau thao tác. Trong bản thử liên thông, một báo lỗi văn bản đủ điều kiện tạo một ticket giả có hai ảnh đã che. Khi kiểm tra lại cùng mục tiêu và kết quả thay đổi, một bình luận kèm cặp ảnh mới được gửi đến đúng ticket còn mở. Nếu thiếu đối chứng, thiếu quyền hoặc chưa rõ việc gửi thành công, Admin hiển thị trạng thái của chính lượt đó. Khi chưa rõ kết quả thì giữ để đối soát và không tự gửi lại. Công việc, đề xuất tính năng và góp ý tiếp tục theo GĐ1. Mốc này chưa cấp quyền chạy GĐ2 trên hệ thống thật.

Bản thử GĐ2 cho QA đối chiếu mã module với vai, màn hình, thao tác và vị trí trong mã nguồn mà GĐ1 đã kiểm. Cần đúng phiên bản danh mục và mã nguồn Webapp, máy chủ. Khi thiếu căn cứ hoặc nhiều chức năng cùng khớp, QA nhận lý do cần kiểm thêm. Bản xem trước không cho phép mở trình duyệt, đính tệp hay đăng ticket. Các điều kiện tạo và bổ sung ticket hiện hành vẫn giữ nguyên.

**GĐ2 · Hồ sơ chụp nội bộ.** Mỗi lượt chụp giao diện có [hướng dẫn tái hiện và nhật ký gọi công cụ](../04-tasks/code-repro-runtime-noissue_evidence-plan_261214_v1.0.0.md#7-solution-vs-codebase) riêng, tra theo ticket và mã lượt. Nếu chưa thể tạo đủ hai tệp, worker dừng trước khi gọi trình duyệt. Khi mất phản hồi, worker đối chiếu lại ảnh của lượt đó. Nếu thông tin ảnh khác với kết quả chụp đã nhận, worker giữ cặp ảnh ở trạng thái chưa xác minh. Task, Feedback và Bug bị chặn trước bước chụp không tạo hồ sơ ảnh.

**GĐ2 · Cập nhật ticket Bug của GĐ1.** Mặc định worker lưu cặp PNG nguyên bản và hồ sơ chụp, chưa cập nhật ticket. Khi bật `publish = true` trong `[gd2]` ở chế độ live và đủ quyền, Playwright đính ảnh trực tiếp vào ticket gốc và xác minh từng tệp. Nếu hai ảnh giống hệt nhau, hai mốc có thể dùng chung một tệp. Worker lưu cả hai liên kết, mã băm và kích thước trước khi cập nhật nội dung ticket còn mở qua trình soạn thảo GitHub. Phần GĐ2 ghi các bước kiểm tra, ảnh trước và sau cùng kết quả quan sát. Worker giữ nguyên tiêu đề, nhãn, phần Evidence cuối bài và nội dung ngoài phần GĐ2. Worker không đăng bình luận hay gửi nhật ký nội bộ.

Khi làm mới ticket theo TG-18, GĐ1 chỉ so và lưu mã băm nội dung do mình quản lý. GĐ1 giữ nguyên phần GĐ2 trước khối Evidence cuối bài hoặc ở cuối ticket nếu không có Evidence. Nếu nội dung ngoài phần GĐ2 bị sửa, hoặc dấu phân cách bị thiếu một đầu, đảo thứ tự hay lặp lại, GĐ1 dừng cập nhật.

Lần đăng đầu, worker đối chiếu bản ghi GĐ1. Khi người vận hành yêu cầu chụp lại, worker chỉ thay phần GĐ2 nếu mã băm phần này khớp với lần đăng đã xác minh trong cơ sở dữ liệu riêng. Cả hai bên đều đọc lại toàn bộ nội dung sau khi sửa. Khi chưa rõ kết quả ghi, worker chỉ đọc lại để đối soát. Worker chỉ đọc cơ sở dữ liệu Listener.

Mỗi lần tải ảnh lên, worker dùng quyền đọc mới có hiệu lực tối đa 30 giây trong thời gian đã duyệt, chỉ cho đúng cặp ảnh đã xác minh của lần chụp đó. Đọc lại không tốn thêm lượt chụp. Nếu đã lưu liên kết thì lần thử sau dùng lại chúng. Tùy chọn này không cấp quyền triển khai hay bật dịch vụ.

Trước lần gọi model đầu tiên, Listener chọn module có điểm phù hợp, tìm chuỗi trong phạm vi module và đọc các đoạn quanh kết quả tại SHA đã ghim. Bước 1 tìm ứng viên trong cả BE, Webapp và App. Khi ít nhất 50% số từ tiếng Việt trong tin có dấu, từ khóa một tiếng phải khớp dấu và biến thể không dấu của cùng từ khóa trong module bị bỏ qua. Dưới ngưỡng này, bước 1 so khớp theo dạng bỏ dấu. Khi bằng điểm, Listener ưu tiên nền tảng khi tin chỉ nêu một nền tảng, rồi cụm từ khóa khớp dài hơn, sau đó theo thứ tự BE, Webapp, App và mã module. Nếu tìm rỗng và bước 1 chưa bị đánh dấu dở dang, Listener thử đọc tối đa 80 dòng đầu một file chính của module. Khi một đối tượng tìm kiếm gặp `timeout` hoặc `git_failed`, Listener bỏ qua các lần tìm tiếp theo ở đối tượng đó trong bước 1, vẫn tìm ở các đối tượng khác và đọc các kết quả đã có trong giới hạn của bước này. Khi phải cắt bớt dòng để gói bằng chứng vừa giới hạn, Listener dừng các lần đọc tiếp theo ở bước 1. Chỉ những dòng hiện trong bằng chứng gửi model mới được tính là đã đọc và có thể dẫn chứng, áp dụng cho cả router và Codex App Server.

Listener gửi thông tin từng lần tìm trong `host_evidence.searches`. Bước 1 lấy trang đầu. Khi còn trang, model có thể gọi `search_code` với cùng đối tượng, câu truy vấn và phạm vi, kèm `cursor` do công cụ trả. Model có tối đa ba lượt gọi thêm công cụ, mỗi lượt chạy tối đa bốn lệnh. Các lệnh dư nhận `limit_reached`. Riêng App Server từ chối phản hồi có hơn 16 lệnh với mã `schema`.

Model gửi cả trường nguyên nhân (`cause`) và tác động (`impact`), dùng chuỗi rỗng cho trường không áp dụng. Nếu thiếu một trong hai trường, Listener tự điền chuỗi rỗng cho trường đó. Khi thiếu dòng chứng minh nguyên nhân hoặc vùng sửa, model dùng `need_info` kèm ít nhất một câu hỏi. Listener chỉ nhận kết luận `not_found` nếu đã có ít nhất một lần tìm quét hết phạm vi của nó (`cursor=null`, `scan_incomplete=false`). Nếu có lần tìm thành công nhưng chưa lần nào quét hết, Listener từ chối với lý do `search_incomplete`. Nếu chưa có lần tìm thành công, lý do là `search_required`.

Model của lượt tái hiện chọn bằng `code_repro.transport`: mặc định `router`; `app_server` dùng Codex App Server trên cùng máy. Với `app_server`, dữ liệu của ca được gửi tới OpenAI qua tài khoản OAuth Codex do Owner cấu hình: nội dung tin Telegram của ca (đoạn trích đầu và `get_messages`), tiêu đề/nội dung ticket (`get_ticket`), subject commit (`file_history`), đoạn code Nexora đã đọc, hướng dẫn tri thức, và ảnh Telegram chỉ khi có `model.cloud_consent` cùng `model.cloud_image_consent`. Danh sách đầy đủ, mức che dữ liệu và hiện trạng consent phần chữ (code không kiểm `model.cloud_consent` cho phần chữ; việc Owner cần quyết) nằm ở TG-30. Ca không rơi về router trong cùng ca. Bot chạy công cụ chỉ đọc và kiểm bằng chứng trước khi xét cổng tạo ticket theo mẫu hiện hành.

Các phiên App Server dùng cùng tài khoản Codex được điều phối bằng khóa phiên. Khi gần đến lúc làm mới token, một phiên giữ khóa độc quyền để các phiên khác chờ. Nếu khóa bận khi bắt đầu một ca Code Repro, bot thử kết nối lại tối đa hai lần, mỗi lần cách nhau 20 giây. Khi đổi hoặc quay về tài khoản, Admin cần khóa độc quyền. Nếu phiên khác giữ khóa, Admin báo thử lại sau và giữ tài khoản hiện tại.

**Tài khoản Codex dùng chung cho App Server.** Owner quản lý cùng một danh sách qua CLI trên máy chạy bot và mục **AI & Provider → Codex** trong Admin. Mỗi tài khoản có tên gợi nhớ và phiên đăng nhập riêng. Danh sách hiện email đã che, gói, kết quả kiểm tra và lần xác minh thành công gần nhất. Thêm và đăng nhập lại dùng mã thiết bị OpenAI chỉ hiện cho phiên yêu cầu. Đăng nhập lại phải khớp danh tính đã lưu. Thêm, kiểm tra và hết hạn mức đều giữ nguyên lựa chọn.

**Mức đã dùng của tài khoản Codex.** Trang **AI & Provider** hiện phần trăm đã dùng của từng hạn mức mà OpenAI báo cho mỗi tài khoản, thường là tuần và 5 giờ. Từ 80% trở lên có thêm giờ làm mới. Số được đọc mỗi 5 phút và ngay sau khi thêm, kiểm tra hoặc chuyển tài khoản. Việc đọc không gọi model nên không tốn hạn mức, và không thể làm mới hay làm mất phiên đăng nhập. Số cũ hơn 30 phút không được hiện. Tài khoản lâu không dùng cần bấm **Kiểm tra** để đọc lại. Mức này chỉ để xem: hệ thống không tự chuyển tài khoản.

**Mức đã dùng của các hãng khác.** Mỗi hãng đã kết nối hiện số mà chính hãng đó cho đọc, cũng 5 phút một lần và ngay sau khi kết nối:

| Hãng | Hiện trên trang |
|---|---|
| Antigravity | Phần trăm đã dùng theo từng nhóm model, thường là tuần và 5 giờ |
| DeepSeek, Moonshot AI | Số dư còn lại |
| OpenRouter | Phần trăm đã dùng nếu khóa có hạn mức; không có thì số tiền đã tiêu trong tháng |
| Claude và các hãng còn lại | “Hãng này chưa có cách đọc mức đã dùng” |

Việc đọc không gọi model. Khóa của hãng nào chỉ gửi tới địa chỉ chính thức của hãng đó. Nếu hãng từ chối đăng nhập, trang nhắc kết nối lại. Số cũ hơn 30 phút không được hiện.

**Cập nhật quota.** Nút ở đầu danh sách hãng đọc lại ngay mức đã dùng của Codex và mọi hãng, không cần mật khẩu Admin. Trang tự thay số khi đọc xong và ghi giờ đọc gần nhất.

Owner chọn thủ công tài khoản cho kết nối tiếp theo, kể cả lần đầu. Hệ thống xác minh lại trước khi chuyển, giữ lựa chọn cũ nếu bot bận hoặc xác minh thất bại. Bot không cần khởi động lại. Chỉ gỡ được tài khoản đang nghỉ. Thao tác trên Admin cần phiên hợp lệ và xác nhận mật khẩu khi gửi yêu cầu. Nhật ký ghi người thao tác, nguồn và kết quả, không ghi email, mã thiết bị hay token. Nếu chưa xác định được kết quả ghi, khóa thao tác ghi tiếp để Owner đối soát.

Với App Server, Owner duyệt tối đa 8 model trong `code_repro.app_server.models`, gồm model mặc định ở `model`. Nếu chưa khai báo danh sách thì danh sách chọn sẵn chỉ có model mặc định. Owner có thể mở các mức `low`, `medium`, `high` trong `efforts`. “Mặc định” dùng giá trị `effort` trong cấu hình nếu có, hoặc để OpenAI dùng mức mặc định của model. Trong ô Model chính, Admin có thể chọn mục có sẵn hoặc nhập ID tùy chỉnh. Ô Model dự phòng cho phép chọn hoặc nhập một ID khác model chính, hoặc để trống. Cả hai ô nhận model của vendor đã kết nối. Mỗi model có mức suy luận riêng. Mặc định của model dự phòng Codex do App Server quyết định. Hai model Codex dùng cùng tài khoản. Model của vendor luôn có mức suy luận riêng và chạy bằng đăng nhập của vendor. Nút Chạy thử chỉ chạy các ca giả bằng phiên Admin đã đăng nhập và giữ nguyên cấu hình. App Server phải xác nhận đúng từng ID Codex đã chọn; model của vendor phải qua một lượt gọi công cụ thử. Chạy thử và lưu yêu cầu nhập lại mật khẩu và cả hai model phải qua kiểm tra trước khi ghi. Quay về yêu cầu nhập lại mật khẩu và khôi phục cả cấu hình trước theo một job, bỏ qua bước chạy thử. Phiên Admin đã mở trước khi có ô dự phòng phải tải lại trang nếu thao tác không chỉ rõ cách xử lý model dự phòng đang lưu.

Mỗi ca đọc cấu hình một lần và dùng model chính trước. Khi cả hai là Codex, model dự phòng chỉ nhận lượt gọi khi App Server trả mã có cấu trúc `modelNotFound` cho model chính. Khi một trong hai là vendor, model dự phòng còn nhận khi model chính hết hạn mức hoặc bị từ chối xác thực; với model chính của vendor, thêm trường hợp vendor không nhận model hay mức đã chọn. Hai model chia sẻ giới hạn thời gian, lượt gọi, ngữ cảnh và bằng chứng trong một ca. Lỗi kết nối, từ chối nội dung, sai hợp đồng và hủy ca không kích hoạt dự phòng. Với model Codex, dữ liệu ca đi qua Codex App Server. Với vendor, nội dung ca, ảnh và đoạn mã đã đọc được gửi tới vendor đó, tối đa 120 giây mỗi lượt và 300 giây mỗi ca. Trace và `model_usage` ghi ID thực sự được dùng trong từng lượt gọi.

Bot đọc lại `model`, `models`, `effort` và `efforts` từ cấu hình lúc bắt đầu ca. Nếu tải lỗi, bot dùng cấu hình lúc khởi động. Khi lựa chọn đã lưu không hợp lệ, bot dùng cả model và mức suy luận mặc định, không có model dự phòng. Cấu hình cũ chỉ có model chính vẫn được đọc và mặc định để trống model dự phòng. Model được chạy thử và lưu dưới dạng ID tùy chỉnh giữ hiệu lực khi không có trong danh sách chọn sẵn. Lưu thành công có hiệu lực từ ca Code Repro kế tiếp. Trước khi hạ wheel về bản chưa hỗ trợ dự phòng, lưu lại một model đang dùng được với ô dự phòng để trống, hoặc quay về một lựa chọn trước còn hợp lệ đã để trống dự phòng. Bản cũ đọc lựa chọn theo định dạng một model.

Dòng audit `codex-model` và thông báo vận hành đi kèm ghi ID model hợp lệ, mức suy luận đã chọn nếu có và kết quả xử lý. Lần kiểm khả dụng riêng trả kết quả trong Admin và không tạo sự kiện thay cấu hình. Với các key khác, audit và thông báo chỉ ghi metadata của thao tác.

Admin chỉ nhận thao tác cần chạy thử model khi truy vấn trạng thái xác nhận không có phiên App Server của Code Repro đang hoạt động. Khi có phiên hoạt động hoặc truy vấn lỗi, Admin từ chối trước khi nhận job. Lưu lại model mặc định cũng qua bước chạy thử. Quay về model trước bỏ qua bước này. Owner chấp nhận khả năng một ca mới bắt đầu sau lần kiểm tra, kể cả khi lần chạy thử đang chờ App Server kết thúc. Một bản sao `auth.json` vẫn dùng cùng refresh token, nên làm mới qua bản sao vẫn xoay token phía máy chủ.

Bot dùng mẫu ticket hiện hành theo loại. Evidence gửi GitHub gồm kết luận, độ tin cậy, nền tảng, phạm vi, nguồn Knowledge đã xác minh và marker đối soát. Đoạn mã, vị trí và diễn giải tự do từ model chỉ dùng trong phân tích. Bot giới hạn toàn bộ body ở 65.536 ký tự Unicode. Khối Evidence không vừa giới hạn UTF-8 trong cấu hình (tối đa 16 KiB) được bỏ qua để tạo ticket theo mẫu. Khi body đầy đủ theo O10 vượt giới hạn, bot giữ tin nguồn và xét điều kiện nhánh E bên dưới. Chỉ bản body đã giữ lượt ghi mới được POST. Bot lưu SHA của body và khối Evidence thực đã đăng. Refresh và reformat xác minh biên nhận, giữ nguyên từng byte của Evidence đúng định dạng tóm tắt và kiểm tra giới hạn trước PATCH. Khối Evidence chi tiết lịch sử chỉ dùng để đọc, xuất biên nhận và đối soát.

T4 chỉ chốt sau khi số và đích issue được chứng minh, notice nghiệp vụ đã gửi trong group ops và nguồn đã gắn đúng ticket. Khi không thể tạo, nhánh E chỉ được dùng nếu chưa giữ lượt REST POST issue, không có proof đã tạo issue và không có lượt upload chưa rõ kết quả. Bot gửi một thông báo ops: “Mình chưa thể tạo ticket cho nội dung này. Nhờ anh/chị phụ trách kiểm tra tin gốc và xử lý giúp mình.” Gặp thao tác ghi chưa rõ thì giữ biên nhận để đối soát theo TG-24/TG-27, không gửi lại. Tái hiện không phát tin Telegram riêng về Evidence.

Trong chế độ trợ lý quyết định, một intent đang chờ có thể hiện là ứng viên sắp tạo trong đúng chat/repo với nguồn đứng trước lô đang xét. Chỉ nhóm chọn bổ sung vào ứng viên đã được kiểm mới đợi T4; ứng viên không có số issue giả và không cấp quyền ghi trước T4. T4 giải phóng để kiểm lại đích rồi bổ sung theo TG-18. Issue mới vào cửa sổ 10 phút tính từ lúc chốt T4; ticket cũ giữ mốc thời gian theo TG-18. Nếu E kết thúc không có issue, tin trở lại intake để phân loại bình thường. Khi khởi động lại, chỉ xử lý tiếp từ biên nhận đã ghi.

Tái hiện lại chỉ được xếp sau APPEND có comment nghiệp vụ, mapping và notice đã chứng minh, trên issue đã có lượt tạo của Code Repro. Bot đăng comment Evidence khi kết luận hoặc độ tin cậy thay đổi, hoặc xác minh thêm vị trí so với lượt có biên nhận công bố. Comment mô tả thay đổi bằng câu cố định. Đổi SHA, số dòng hoặc thiếu vị trí cũ đơn thuần không tạo comment. Comment phải qua kiểm đích theo TG-31, giữ marker và SHA để đối soát, tối đa một POST cho mỗi lượt. Comment chưa rõ kết quả chặn riêng lượt sau của issue đó. Intake và các issue khác vẫn tiếp tục.

Projects là tác vụ phụ khi board được bật và issue đã chốt. Kết luận “Khớp code” hoặc “Đã định vị” với độ tin cậy trung bình trở lên dùng Todo; trường hợp còn lại dùng Define. Khi bổ sung, chỉ cân nhắc Define → Todo nếu có điểm mới và biên nhận còn khớp giá trị Define do bot đặt. Bot đọc lại Status ngay trước ghi và đọc lại sau ghi, giữ giá trị đã có của người xử lý và không thử lại mutation chưa rõ. Phạm vi canary là SotaThao #1 private và cần Owner duyệt riêng. P3/P4 chưa có GO cho Code Repro; cấu hình mặc định tắt. Dry-run Code Repro dùng dữ liệu riêng, không ghi GitHub, gửi notice hay đồng bộ Git. P3 đặt `source_reactions=false` để cả reaction bằng 0. Xem [QA P3](../03-qa/code-repro-noissue_qa_261205_v1.0.0.md).

### TG-35 — Phản hồi hoàn thành GĐ3 Microbig và Nexora

Owner AlexChu duyệt ngày 23/12/2026 lúc 18:11 (giờ Việt Nam) cùng khung câu. Cổng gửi mặc định tắt; chưa được bật trên máy thật.

1. Microbig chỉ trả lời nhóm nguồn Microbig-DEV cho phiếu kho 1498903305 nhận sau khi bật. Nexora chỉ trả lời nhóm nguồn đã xác nhận cho phiếu kho 1251871588 nhận sau khi bật cả báo cáo và giao hàng. Loại trừ nhóm vận hành và nhóm đã chuyển dự án. Ngoài hai trường hợp này, quy tắc nhóm nguồn chỉ nhận biểu cảm giữ nguyên.
2. Chỉ gửi khi mọi PR của ticket đã đủ bằng chứng triển khai, trang đang ở đúng bản cuối, tin gốc còn nguyên và đúng topic. Trang đã sang phiên bản khác thì giữ để đối soát, không gửi.
3. Mỗi ticket chỉ có tối đa một phản hồi hoàn thành, trả lời đúng tin gốc. Công tắc **Tự gửi phản hồi Telegram** của dự án quyết định việc tự gửi, dù Chủ hay Người duyệt phê duyệt. Khi bật, phản hồi đủ điều kiện ở điều 2 và có mô tả đúng hạn mới tự gửi. Với bản sửa của vòng Agent mới, Agent còn phải mở lại website thật và thấy lỗi đã hết. Thu hồi tài khoản hoặc quyền của người đã duyệt không đổi điều kiện gửi. Khi tắt, phản hồi chờ Chủ hoặc Người duyệt của dự án sửa và gửi.
4. Câu theo khung; phần mô tả do Agent soạn lúc sửa mã hoặc do Chủ hoặc Người duyệt viết. Người có quyền gửi xem và sửa được trước khi gửi. Mô tả của Agent sai quy tắc thì bỏ và chờ người có quyền gửi viết. Không nêu tên người, liên kết, mã, đường dẫn. Bot xưng "Em", gọi "Anh/Chị" cho mọi người nhận. Đây là ngoại lệ so với TG-28: không tra bio và không cá nhân hóa lúc gửi, để gửi đúng nội dung đã duyệt.
5. Không chắc thì giữ, không gửi. Gửi chưa rõ kết quả thì không gửi lại. Lỗi nội bộ không vào nhóm nguồn; cảnh báo, nếu Owner bật, chỉ tới nhóm Ops của dự án.

**Riêng Nexora**, cần duyệt từng PR, kiểm bản thử rồi kiểm bản thật. Nếu sửa cả hai kho, máy chủ phải chạy đúng bản trước khi gộp giao diện ở từng môi trường. Chỉ gửi khi mọi kho đã sửa đang chạy đúng bản thật và Agent hoặc Owner đã xác nhận hết lỗi trên bản đó. Thiếu lần dựng, bản chạy thay đổi hoặc còn tin bổ sung chưa xử lý thì giữ lại. Nếu cổng gửi đã đóng, khi mở lại cần duyệt tin mới. Tắt cảnh báo nhóm vận hành. Tắt rồi bật lại vẫn chỉ trả lời một lần cho cùng phiếu.

```mermaid
flowchart TD
    A([Đã kiểm bản thử]) --> B{Đủ bản thật?}
    B -- Chưa --> C[Giữ để kiểm tra]
    B -- Đủ --> D{Đã xác nhận hết lỗi?}
    D -- Chưa --> C
    D -- Rồi --> E{Đúng nguồn và còn quyền?}
    E -- Không --> C
    E -- Có --> F([Trả lời một lần])
```

Khung: `Em đã cập nhật {mô tả} và kiểm tra trên website. Anh/Chị xem lại giúp Em nhé.`

Ví dụ đầy đủ: `Em đã cập nhật phần hiển thị ảnh sản phẩm trên điện thoại và kiểm tra trên website. Anh/Chị xem lại giúp Em nhé.`

Điều 3 và 4 đổi theo các luồng Owner duyệt ngày 24/12/2026. Kiểm tự động không nhận ra được tên riêng trong phần mô tả; Owner nên xem câu trước khi merge. Phiên bản trang được đọc ngay trước khi giữ quyền gửi; hệ thống không khóa được website, nên thay đổi giữa lần đọc cuối và lúc Telegram nhận tin chỉ được phát hiện và cảnh báo sau.

## Ví dụ đa lượt và giới hạn

Ví dụ tổng hợp, ID dưới đây là giả lập:

1. Tin 101/102/103 cùng yêu cầu → issue A, bot reply 101 với link A. Ba yêu cầu độc lập → A/B/C và reply từng source đầu tương ứng, không gắn cả ba link cho sai source.
2. User reply notice: “cần lên 2 ticket riêng”; bot giữ desired_count=2. User reply source 101: “đây là ticket 1”; bot lưu anchor 101, acknowledge và chỉ hỏi anchor còn lại. User reply source 103: “đây là ticket 2”; giữ issue A cho yêu cầu đầu, tạo B khi accounting hợp lệ. Tin 102 chưa gán phải hiển thị; nếu là text công việc khác thì hỏi, không âm thầm bỏ.
3. User reply trực tiếp ảnh nguồn đã lưu: “đây là ticket 2” với source evidence hợp lệ → comment B, không tạo C. Câu tách lại sau khi đã tách không tạo batch trùng.
4. Bio ghi he/him → Anh; she/her → Chị; không có/không rõ → Anh/Chị. Assistant luôn Em, quote “em” trong tin gốc vẫn giữ nguyên.

Known limits: parser xác nhận ordinal chỉ hỗ trợ một số câu rõ như “đây là ticket 1”, không phải hiểu mọi biến thể tiếng Việt. Binding deterministic yêu cầu cùng source author; nguồn đa tác giả có thể cần semantic partition/clarification. Trong legacy, late reply không có proven notice route có thể chỉ được lưu; autonomous dùng durable candidate/provenance và hỏi khi chưa đủ target. Followup không đọc lại pixel cũ; pixel mới trong cùng batch được phân tích chung với caption và context. At-most-once tránh lặp nhưng có thể mất notice sau crash, không hứa exactly-once. 727 kiểm thử regression trước đợt tài liệu không đo accuracy model; một lượt source-role 1.961 giây/177 output tokens là n=1, không phải p95/SLA.

## Nâng cấp Harness: phạm vi foundation và quy tắc đích

User yêu cầu bắt đầu nâng cấp ngày 2026-10-16. Lịch sử foundation bổ sung bộ nhớ topic và truy vết trên SQLite hiện có; không import CLI Harness developer, không đổi owner/state lineage AlexChu. Topic foundation là projection `original_intake` có provenance của case/group/root đã lưu, không tự cấp quyền cập nhật ticket. Bản nâng cấp v1.5.0 bổ sung autonomous routing và lifecycle opt-in. `triage_current_topics` và events phản ánh partition/siblings/bindings đã được host xác minh; sibling chưa tạo vẫn có issue null và unresolved IDs hiện rõ. Original intake luôn giữ nguyên để đối soát, không bị ghi đè thành trạng thái hiện tại.

### Autonomous: quyết định và phục hồi

Một USER packet chứa đồng thời caption, pixel, sources, reply edges và candidate context. Các tin mới cùng thuộc một ticket được đưa vào một followup job nguyên tử qua `followup_job_sources`, phân tích chung một lần; reply tin đầu batch. NEW dùng luôn draft ingress đã kiểm, không gọi phân loại lần nữa. CLARIFY có candidate giữ đúng root và câu hỏi; câu trả lời ngắn phải đọc lại câu hỏi đang chờ. CLARIFY chưa có target giữ pending context và hỏi trong group, không tạo ticket đoán phạm vi.

`autonomous_routes` là lịch sử quyết định bất biến; `autonomous_plans` cache plan và host repository trước side effect. Replay kiểm lại repository và đầy đủ source, không gọi model mới hay tự POST lại outcome không rõ. `autonomous_confirmations` lưu xác nhận thành công sau câu hỏi trước đó, reply đúng nguồn và ánh xạ bot notice về source. Một lượt thường dùng chung tối đa hai model attempts/40 giây và sáu bounded reads (legacy ba); tiền xử lý tài liệu dài theo ngân sách chung hữu hạn TG-14; hết ngân sách hoặc packet không vừa phải giữ pending và báo lý do kỹ thuật có lưu vết. Candidate search có giới hạn, không phải semantic search toàn bộ hội thoại; exact reply tra durable provenance không phụ thuộc tuổi tin.

### Topic memory và trace foundation

Registry dùng các bảng additive `triage_topics`, `triage_topic_messages`, `triage_topic_events`, `triage_topic_hydration`. Khóa topic ổn định theo chat và nguồn case/group, tách khỏi đối soát originals. Trạng thái xử lý case/topic không phải trạng thái open/closed của GitHub. Membership được ghi từ quan hệ đã lưu; generic late followup chỉ dựa cửa sổ thời gian không được biến thành binding xác nhận. History corrections append revision/event, không xóa lịch sử cũ; hydration có cursor/batch và chạy idempotent, không reclassify hoặc replay GitHub/Telegram. Projection giới hạn originals 1000, root 20 và followup members 1000 mỗi root; `membership_truncated` phải được tôn trọng, không coi projection bị cắt là toàn bộ lịch sử hoặc dùng nó cấp quyền ghi.

Trace chỉ đọc là công cụ operator: tra theo repository+issue hoặc đúng `(chat_id,message_id)`, xuất nguồn/liên kết/quyết định/operation/notice và các phần thiếu. Default chỉ whitelist metadata, không dump nguyên `record`, `context_state`, plan/result/payload có thể chứa prose. Muốn đọc text phải opt-in và bảo vệ output như dữ liệu hội thoại riêng tư. Giới hạn truy vấn/output phải hiện rõ truncation; database cũ thiếu bảng mới được báo capability/gap thay vì migrate. Không khởi tạo provider, session, recovery hoặc network khi trace. `mode=ro` chặn logical writes nhưng SQLite WAL có thể dùng/thay đổi auxiliary shared-memory files tùy trạng thái; không hứa byte-immutability cho live WAL hoặc khi có writer đồng thời. Điều tra cần snapshot bất biến phải dùng backup SQLite nhất quán, không dùng `immutable=1` tùy tiện trên live WAL. Registry opt-in qua `[thinking] topic_memory_enabled`, mặc định false; khi tắt giữ dữ liệu đã có và không tiếp tục projection. Lệnh/cách bật ở README; production enablement cần bằng chứng riêng.

Registry không thay thế `followup_roots` hoặc operation ledger. Candidate/topic giống nhau về ngữ nghĩa chỉ là giả thuyết cho bước routing sau; không dùng thời gian, cùng người gửi, keyword hoặc URL user đưa làm bằng chứng đủ để sửa ticket. Rollback code giữ các bảng additive và reservation; không restore database cũ đè lên lịch sử side effect mới.

### Ticket đã đóng: quy tắc được user chốt

Ngày 2026-10-16 user chọn quy tắc dưới đây; autonomous followup thực thi bằng trusted GET lifecycle snapshot trước quyết định và trước delayed/resumed related create. Không có API auto reopen.

| Ngữ cảnh đã chứng minh | Hành vi đích |
|---|---|
| Bổ sung bằng chứng/chi tiết cho sự cố cũ, kể cả reply tin rất cũ | Bổ sung vào đúng ticket cũ, giữ lịch sử; không tự tạo ticket mới hoặc mở lại |
| Lỗi tái diễn sau một giai đoạn được xác nhận đã chạy tốt | Tạo ticket mới cho lần tái diễn và gắn liên quan ticket cũ; giữ provenance xác nhận giai đoạn đã chạy tốt |
| Chưa rõ lỗi chưa từng hết hay đã hết rồi tái diễn; chưa rõ target | Reply hỏi đúng điểm thiếu, không tự reopen/tạo ticket thay thế |

Nếu parent đã có episode tái diễn được verified, lần tạo episode tiếp theo phải có xác nhận chạy tốt mới sau thời điểm bắt đầu episode gần nhất; không dùng lại success evidence cũ để tạo ticket trùng cho cùng sự cố. Plan resume kiểm lại ranh giới này trước POST.

Trạng thái closed hoặc một câu "đã xử lý" không tự chứng minh đã hoạt động tốt. Lifecycle phải GET trạng thái hiện tại từ trusted repository/issue, lưu thời điểm quan sát và evidence cho nhận định recurrence. Reply tin cũ vẫn bắt đầu từ provenance nguồn; tuổi tin không đủ để tạo ticket mới. Chưa cấp quyền tự mở lại ticket. Quan hệ related và create phải đi qua ledger/reservation, canonical template, verified readback và reply đúng source; unknown outcome không tự retry.

## Quyết định theo markdown: opt-in đã triển khai, source ACTIVE, live GO 2026-11-04

Owner chốt: mọi quyết định của bot dựa trên file markdown trong [`listener/rules/`](../../listener/rules/README.md) với trạng thái liệt kê cụ thể; model chỉ trích dữ kiện, code áp quy tắc. Sáu file quyết định đã `ACTIVE` theo Owner ngày 2026-10-30; `lifecycle.md` và `analysis-status.md` ACTIVE v2 theo duyệt ngày 2026-11-03; `roles.md` và `preflight.md` vẫn `DRAFT`. Các rule TG mô tả hành vi mặc định và ghi rõ những đường cần bật riêng, gồm TG-34. Đặc tả: [rules-spec](../04-tasks/telegram-triage-noissue_rules-spec_261029_v1.0.0.md).

Từ v1.16.47, chế độ mặc định `authority = "propose"` giữ cách trích dữ kiện và áp quy tắc trên. Khi bật `authority = "decide"` trong chế độ live, code vẫn áp bộ lọc đầu vào và ghi lý do. Trợ lý quyết định phần còn lại. Code kiểm bằng chứng, dữ kiện bắt buộc, đích ghi và mẫu phản hồi trước khi thực thi. Câu trả lời cho tin hỏi của bot tiếp tục theo luồng hiện hành.

Worktree bổ sung đường opt-in `thinking.decision_rules_enabled`: mặc định tắt nên hành vi đang chạy và các đường ANALYZE/STATUS cũ không đổi. Đường mới giữ intake theo sáu trạng thái, câu hỏi thông tin/chat là `CHAT`, cùng extension lifecycle và ANALYZE/STATUS đã duyệt; cần bộ rules ACTIVE và group ops riêng. Reply ticket đã đóng theo bảng vòng đời, chứng cứ host và reservation; không tự reopen. PDF/Office chưa đọc vẫn có thể đính kèm nếu caption tự đủ dữ kiện; yêu cầu phụ thuộc nội dung chưa đọc hoặc trích text lỗi/vượt budget được giữ lại. Tin mới ngoài batch chỉ nối pending cũ khi có Reply thật, không dựa similarity/thời gian. Owner đã duyệt tám câu chữ ops và chuyển sáu rules sang ACTIVE; bot vẫn tắt và chưa có GO. Tiến độ test giả lập và review được báo riêng, không suy từ fingerprint.

Owner 2026-11-04 duyệt mọi tin chữ của rules mode vào ops, group nguồn chỉ nhận reaction; ANALYZE và STATUS nhận ❤️. Câu hỏi lifecycle và STATUS thiếu target được trả lời bằng Reply vào tin hỏi trong ops; L1 chạy lại readiness chỉ cho NEED_INFO. Nếu tin nguồn không có link, header ghi `Tin gốc: (group thường, không có link) · mã tin <message_id>`. Code ở rules mode chặn mọi tin chữ tới chat khác ops (guard `Pipeline.notice_sender`). Bản phát hành `7ba210b`: 1670 test OK (skipped=2), review độc lập read-only APPROVED vòng 2.

Owner GO 2026-11-04 (preflight P13, nguyên văn “Owner: GO · 2026-11-04”): bot chạy rules mode trên gw-01 với release `7ba210b`, fingerprint rules `80422e2871b95601fad9c1652e37556322c6d9c6d3f149be53b85fa434bc66b9`, template `8bc960370883bc8855a0e3e204f22656f957e5f0ae1998cbd8343ef184d9ef2f`. Group nguồn và group ops đều là supergroup (ops `-1003582326670`); ledger rules mới, ledger cũ giữ nguyên không reset theo quyết định Owner coi dữ liệu trước đó là test. P12 thực tế: READY, NEED_INFO, ANALYZE và STATUS chỉ gửi chữ vào ops, group nguồn chỉ có reaction, không ticket trùng. Các đoạn “chưa có GO” bên dưới là lịch sử trước mốc này. Điều kiện dừng H1–H7 vẫn áp dụng.

Checkpoint PM01 + PM02 (#2178, 2026-11-03): source vòng đời ticket được High R5 duyệt; source ANALYZE/STATUS được High R2 duyệt trong phạm vi tested-source. ANALYZE giữ giới hạn task, một critic cho toàn partition, exact provider view/pixel/document proof, Turn budget và receipt host độc lập; grouped sources giữ reservation trước gửi và chỉ hoàn tất cùng receipt đã xác nhận. STATUS chỉ đọc ledger. Hai rules mở rộng ACTIVE v2 theo duyệt Owner ngày 2026-11-03; PM03 High R3 đã duyệt tested-source và full source đã chạy1650 tests (1648pass/2skip), không xác nhận chất lượng model thật, hoàn tất migration, installed/release hay live GO. Quy tắc nghiệp vụ không đổi.

PM03 (#2178) đã được High R3 duyệt tested-source: inventory offline phân biệt inspection, recovery và điều kiện stage/release; lịch sử terminal/unknown và các binding/receipt phải hiện rõ, không suy ra GO từ CLEAR. Chuyển tiếp vẫn chỉ giữ phạm vi pristine đã có; source decision/reason gốc được archive trong transaction và buộc vào stage receipt, stage cũ thiếu archive giữ manual HOLD. Release chỉ arm HOLD, cần kiểm chức năng riêng. Hướng dẫn operator và các disposition ở listener/README.md; không mở rộng quyền ghi hoặc bỏ legacy khi chưa chứng minh parity.

Owner AlexChu (2026-11-03): “Duyệt lifecycle.md và analysis-status.md sang ACTIVE, tiếp tục chuẩn bị môi trường và kiểm tra preflight để test thực tế trên Telegram cho tôi.” Phạm vi duyệt là hai file nguồn; không thay P1–P13, kiểm model cấu hình, bản cài, group ops hoặc Owner GO. Chưa có Telegram test thực tế trong bằng chứng activation offline này.

Theo H4 của `preflight.md`, thao tác reserved/ambiguous chưa được Owner kiểm làm worker dừng và ngăn khởi động lại; các group `PLANNED` còn nguyên để kiểm tra, không tự tiếp tục hoặc reset. Nếu process chết trước khi cảnh báo được gửi thì startup chỉ có chẩn đoán dừng cho operator; không coi đó là thông báo ops đã gửi. Với rules mode, upload hoặc tạo release có outcome không rõ phải dừng ngay và giữ trạng thái ambiguous để Owner kiểm; kiểm tra checkpoint nội bộ tách biệt với reservation ghi thực tế. Chỉ khôi phục nhóm đọc hoặc xác nhận hoàn tất khi ledger chứng minh; Owner đã duyệt nội dung cảnh báo tệp ngày 2026-10-30; chưa có GO vận hành.

| Mã | Quyết định đích | Rule hiện hành sẽ đổi |
|---|---|---|
| Q1 | Ảnh đơn lẻ không chữ: im lặng, giữ pending (`MEDIA_ONLY`) | Khớp TG-15 |
| Q2 | Command quyết `intent` trước model; không có command thì model chọn trong danh sách đóng + `unknown` | TG-04, TG-07, TG-10 |
| Q3 | D7 được triển khai với sáu điều kiện tại TG-15, gồm kiểm metadata trước khi tải và chữ hoặc reply cho từng ảnh chưa xem; ticket ghi số ảnh chưa xem được nhận để đính kèm, giới hạn upload theo từng ticket. Ảnh tải lỗi sau quyết định được báo lỗi và ticket vẫn tạo. | TG-14, TG-15 |
| Q4 | Bỏ ngưỡng `confidence` khỏi quyết định, chỉ ghi log | TG-08 |
| Q5 | Model lỗi/sai schema/hết quota ⇒ `HOLD`: không ticket, không hỏi, thử lại tối đa 3 lần rồi báo Owner. Chủ đề đã `ESCALATED` và đã gửi được thông báo escalation cho Owner là trạng thái cuối: tin của nó (không ticket, chưa gọi GitHub) không chặn bot khởi động lại; escalation chưa có thông báo đã gửi vẫn dừng bot. Chủ đề `EXPIRED` cũng là trạng thái cuối, bot không nhắn thêm: nguồn `pending_review` của nó được coi là đã xong khi khởi động nếu cả `github_called_at`, `issue_number`, `issue_url` đều NULL; không cần thông báo hết hạn. Nguồn có thêm binding vào lô `batch:` đã `CLOSED`/`WAITING` vẫn được nhận. Nếu nguồn còn thuộc chủ đề `ESCALATED`, ngoại lệ EXPIRED chỉ áp dụng khi từng binding ESCALATED có thông báo escalation đã gửi với mã tin dương. Các kiểm tra binding lỗi và side effect chưa rõ vẫn áp dụng. Nguồn chỉ thuộc chủ đề `CLOSED` không được miễn theo điều kiện này (giữ nguyên ngoại lệ CHAT đã chứng minh); trạng thái tin khác vẫn dừng. Tin mới cùng người gửi sau hết hạn được xử lý thành chủ đề mới. Riêng tin mới đang nằm trong cửa sổ gom paced (`collection_batches` ở trạng thái `collecting`/`queued`/`processing`/`interrupted`, không có bản `finished`) khi bot dừng đột ngột hoặc deploy trong CSDL rules-mode đã có `rules_topics`, nếu vẫn nguyên vẹn ở trạng thái `queued` (`attempts=0`, chưa gắn topic/case/group/GitHub/phân loại/tệp đính kèm/phản hồi ops/followup) thì không chặn khởi động lại và được xếp lại vào hàng đợi khi bot chạy lên; CSDL legacy chưa có `rules_topics` hoặc tin đã có dấu hiệu xử lý vẫn dừng | TG-08, TG-12 |
| Q6 | Giá trị chung chung so **nguyên cụm** sau chuẩn hóa | TG-08 |
| Q7 | Reply thật vào ticket open luôn bổ sung (`APPEND`), trừ chat | TG-18 |
| Q8 | Group gốc chỉ có reaction; mọi tin chữ của bot ở **một group xử lý chung** | TG-11, TG-12, TG-13 |
| Q9 | Chỉ Reply thật vào tin hỏi của bot ở group xử lý mới nối về chủ đề | TG-16 (hiện: cross-chat không cấp quyền) |
| Q10 | Mỗi trường chỉ hỏi một lần; pending hết hạn sau 7 ngày, im lặng | TG-12 |

## Bộ nhớ, truy vấn và debug vận hành

Mục này cụ thể hóa TG-19/TG-24/TG-27/TG-32 cho operator và agent tiếp nhận. Đây là hướng dẫn điều tra trên schema hiện có; không cấp quyền replay hoặc sửa dữ liệu. Runtime không load tài liệu này. Mọi báo cáo phải phân biệt dữ liệu live, snapshot có thời điểm và thiết kế chưa triển khai.

### Nguồn dữ liệu và vị trí

Các đường dẫn sau là cấu hình triển khai THINKPAD đã đối chiếu trong đợt sửa #47 ngày 2026-10-16; không hardcode thành mặc định cho mọi máy. Trước mỗi lần điều tra, xác nhận host, service, config đang dùng, `db_path`, runtime commit/fingerprint và thời điểm lấy bằng chứng. Không in toàn bộ config vì có thể chứa thông tin xác thực.

| Thành phần | Vị trí triển khai THINKPAD | Vai trò |
|---|---|---|
| Database chính | `/var/lib/agentfleet/tg/triage.sqlite3` | Tin gốc, context, liên kết ticket, quyết định và operation ledger |
| Config | `/etc/tg-triage/listener.toml` | Xác định database, session, phạm vi group và provider đang dùng |
| Log dịch vụ | `journalctl -u tg-triage` | Lỗi vận hành, startup, thời gian và trạng thái service |
| Backup | `/var/backups/agentfleet/` | Bản phục hồi; kiểm nội dung/thời điểm trước khi sử dụng |
| Audit sửa #47 | `/var/lib/agentfleet/tg/maintenance-issue47-context-20261016.json` | Lịch sử sửa thủ công đã đối chiếu; không thay journal gốc |
| Telegram session | `/var/lib/agentfleet/tg/gateway.session` | Thông tin đăng nhập nhạy cảm; không phải bộ nhớ nghiệp vụ, không xuất/chia sẻ để debug |

SQLite chính chứa text/context hội thoại, không được coi là content-free chỉ vì `model_usage` và log không lưu content. Ảnh được tải tạm rồi dọn; ảnh đã upload dùng GitHub asset refs và metadata/provenance trong state, không giả định có BLOB ảnh gốc trong database. `.context/` tại worktree chứa snapshot/evidence cục bộ, không phải database live và không tự là nguồn nghiệp vụ. Journal không lưu private reasoning; lý do nghiệp vụ ngắn không phải chain-of-thought.

### Bản đồ bảng và khóa truy vết

| Bảng | Dữ liệu cần kiểm tra |
|---|---|
| `messages` | Khóa `(chat_id, message_id)`, text, sender, `reply_to_id`, media metadata, `case_key`, `group_key`, decision/reason/error, issue number/URL |
| `cases`, `groups`, `reconciliation` | Gom nguồn, chia yêu cầu và đối soát đầu vào; phân biệt originals với followup khi đếm |
| `followup_roots` | Root tin cậy, ticket/siblings, `context_state`: human bindings, managed snapshot và media evidence |
| `followup_jobs` | Tin bổ sung, root, plan/result và trạng thái job |
| `followup_operations` | Từng thao tác theo `(job_id, ordinal)`, kind/payload, trạng thái, reservation và result |
| `followup_analysis_retries` | Audit retry analysis và trạng thái sửa notice được cho phép |
| `thinking_decisions` | Revision mới nhất theo `turn_key`, `root_key`, record quyết định/budget/provenance |
| `thinking_decision_events` | Lịch sử revision quyết định; giữ nguyên khi sửa ticket |
| `group_notices` | Source message, kind/status và `notice_message_id` thực tế |
| `attachments` | Reservation, filename và trạng thái upload; đối chiếu thêm asset refs trong context |
| `model_usage` | Provider/model, outcome, token, latency và cost; telemetry, không thay bằng chứng phân loại |
| `classification_runs` | Một lượt đánh giá rules: turn/topic, IDs, fingerprint, proposal cấu trúc, trạng thái/luật lúc đánh giá, tổng calls/token/cost; không content, không chứng minh execution outcome |
| `classification_tool_calls` | Metadata tool theo `(run_id, seq)`; API dành cho lượt sau, hiện chưa tự ghi; retention xóa trước run |

Chuỗi truy vết: `(chat_id, message_id)` → `case_key/group_key` → `followup_roots.root_key` → `followup_jobs.id` → `(job_id, ordinal)` → `(repository, issue_number)` và notice Telegram. Lấy root từ liên kết đã lưu, không tự nối chuỗi rồi đoán: case/root có thể khác định dạng. Issue number đơn lẻ không duy nhất giữa các repository; mọi truy vấn issue phải có chat/repository đã đối chiếu. Chỉ có URL được user/model đưa ra không chứng minh liên kết nguồn.

### Quy trình điều tra bắt buộc

1. Ghi nhận hiện tượng, kết quả mong muốn, host/runtime, thời gian kèm timezone, repository/issue và chat/message IDs. Giữ ảnh + caption + reply edges thành một gói evidence; không chỉ đọc tiêu đề ticket hoặc câu cuối.
2. Mở database bằng kết nối SQLite `mode=ro`, kiểm schema thực tế trước truy vấn. Không khởi tạo `Store` để debug live: constructor có thể migration/recovery và làm đổi trạng thái. Nếu cần snapshot nhất quán, dùng SQLite backup API hoặc quy trình backup đã kiểm chứng; không copy riêng file `.sqlite3` đang ghi rồi coi đó là snapshot đầy đủ.
3. Đọc nguồn và case/group để kiểm tra gộp nhầm, thiếu nguồn, role và ảnh. Kiểm human bindings riêng khỏi giả thuyết model trong managed snapshot. Followup mới không làm thay đổi nghĩa vụ đối soát originals.
4. Đọc decision journal và events: reason code, version, evidence IDs, budget, operation refs. Phân biệt context bị chặn trước model, provider/parse lỗi và uncertainty ngữ nghĩa. `model_calls_used=0` không chứng minh model đã phân tích sai; cần xác định bước chặn.
5. Đọc job/operation/notice ledger, sau đó GET issue/comment/asset và đọc đúng tin Telegram để xác minh kết quả thực tế. `planned`, `reserved`, `ambiguous` không phải bằng chứng side effect thành công; thiếu notice không chứng minh chưa tạo issue. Không reset reservation hay tự retry POST chưa rõ kết quả.
6. Báo cáo nguyên nhân có evidence, mức chắc chắn, các khóa liên quan, bước sửa dự kiến và giới hạn kiểm tra. Nếu sửa theo TG-27: backup, preview, kiểm source marker/body SHA, dùng renderer chuẩn, đọc lại kết quả; ghi audit mới và giữ lịch sử cũ. Không tạo ticket mới để chữa lỗi ghi nhận ticket hiện có.

### Truy vấn mẫu chỉ đọc

Ví dụ #47 đã xử lý: chat `-5264814171`, source `448`, hội thoại `449–452`, ảnh bổ sung `454`, notice `453` reply source `448`. Case `-5264814171:448`; followup root đã lưu `-5264814171:-5264814171:448`. Các ID này là ví dụ lịch sử, không phải giá trị mặc định.

Chạy trên THINKPAD bằng Python đã cài; truy vấn `schema` trước, rồi chọn từng mục để giới hạn dữ liệu xuất. Kết quả nhiều câu SELECT riêng không được coi là cùng một snapshot nếu service đang ghi.

```bash
sudo -u tglistener /opt/agentfleet/listener/.venv/bin/python - <<'PY'
import sqlite3

queries = {
    "schema": ("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name", ()),
    "messages": ("""SELECT message_id, reply_to_id, case_key, group_key,
        decision, reason, issue_number, error FROM messages
        WHERE chat_id=? AND issue_number=? ORDER BY message_id""", (-5264814171, 47)),
    "roots": ("""SELECT root_key, source_message_id, case_key, group_key,
        issue_number, context_state FROM followup_roots
        WHERE chat_id=? AND issue_number=?""", (-5264814171, 47)),
    "decisions": ("""SELECT turn_key, root_key, version, record
        FROM thinking_decisions WHERE root_key IN (?,?) ORDER BY turn_key""",
        ("-5264814171:448", "-5264814171:-5264814171:448")),
    "events": ("""SELECT e.turn_key,e.version,e.record
        FROM thinking_decision_events e JOIN thinking_decisions d USING(turn_key)
        WHERE d.root_key IN (?,?) ORDER BY e.turn_key,e.version""",
        ("-5264814171:448", "-5264814171:-5264814171:448")),
    "operations": ("""SELECT j.id AS job_id,j.message_id,j.status AS job_status,
        j.plan,j.result AS job_result,o.ordinal,o.kind,o.status AS operation_status,
        o.payload,o.result AS operation_result FROM followup_jobs j
        LEFT JOIN followup_operations o ON o.job_id=j.id
        WHERE j.root_key=? ORDER BY j.id,o.ordinal""",
        ("-5264814171:-5264814171:448",)),
    "notices": ("""SELECT message_id,kind,status,notice_message_id FROM group_notices
        WHERE chat_id=? AND message_id IN (?,?) ORDER BY message_id""",
        (-5264814171, 448, 454)),
}
selection = "schema"  # Sau khi đối chiếu schema, chọn messages/roots/decisions/events/operations/notices.
with sqlite3.connect("file:/var/lib/agentfleet/tg/triage.sqlite3?mode=ro", uri=True) as db:
    db.row_factory = sqlite3.Row
    sql, params = queries[selection]
    for row in db.execute(sql, params):
        print(dict(row))
PY
```

Lọc log theo thời điểm có timezone rõ; khoảng dưới dùng UTC tương ứng 08:20–08:45 Asia/Saigon:

```bash
sudo journalctl -u tg-triage \
  --since "2026-10-16 01:20:00 UTC" \
  --until "2026-10-16 01:45:00 UTC" --no-pager
```

Output roots/job payload có thể chứa nội dung riêng tư: chỉ lưu evidence trong nơi được kiểm soát, che nội dung nhạy cảm trước khi chia sẻ; không commit database/session/config bí mật. Không ghi thêm raw prompt, ảnh hoặc private reasoning vào log chỉ để debug. Bản sửa #47 là ví dụ phân biệt `context_budget_exhausted` trước model với lỗi hiểu yêu cầu; giữ journal lỗi cũ và audit sửa mới để kiểm chứng được cả hai.

### Tiêu chí bàn giao và phạm vi hiện có

Báo cáo debug phải có: thời điểm/timezone; host/runtime; repository/issue; chat/source/reply IDs; case/group/root/turn/job/operation keys tìm được hoặc ghi rõ chưa tìm thấy; nguồn ảnh/caption đã kiểm; reason/budget; trạng thái ledger và readback bên ngoài; backup/audit nếu đã sửa; kết quả còn chưa xác minh. Không báo PASS chỉ từ hash hoặc đọc code.

Baseline v1.3.1 có SQLite, journal và các ledger nêu trên. Đợt foundation v1.4.0 triển khai topic registry/trace trong worktree; tình trạng test/review/enablement phải đọc evidence của đợt đó, không suy rằng đã deploy. Autonomous routing/lifecycle có trong v1.5.0 opt-in; dashboard debug và facts/semantic search toàn bộ lịch sử chưa triển khai. Automatic retention theo TG-32 chỉ áp usage (90 ngày riêng) và hai bảng classification (cấu hình retention_days); không áp cho toàn bộ hội thoại/journal hay tự xóa mapping cần cho reply tin cũ.

## Giá model và gói tháng trên Admin

Chủ quản lý giá chung cho các dự án trong **AI & Provider**. Các lượt đã chạy và model đã chọn mà thiếu giá xuất hiện ở đây và trên **Chi phí**. Khi đã tra được giá công khai, model chỉ hiện ở mục chờ duyệt, kèm số lượt chưa tính. Chủ duyệt, sửa hoặc bỏ qua giá ngay trên **Chi phí** hoặc trong **AI & Provider**. Tổng tạm tính ghi rõ số lượt chưa cộng. Khi mọi lượt có token đều thiếu giá, trang ghi **Chưa có giá**. Bộ đếm `model_usage` phục vụ vận hành vẫn dùng cấu hình riêng.

- Mỗi mức giá gồm đầu vào, đọc đệm và đầu ra, tính bằng USD cho một triệu token. Mỗi lượt dùng mức mới nhất đã có hiệu lực tại thời điểm chạy, theo giờ Việt Nam. Giá có sẵn áp dụng từ đầu. Gemini cộng token suy luận vào đầu ra. DeepSeek Flash và V4 Pro giảm 50% ngoài giờ cao điểm, từ thứ Hai đến thứ Sáu vào 8–11 giờ và 13–17 giờ.
- **Giá mới** mặc định bắt đầu khi lưu. Chọn mốc cũ để xem trước số lượt và tổng tiền thay đổi. Giá đầu tiên mặc định tính bù cho lượt cũ chưa có giá. Chủ có thể bỏ chọn. Sửa sai bằng cách thêm mức khác hoặc **Thu hồi**. Lịch sử giữ cả mức đã thu hồi, thời điểm, người thao tác và nguồn. Đọc đệm đắt hơn đầu vào hoặc một mức tăng, giảm hơn 5 lần cần xác nhận thêm.
- Dịch vụ riêng đọc hai danh mục công khai mỗi ngày hoặc khi Chủ bấm **Kiểm tra giá ngay**. Chỉ model đã chạy hay đã chọn mới có đề xuất. Chủ xem nguồn, chọn khi hai nơi báo khác nhau, sửa trước khi duyệt hoặc bỏ qua đến khi giá nguồn thay đổi. Chỉ thao tác lưu của Chủ mới đổi giá. Nguồn mất model hoặc ngừng trả lời không làm mất giá. Có thể tìm model khác và nhập tay kể cả khi dịch vụ đọc giá chưa cài.
- **Gói tháng** bằng giá mỗi tài khoản nhân số tài khoản. Kỳ tính gồm cả tháng đầu và tháng cuối, có thể để trống tháng cuối. Trang so sánh với tiền API tương đương của các lượt qua kết nối đăng nhập đó. Lượt dùng key tính trực tiếp. Lượt cũ chưa rõ cách thanh toán được báo riêng. Chỉ tính nhật ký của Listener này. Không biết mức dùng ở nơi khác, không ngoại suy tháng đang chạy và không chia giá gói cho ticket.

## Truy vết và kiểm tra drift

Một block JSON duy nhất bên dưới là chỉ mục truy vết của chính tài liệu này, không có policy JSON thứ hai. `python scripts/check-telegram-triage-policy.py` kiểm ID/path/AST symbols/link/hashes; `python scripts/test_telegram_triage_policy.py` kiểm các trường hợp drift sai. SHA256 chuẩn hóa CRLF→LF theo Git. `REVIEW_REQUIRED` nghĩa cần review lại quan hệ policy/implementation, không tự kết luận code vi phạm rule. Không sửa runtime để làm checker xanh, không tự cập nhật hash khi chưa review. Human semantic review và test nghiệp vụ vẫn bắt buộc.

`baseline_commit` ghi mốc đối chiếu lịch sử. `source_kind` và `runtime_fingerprint` ghi bộ tệp nguồn của worktree đưa vào review, gồm catalog đóng gói. Digest catalog override và Knowledge pack là bằng chứng cấu hình riêng. Commit rollout và byte bản cài được ghi trong release evidence. Trace khớp không xác nhận semantics hoặc cấp GO.

```json telegram-triage-trace
{
  "schema": "telegram-triage-policy/v1",
  "owner": "AlexChu",
  "baseline_commit": "aa90ce4",
  "rules": [
    {
      "id": "TG-01",
      "code": [
        {
          "path": "listener/src/tg_triage/telegram_io.py",
          "symbol": "enqueue_event"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_telegram_io.py",
          "symbol": "TransportTests.test_own_private_and_unconfigured_messages_are_ignored"
        }
      ]
    },
    {
      "id": "TG-02",
      "code": [
        {
          "path": "listener/src/tg_triage/store.py",
          "symbol": "Store.enqueue"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "OneIssueTests.test_only_one_caller_wins_a_case"
        },
        {
          "path": "listener/tests/test_telegram_io.py",
          "symbol": "TransportTests.test_cancellation_waits_for_active_thread_before_shutdown"
        }
      ]
    },
    {
      "id": "TG-03",
      "code": [
        {
          "path": "listener/src/tg_triage/rules.py",
          "symbol": "evaluate"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_rules.py",
          "symbol": "RulesTests.test_no_keyword_list_or_keyword_helper_decides_chat_or_ticket"
        },
        {
          "path": "listener/tests/test_rules.py",
          "symbol": "RulesTests.test_short_messages_and_courtesies_are_left_to_the_model"
        }
      ],
      "prompts": [
        "listener/prompts/classify.md",
        "listener/prompts/topics.md"
      ]
    },
    {
      "id": "TG-04",
      "code": [
        {
          "path": "listener/src/tg_triage/rules.py",
          "symbol": "command_type"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_rules.py",
          "symbol": "RulesTests.test_all_commands_are_confident_and_keep_payload"
        },
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "GroupingTests.test_command_never_waits_and_gathers_earlier_messages_of_the_sender"
        }
      ]
    },
    {
      "id": "TG-05",
      "code": [
        {
          "path": "listener/src/tg_triage/store.py",
          "symbol": "Store.assign_case"
        },
        {
          "path": "listener/src/tg_triage/autonomous.py",
          "symbol": "process"
        },
        {
          "path": "listener/src/tg_triage/telegram_io.py",
          "symbol": "_paced_work"
        },
        {
          "path": "listener/src/tg_triage/rules_replies.py",
          "symbol": "_process_existing_topic"
        },
        {
          "path": "listener/src/tg_triage/rules_replies.py",
          "symbol": "_process_source_followup"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "RulesPendingStore.topic_for_source_followup"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "RulesPendingStore.commit_source_followup"
        },
        {
          "path": "listener/src/tg_triage/rules_replies.py",
          "symbol": "_complete_source_followup"
        },
        {
          "path": "listener/src/tg_triage/rules_parent_pull.py",
          "symbol": "_pull_parents"
        },
        {
          "path": "listener/src/tg_triage/rules_parent_pull.py",
          "symbol": "_reserve_pulled_group"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "restore_unposted_parent_pull"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "find_thread"
        },
        {
          "path": "listener/src/tg_triage/scenario_plans.py",
          "symbol": "intake_binding"
        },
        {
          "path": "listener/src/tg_triage/scenario_plans.py",
          "symbol": "record_ready"
        },
        {
          "path": "listener/src/tg_triage/scenario_plans.py",
          "symbol": "record_append"
        },
        {
          "path": "listener/src/tg_triage/scenario_plans.py",
          "symbol": "ScenarioContext.inspect_case"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline.scenario_context"
        },
        {
          "path": "listener/src/tg_triage/scenario_enrichment.py",
          "symbol": "ScenarioSession.next"
        },
        {
          "path": "listener/src/tg_triage/scenario_enrichment.py",
          "symbol": "ScenarioSession.search_source"
        },
        {
          "path": "listener/src/tg_triage/scenario_enrichment.py",
          "symbol": "ScenarioSession.propose_case"
        },
        {
          "path": "listener/src/tg_triage/scenario_enrichment.py",
          "symbol": "ScenarioSession.submit"
        },
        {
          "path": "listener/src/tg_triage/scenario_enrichment.py",
          "symbol": "render_preview"
        },
        {
          "path": "listener/src/tg_triage/scenario_enrichment.py",
          "symbol": "validate_case"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline.scenario_session"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "compile_read"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "sealed_read"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "judge"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "Queue.add"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "Queue.claim"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "Queue.advance"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "Queue.recover"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "Queue.result"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "GroupingTests.test_reply_joins_the_case_even_beyond_the_window"
        },
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "GroupingTests.test_message_from_another_sender_without_reply_is_a_separate_case"
        },
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "GroupingTests.test_unknown_sender_ids_never_group"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_parent_pull_live_shape_uploads_image_and_survives_restart_after_save"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_parent_pull_claim_recovers_before_generic_store_queue_recovery"
        },
        {
          "path": "listener/tests/test_chat_pacing.py",
          "symbol": "WorkerPacingTests.test_worker_collects_four_sources_at_production_pacing_defaults"
        },
        {
          "path": "listener/tests/test_autonomous.py",
          "symbol": "AutonomousTests.test_three_messages_one_ticket_first_reply"
        },
        {
          "path": "listener/tests/test_chat_pacing.py",
          "symbol": "WorkerPacingTests.test_login_text_short_context_late_photo_joint_no_early_call"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_no_reply_cannot_promote_matching_pending_root"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_group_cannot_borrow_sibling_reply_authority"
        },
        {
          "path": "listener/tests/test_rules_intake.py",
          "symbol": "RulesIntakeFactsTests.test_batch_reply_reuses_open_pending_and_original_evidence"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_link_ready_creates_exactly_one_ticket_with_both_messages"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_model_splits_new_topic_old_snapshot_and_attempts_byte_identical"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_readonly_intents_preserve_old_topic_and_match_different_sender"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_confirmation_death_leaves_recoverable_new_hold_old_unchanged"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_committed_link_replays_without_model_or_duplicate_effect"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_provider_down_multi_sweep_matches_different_sender"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_analyze_without_task_multi_sweep_matches_different_sender"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_confirmation_death_retry_hold_multi_sweep_matches_different_sender"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_request_too_large_multi_sweep_matches_different_sender"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_team_request_matches_different_sender_without_confirmation"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_sweep_yields_queued_committed_group_to_worker_and_expires"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_transient_replay_failure_is_isolated_after_expiry_and_hold"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_received_timestamps_control_window_despite_processing_backlog"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_done_checkpoint_survives_rules_fingerprint_change"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_followup_operational_error_halts_worker_and_restart_gate_immediately"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_followup_sources_change_halts_gate_and_worker_before_sweep"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_healthy_followup_plan_passes_gate_and_replays_once"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_followup_fingerprint_comparison_remains_at_worker_and_sweep"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_followup_gate_rejects_other_unreplayable_stored_states"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_no_followup_gate_and_ambiguity_match_head_for_all_batch_states"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_reply_after_30_minutes_and_search_append_join_real_thread"
        },
        {
          "path": "listener/tests/test_scenario_plans.py",
          "symbol": "ScenarioPlanTests.test_tc27_direct_plan_precedes_routing"
        },
        {
          "path": "listener/tests/test_scenario_plans.py",
          "symbol": "ScenarioPlanTests.test_tc27_parked_ready_plan_precedes_repro_result"
        },
        {
          "path": "listener/tests/test_scenario_plans.py",
          "symbol": "ScenarioPlanTests.test_tc28_batch_keeps_objectives_and_image_sources_separate"
        },
        {
          "path": "listener/tests/test_scenario_plans.py",
          "symbol": "ScenarioPlanTests.test_receipt_drift_and_broken_history_block_existing_context"
        },
        {
          "path": "listener/tests/test_scenario_enrichment.py",
          "symbol": "EnrichmentTests.test_tc29_append_revises_only_affected_and_preserves_other_goal"
        },
        {
          "path": "listener/tests/test_scenario_enrichment.py",
          "symbol": "EnrichmentTests.test_real_worker_result_refreshes_without_reclassifying"
        },
        {
          "path": "listener/tests/test_scenario_enrichment.py",
          "symbol": "EnrichmentTests.test_two_sqlite_connections_cannot_both_seal"
        },
        {
          "path": "listener/tests/test_scenario_enrichment.py",
          "symbol": "EnrichmentTests.test_integrated_webapp_worker_and_existing_qa_preview"
        },
        {
          "path": "listener/tests/test_scenario_enrichment.py",
          "symbol": "EnrichmentTests.test_tc30_document_only_does_not_queue_browser"
        },
        {
          "path": "listener/tests/test_scenario_drill.py",
          "symbol": "TestQueue.test_fifo_race"
        },
        {
          "path": "listener/tests/test_scenario_drill.py",
          "symbol": "TestQueue.test_resume_and_fencing"
        },
        {
          "path": "listener/tests/test_scenario_drill.py",
          "symbol": "TestQueue.test_corrupt_receipt"
        },
        {
          "path": "listener/tests/test_scenario_drill.py",
          "symbol": "TestQueue.test_terminal_receipt_survives_restart"
        },
        {
          "path": "listener/tests/test_scenario_drill.py",
          "symbol": "TestRead.test_controls"
        },
        {
          "path": "listener/tests/test_scenario_drill.py",
          "symbol": "TestRead.test_independent_source_and_permission"
        }
      ],
      "prompts": [
        "listener/prompts/autonomous.md"
      ]
    },
    {
      "id": "TG-06",
      "code": [
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "validate_partition"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "preflight_initial"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "pack_messages"
        },
        {
          "path": "listener/src/tg_triage/ingress_model.py",
          "symbol": "parse_ingress"
        },
        {
          "path": "listener/src/tg_triage/pacing.py",
          "symbol": "ChatCollector.release_due"
        },
        {
          "path": "listener/src/tg_triage/ingress_model.py",
          "symbol": "parse_critic"
        },
        {
          "path": "listener/src/tg_triage/rules_extraction.py",
          "symbol": "partition_and_extract"
        },
        {
          "path": "listener/src/tg_triage/rules_evaluation.py",
          "symbol": "evaluate_batch"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "Turn.configure_rules_parts"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_topics.py",
          "symbol": "ChunkTests.test_27_window_of_100_messages_is_cut_into_chunks_of_at_most_40"
        },
        {
          "path": "listener/tests/test_topics.py",
          "symbol": "PartitionTests.test_validate_partition_accepts_only_an_exact_cover"
        },
        {
          "path": "listener/tests/test_thinking.py",
          "symbol": "ThinkingTests.test_three_requests_three_tickets_corresponding_replies"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_actual_caption_long_backend_ack_fits_and_sends_image_not_merged"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_two_images_captions_reply_edges_and_independent_work_share_one_user_bundle"
        },
        {
          "path": "listener/tests/test_autonomous.py",
          "symbol": "AutonomousTests.test_three_requests_interleaved_three_corresponding_replies"
        },
        {
          "path": "listener/tests/test_chat_pacing.py",
          "symbol": "WorkerPacingTests.test_other_chat_collects_while_processing_and_next_boundary_is_not_stolen"
        },
        {
          "path": "listener/tests/test_incident_context.py",
          "symbol": "IncidentContextTests.test_critic_rejects_wrong_four_way_split_without_rewriting_or_tool_effect"
        },
        {
          "path": "listener/tests/test_incident_context.py",
          "symbol": "IncidentContextTests.test_invalid_review_fails_closed_before_plans_and_one_technical_notice"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_current_full_shared_footer_scope_precedes_optional_history_and_document_metadata"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_semantic_review_keeps_current_footer_scope_and_pixel_attribution_under_history_pressure"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_parser_rejects_missing_duplicate_foreign_or_malformed_group_indices"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_approve_preserves_first_canonical_groups_and_task_without_regeneration"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_context_lowers_whole_group_to_fixed_silent_chat_and_keeps_other_group_exact"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_context_downgrade_produces_no_telegram_reply_or_github_effect"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_reject_atomically_blocks_all_proposals_before_plans_or_external_effects"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_invalid_first_partition_cannot_be_rewritten_by_critic_into_valid_authority"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_full_untrusted_canonical_proposals_are_user_data_not_system_instructions"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_unfittable_full_proposals_fail_closed_without_truncating_or_partial_execution"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_critic_cannot_reset_shared_deadline_or_acquire_third_call"
        },
        {
          "path": "listener/tests/test_ingress_critic_contract.py",
          "symbol": "IngressCriticContractTests.test_approved_unknown_post_is_not_created_again_or_recriticized_after_restart"
        },
        {
          "path": "listener/tests/test_rules_intake.py",
          "symbol": "RulesIntakeFactsTests.test_batch_validates_all_groups_before_returning_any_decisions"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_not_linked_confirmation_and_old_path_have_separate_bounded_turns"
        }
      ],
      "prompts": [
        "listener/prompts/autonomous.md"
      ]
    },
    {
      "id": "TG-07",
      "code": [
        {
          "path": "listener/src/tg_triage/classifier.py",
          "symbol": "parse_topic_groups"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "CategoryMappingTests.test_model_feature_is_folded_into_feedback"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "CategoryMappingTests.test_the_model_category_wins_over_a_conflicting_type"
        }
      ],
      "prompts": [
        "listener/prompts/topics.md",
        "listener/prompts/case.md"
      ]
    },
    {
      "id": "TG-08",
      "code": [
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._safety"
        },
        {
          "path": "listener/src/tg_triage/decision_rules.py",
          "symbol": "RulesSnapshot.evaluate"
        },
        {
          "path": "listener/src/tg_triage/assistant_contract.py",
          "symbol": "parse"
        },
        {
          "path": "listener/src/tg_triage/assistant_core.py",
          "symbol": "build_core"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_model_judgment.py",
          "symbol": "SafetyLockTests.test_a_no_tag_group_the_model_calls_a_bug_is_an_automatic_issue"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "SingleCaseModelTests.test_untagged_unsure_ticket_asks_for_clarification"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "ChatAndReviewStateTests.test_a_failed_model_without_a_tag_asks_for_clarification"
        },
        {
          "path": "listener/tests/test_decision_rules.py",
          "symbol": "DecisionRulesTest.test_command_overrides_model_and_confidence_does_not_decide"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_search_duplicate_below_threshold_creates_related_ticket"
        },
        {
          "path": "listener/tests/test_assistant_decide_turn.py",
          "symbol": "AssistantDecideTurnTests.test_core_prefix_stable_across_batches_repair_and_links_and_audits_lookup"
        }
      ]
    },
    {
      "id": "TG-09",
      "code": [
        {
          "path": "listener/src/tg_triage/decision_rules.py",
          "symbol": "parent_pull_ready_ids"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._safety"
        },
        {
          "path": "listener/src/tg_triage/autonomous.py",
          "symbol": "_analyze"
        },
        {
          "path": "listener/src/tg_triage/autonomy_store.py",
          "symbol": "AutonomyStoreMixin.autonomous_read_context"
        },
        {
          "path": "listener/src/tg_triage/group_notices.py",
          "symbol": "analysis_text"
        },
        {
          "path": "listener/src/tg_triage/analysis_choices.py",
          "symbol": "selection_group"
        },
        {
          "path": "listener/src/tg_triage/analysis_choices.py",
          "symbol": "render"
        },
        {
          "path": "listener/src/tg_triage/analysis_task.py",
          "symbol": "projection"
        },
        {
          "path": "listener/src/tg_triage/analysis_task.py",
          "symbol": "valid_payload"
        },
        {
          "path": "listener/src/tg_triage/analysis_task.py",
          "symbol": "render"
        },
        {
          "path": "listener/src/tg_triage/ticket_status.py",
          "symbol": "resolve"
        },
        {
          "path": "listener/src/tg_triage/ticket_status.py",
          "symbol": "render"
        },
        {
          "path": "listener/src/tg_triage/rules_evaluation.py",
          "symbol": "_local_rule"
        },
        {
          "path": "listener/src/tg_triage/decision_rules.py",
          "symbol": "RulesSnapshot.reply_target_settled"
        },
        {
          "path": "listener/src/tg_triage/rules_evaluation.py",
          "symbol": "_chat_reply_ids"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "DecideIntakeTests.test_review_merge_reply_skips_both_model_routes_and_side_effects"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "DecideIntakeTests.test_review_merge_reply_requires_plain_acknowledgement_and_eligible_parent"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "CategoryMappingTests.test_a_question_command_is_chat_without_an_issue_or_a_reaction"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "CategoryMappingTests.test_a_model_question_is_chat_even_with_a_tag_and_gets_no_reaction"
        },
        {
          "path": "listener/tests/test_analysis_reply_contract.py",
          "symbol": "AnalysisReplyContractTests.test_explicit_moderation_request_gets_assessment_before_optional_specifics"
        },
        {
          "path": "listener/tests/test_analysis_reply_contract.py",
          "symbol": "AnalysisReplyContractTests.test_recent_context_never_exposes_other_chat_or_future_time"
        },
        {
          "path": "listener/tests/test_analysis_reply_contract.py",
          "symbol": "AnalysisReplyContractTests.test_cached_case_sweep_recovers_report_without_provider_or_github_write"
        },
        {
          "path": "listener/tests/test_analysis_model_regression.py",
          "symbol": "HostedAnalysisRegressionTests.test_captured_empty_answer_remains_invalid"
        },
        {
          "path": "listener/tests/test_analysis_model_regression.py",
          "symbol": "HostedAnalysisRegressionTests.test_structured_schema_requires_task"
        },
        {
          "path": "listener/tests/test_analysis_model_regression.py",
          "symbol": "HostedAnalysisRegressionTests.test_scope_prefix_never_asserts_unavailable_pixels"
        },
        {
          "path": "listener/tests/test_analysis_reply_contract.py",
          "symbol": "AnalysisReplyContractTests.test_supplied_ui_task_delivers_symptoms_without_asserting_css_root_cause"
        },
        {
          "path": "listener/tests/test_analysis_reply_contract.py",
          "symbol": "AnalysisReplyContractTests.test_plain_user_correction_reaches_model_and_can_replace_prior_bot_hypothesis"
        },
        {
          "path": "listener/tests/test_analysis_reply_contract.py",
          "symbol": "AnalysisReplyContractTests.test_untrusted_screenshot_transcript_cannot_turn_ui_analysis_into_github_write"
        },
        {
          "path": "listener/tests/test_analysis_choices_contract.py",
          "symbol": "AnalysisChoicesContractTests.test_explicit_needs_choice_boolean_must_match_options_cardinality"
        },
        {
          "path": "listener/tests/test_analysis_choices_contract.py",
          "symbol": "AnalysisChoicesContractTests.test_embedded_newline_cannot_inject_a_new_numbered_choice"
        },
        {
          "path": "listener/tests/test_analysis_choices_contract.py",
          "symbol": "AnalysisChoicesContractTests.test_single_selection_binds_sent_notice_or_original_without_model_or_mutation"
        },
        {
          "path": "listener/tests/test_analysis_choices_contract.py",
          "symbol": "AnalysisChoicesContractTests.test_mixed_backlog_selection_consumes_only_reply_and_preserves_new_bug"
        },
        {
          "path": "listener/tests/test_analysis_choices_contract.py",
          "symbol": "AnalysisChoicesContractTests.test_crash_after_selection_ack_reservation_never_replays_send"
        },
        {
          "path": "listener/tests/test_analysis_choices_contract.py",
          "symbol": "AnalysisChoicesContractTests.test_fresh_provider_requires_task_while_legacy_parser_remains_compatible"
        },
        {
          "path": "listener/tests/test_analysis_choices_contract.py",
          "symbol": "AnalysisChoicesContractTests.test_current_provider_schema_requires_task_but_parser_keeps_legacy_choices"
        },
        {
          "path": "listener/tests/test_analysis_task_contract.py",
          "symbol": "AnalysisTaskContractTests.test_valid_task_publishes_three_complete_lines_without_legacy_prose"
        },
        {
          "path": "listener/tests/test_analysis_task_contract.py",
          "symbol": "AnalysisTaskContractTests.test_present_bad_task_cannot_fall_back_to_valid_legacy_answer"
        },
        {
          "path": "listener/tests/test_analysis_task_contract.py",
          "symbol": "AnalysisTaskContractTests.test_fresh_legacy_analysis_is_rejected_but_default_parser_accepts_it"
        },
        {
          "path": "listener/tests/test_analysis_task_contract.py",
          "symbol": "AnalysisTaskContractTests.test_task_notice_is_not_an_implicit_numeric_selection_offer"
        },
        {
          "path": "listener/tests/test_analysis_task_contract.py",
          "symbol": "AnalysisTaskContractTests.test_cached_task_after_case_creation_recovers_complete_notice_without_model"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_status_for_old_chat_no_ticket_gets_truthful_host_response"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_group_nonanchor_resolves_real_anchor_issue"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_reserved_post_without_confirmed_issue_is_ambiguous_not_replayed"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_no_ticket_source_does_not_borrow_adjacent_confirmed_ticket"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_document_only_en_vi_are_exposed_as_unread_metadata_not_empty_sources"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_twenty_document_sources_fit_8kb_without_losing_ids_or_presence"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_cached_status_re_resolves_live_ledger_instead_of_replaying_old_state"
        },
        {
          "path": "listener/tests/test_status_reply_contract.py",
          "symbol": "StatusReplyContractTests.test_mixed_status_and_new_bug_keep_disjoint_effects"
        },
        {
          "path": "listener/tests/test_rules_intake.py",
          "symbol": "RulesPrefilterTests.test_merge_word_is_chat_in_propose_without_model_ticket_or_question"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "DecideIntakeTests.test_merge_single_and_mixed_prefilter_batch_skip_decide_and_render_f7"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "DecideIntakeTests.test_merge_batch_with_unmatched_pr_chat_reaches_decide"
        }
      ],
      "prompts": [
        "listener/prompts/autonomous.md"
      ]
    },
    {
      "id": "TG-10",
      "code": [
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._safety"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "ChatAndReviewStateTests.test_a_command_the_model_calls_chat_is_a_forced_issue_with_the_commands_type"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "Test37To42.test_41_a_tagged_group_that_is_only_contact_data_is_blocked_even_when_the_model_says_bug"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "AtSignTests.test_an_at_handle_typed_in_the_text_without_the_flag_is_not_a_tag"
        }
      ]
    },
    {
      "id": "TG-11",
      "code": [
        {
          "path": "listener/src/tg_triage/group_notices.py",
          "symbol": "notice_text"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_group_notices.py",
          "symbol": "NoticeTests.test_three_messages_one_ticket_replies_only_to_first"
        },
        {
          "path": "listener/tests/test_group_notices.py",
          "symbol": "NoticeTests.test_three_messages_three_tickets_reply_to_each_with_matching_link"
        }
      ]
    },
    {
      "id": "TG-12",
      "code": [
        {
          "path": "listener/src/tg_triage/group_notices.py",
          "symbol": "notice_text"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._vision_failure_plans"
        },
        {
          "path": "listener/src/tg_triage/autonomy_store.py",
          "symbol": "AutonomyStoreMixin.reserve_autonomous_clarification"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "RulesPendingStore.reserve_attempt"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "RulesPendingStore.reserve_notice"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_group_notices.py",
          "symbol": "NoticeTests.test_untagged_uncertainty_always_asks_once"
        },
        {
          "path": "listener/tests/test_group_notices.py",
          "symbol": "NoticeTests.test_questions_bounded_redacted_and_mentions_disabled"
        },
        {
          "path": "listener/tests/test_group_notices.py",
          "symbol": "NoticeTests.test_error_safe_and_ambiguous_warning"
        },
        {
          "path": "listener/tests/test_group_notices.py",
          "symbol": "NoticeTests.test_rate_limit_without_issue"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_invalid_partition_isolates_sources_and_pending_reply_creates_fresh_intake"
        },
        {
          "path": "listener/tests/test_conversation_context.py",
          "symbol": "ConversationContextTests.test_duplicate_question_after_restart_is_suppressed_sources_accounted"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_new_batch_gets_one_notice_despite_old_open_outage_and_preserves_old_plan"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_technical_notice_is_short_truthful_and_does_not_delegate_again"
        },
        {
          "path": "listener/tests/test_rules_intake.py",
          "symbol": "RulesIntakeFactsTests.test_hold_retries_survive_restart_and_escalate_once"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_link_need_info_sends_no_second_fallback"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "ExpiredStartupGuardTests.test_expired_need_info_restart_and_sweep_are_settled_readonly"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "ExpiredStartupGuardTests.test_first_sweep_expires_due_need_info_and_next_restart_is_clear"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "ExpiredStartupGuardTests.test_new_message_from_same_sender_after_expiry_starts_new_topic"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "ExpiredStartupGuardTests.test_expired_exemption_is_narrow"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "ExpiredStartupGuardTests.test_expired_source_does_not_bypass_other_binding_or_notice_blockers"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "ExpiredStartupGuardTests.test_expired_source_with_escalated_binding_still_requires_sent_escalation"
        }
      ]
    },
    {
      "id": "TG-13",
      "code": [
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._acknowledge"
        },
        {
          "path": "listener/src/tg_triage/telegram_io.py",
          "symbol": "run"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "CaseWorkerTests.test_three_messages_one_issue_and_one_ok_hand_on_the_first_message_only"
        },
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "CaseWorkerTests.test_followup_and_waiting_messages_get_no_reaction"
        },
        {
          "path": "listener/tests/test_direct_call.py",
          "symbol": "Test37To42.test_39_an_automatic_bug_in_dry_run_is_hearted_but_never_ok_handed"
        },
        {
          "path": "listener/tests/test_reactions.py",
          "symbol": "SourceReactionsSwitchTests.test_off_builds_no_reaction_sender_and_worker_gets_none"
        },
        {
          "path": "listener/tests/test_reactions.py",
          "symbol": "SourceReactionsSwitchTests.test_none_react_skips_command_heart_and_issue_reaction"
        }
      ]
    },
    {
      "id": "TG-14",
      "code": [
        {
          "path": "listener/src/tg_triage/attachments.py",
          "symbol": "AttachmentProcessor.process"
        },
        {
          "path": "listener/src/tg_triage/attachments.py",
          "symbol": "document_extension"
        },
        {
          "path": "listener/src/tg_triage/followup_store.py",
          "symbol": "FollowupStoreMixin.record_followup_evidence"
        },
        {
          "path": "listener/src/tg_triage/document_reader.py",
          "symbol": "read_documents"
        },
        {
          "path": "listener/src/tg_triage/document_reader.py",
          "symbol": "valid_proof"
        },
        {
          "path": "listener/src/tg_triage/document_reader.py",
          "symbol": "request_fits"
        },
        {
          "path": "listener/src/tg_triage/document_reader.py",
          "symbol": "valid_task_details"
        },
        {
          "path": "listener/src/tg_triage/ingress_diagnostics.py",
          "symbol": "project"
        },
        {
          "path": "listener/src/tg_triage/ingress_model.py",
          "symbol": "parse_ingress"
        },
        {
          "path": "listener/src/tg_triage/document_processing.py",
          "symbol": "prepare"
        },
        {
          "path": "listener/src/tg_triage/attachments.py",
          "symbol": "AttachmentProcessor._upload"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_attachment_note_scope.py",
          "symbol": "AttachmentNoteScopeTests.test_prepared_batch_scopes_limit_notes_to_case"
        },
        {
          "path": "listener/tests/test_attachment_note_scope.py",
          "symbol": "AttachmentNoteScopeTests.test_failures_are_scoped_and_first_failure_is_per_case"
        },
        {
          "path": "listener/tests/test_attachment_note_scope.py",
          "symbol": "AttachmentNoteScopeTests.test_unprepared_matches_same_prepared_batch"
        },
        {
          "path": "listener/tests/test_attachment_note_scope.py",
          "symbol": "AttachmentNoteScopeTests.test_image_accounting_logs_counts_and_ids_without_names"
        },
        {
          "path": "listener/tests/test_attachments.py",
          "symbol": "ImageInIssueTests.test_every_image_of_the_case_is_uploaded_with_message_id_and_ordinal_names"
        },
        {
          "path": "listener/tests/test_documents.py",
          "symbol": "RejectedDocumentTests.test_disguised_files_are_refused_when_name_and_mime_disagree"
        },
        {
          "path": "listener/tests/test_documents.py",
          "symbol": "DocumentFailureTests.test_nothing_is_ever_opened_or_unpacked"
        },
        {
          "path": "listener/tests/test_followup_enrichment.py",
          "symbol": "EnrichmentTests.test_new_photo_is_joint_on_wire_and_refreshes_canonical_bug_once"
        },
        {
          "path": "listener/tests/test_followup_enrichment.py",
          "symbol": "EnrichmentTests.test_upload_error_is_honest_and_no_reupload_after_ledger_exists"
        },
        {
          "path": "listener/tests/test_document_content_contract.py",
          "symbol": "DocumentContentContractTests.test_two_full_texts_reach_provider_without_losing_base_ids_or_truncation"
        },
        {
          "path": "listener/tests/test_document_content_contract.py",
          "symbol": "DocumentContentContractTests.test_bilingual_group_creates_one_issue_and_complete_read_proofs_precede_post"
        },
        {
          "path": "listener/tests/test_document_content_contract.py",
          "symbol": "DocumentContentContractTests.test_failed_current_document_blocks_new_even_with_actionable_caption"
        },
        {
          "path": "listener/tests/test_document_content_contract.py",
          "symbol": "DocumentContentContractTests.test_duplicate_restart_and_ambiguous_post_do_not_create_again"
        },
        {
          "path": "listener/tests/test_document_repair_contract.py",
          "symbol": "DocumentRepairContractTests.test_invalid_then_valid_repair_keeps_full_documents_ids_and_all_caps"
        },
        {
          "path": "listener/tests/test_document_repair_contract.py",
          "symbol": "DocumentRepairContractTests.test_diagnostic_telemetry_and_trace_do_not_persist_model_prose"
        },
        {
          "path": "listener/tests/test_document_repair_contract.py",
          "symbol": "DocumentRepairContractTests.test_two_invalid_outputs_are_two_attempts_without_fallback_bonus"
        },
        {
          "path": "listener/tests/test_html_long_document_contract.py",
          "symbol": "HtmlLongDocumentContractTests.test_long_document_parts_cover_utf8_bytes_once_without_gaps_or_overlap"
        },
        {
          "path": "listener/tests/test_html_document_processing.py",
          "symbol": "HTMLDocumentProcessingTests.test_wire_budget_ignores_private_fallback_and_never_serializes_it"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t1_batch_history_does_not_consume_case_limit"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t2_case_limit"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t3_absent_and_prepared_reuse"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t4_real_failure_not_retried"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t5_logs_case_and_batch"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t1_unseen_note_only_counts_attached"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t2_skipped_images_not_counted_as_unseen"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_unseen_download_failure_has_no_unseen_note"
        },
        {
          "path": "listener/tests/test_attachment_note_scope.py",
          "symbol": "AttachmentNoteScopeTests.test_unseen_note_counts_only_accepted_case_images"
        },
        {
          "path": "listener/tests/test_rules_intake.py",
          "symbol": "RulesIntakeFactsTests.test_unknown_image_and_document_upload_halt_worker_and_restart"
        }
      ]
    },
    {
      "id": "TG-15",
      "code": [
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._images"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._plan_chunk"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline._unseen_tolerated"
        },
        {
          "path": "listener/src/tg_triage/rules_replies.py",
          "symbol": "_FollowupConfirmationProvider._ask"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_image_context.py",
          "symbol": "ImageContextTests.test_photo_before_request_idle_window_and_real_payload_reuses_download"
        },
        {
          "path": "listener/tests/test_image_context.py",
          "symbol": "ImageContextTests.test_uncertain_pure_information_question_about_image_stays_silent"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_uncertain_image_group_does_not_swallow_independent_task_or_chat"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t6_autonomous_two_groups"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t7_guard_all_five_conditions"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t8_followup_incoming_outside_batch"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t9_template_validation"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_d1_unseen_caption_or_group_reply_required"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_d1_captionless_unseen_without_reply_clarifies"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t7_single_unseen_image_clarifies"
        },
        {
          "path": "listener/tests/test_image_case_limit.py",
          "symbol": "ImageCaseLimitTests.test_t8_followup_over_vision_budget_clarifies_without_upload"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_image_first_text_second_seen_image_ready_uploads_one_ticket"
        },
        {
          "path": "listener/tests/test_source_followup.py",
          "symbol": "SourceFollowupTests.test_unseen_bare_image_does_not_link_or_call_model"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_intake_passes_images_documents_and_read_context_to_both_links"
        }
      ]
    },
    {
      "id": "TG-16",
      "code": [
        {
          "path": "listener/src/tg_triage/followup_store.py",
          "symbol": "FollowupStoreMixin.followup_source"
        },
        {
          "path": "listener/src/tg_triage/store.py",
          "symbol": "Store.pending_context_source"
        },
        {
          "path": "listener/src/tg_triage/autonomy_store.py",
          "symbol": "AutonomyStoreMixin.autonomy_candidates"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_cross_chat_forged_url_and_unsent_notice_do_not_resolve"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_direct_nonfirst_reply_routes_and_partial_label_ack_does_not_call_model"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_pending_direct_source_requires_sent_notice_and_foreign_ids_do_not_authorize"
        },
        {
          "path": "listener/tests/test_autonomous.py",
          "symbol": "AutonomousTests.test_recurrence_episode_requires_actual_reply_to_update"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_reply_to_sent_autonomous_confirmation_updates_once_with_actual_edge"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_confirmation_alias_requires_sent_same_chat_current_source_issue"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_confirmation_cycle_is_rejected_without_recursive_resolution"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_stored_sent_confirmation_resolves_when_autonomous_mode_is_off"
        }
      ]
    },
    {
      "id": "TG-17",
      "code": [
        {
          "path": "listener/src/tg_triage/admin_people.py",
          "symbol": "allowed"
        },
        {
          "path": "listener/src/tg_triage/admin_people.py",
          "symbol": "Accounts.change"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_Handler._ticket_right"
        },
        {
          "path": "listener/src/tg_triage/delivery_people.py",
          "symbol": "can_merge"
        },
        {
          "path": "listener/src/tg_triage/project_worker.py",
          "symbol": "build_pipeline"
        },
        {
          "path": "listener/src/tg_triage/followups.py",
          "symbol": "_run"
        },
        {
          "path": "listener/src/tg_triage/assistant_github.py",
          "symbol": "GitHubReader.get_ticket"
        },
        {
          "path": "listener/src/tg_triage/assistant_local.py",
          "symbol": "LocalReader.get_messages"
        },
        {
          "path": "listener/src/tg_triage/assistant_errors.py",
          "symbol": "ToolDenied"
        },
        {
          "path": "listener/src/tg_triage/assistant_contract.py",
          "symbol": "guard_target"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_agent_reports"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "tick"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_save_decision"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_Handler._agent_decision"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "verify_patch"
        },
        {
          "path": "listener/src/tg_triage/microbig_models.py",
          "symbol": "export_catalog"
        },
        {
          "path": "listener/src/tg_triage/microbig_models.py",
          "symbol": "catalog"
        },
        {
          "path": "listener/src/tg_triage/microbig_models.py",
          "symbol": "change"
        },
        {
          "path": "listener/src/tg_triage/microbig_models.py",
          "symbol": "pinned"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "process"
        },
        {
          "path": "listener/src/tg_triage/delivery_intake.py",
          "symbol": "run"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._admit_one"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._do_approve_patch"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._do_create_pr"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._merge"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._deployment"
        },
        {
          "path": "listener/src/tg_triage/delivery_admin.py",
          "symbol": "DeliveryAdmin.command"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "rework_for"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._sync_state"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._precheck"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._confirm"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._forget_clicks"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._do_link_pr"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_agent_progress"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_agent_work"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_job_image"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "gd2_result"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "propose"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "begin_fix"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "end_fix"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "live_for"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "end_repair"
        },
        {
          "path": "listener/src/tg_triage/microbig_models.py",
          "symbol": "check_by_job"
        },
        {
          "path": "listener/src/tg_triage/vendor_connect.py",
          "symbol": "Job"
        },
        {
          "path": "listener/src/tg_triage/vendor_connect.py",
          "symbol": "Helper.handle"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_Handler._vendor_change"
        },
        {
          "path": "listener/src/tg_triage/nexora_flow.py",
          "symbol": "validate_command"
        },
        {
          "path": "listener/src/tg_triage/nexora_flow.py",
          "symbol": "next_step"
        },
        {
          "path": "listener/src/tg_triage/nexora_worker.py",
          "symbol": "Worker.create"
        },
        {
          "path": "listener/src/tg_triage/nexora_worker.py",
          "symbol": "Worker.merge"
        },
        {
          "path": "listener/src/tg_triage/nexora_worker.py",
          "symbol": "Worker.deploy"
        },
        {
          "path": "listener/src/tg_triage/nexora_proof.py",
          "symbol": "observe"
        },
        {
          "path": "listener/src/tg_triage/main_project.py",
          "symbol": "apply"
        },
        {
          "path": "listener/src/tg_triage/main_routes.py",
          "symbol": "preview"
        },
        {
          "path": "listener/src/tg_triage/main_routes.py",
          "symbol": "open_work"
        },
        {
          "path": "listener/src/tg_triage/main_routes.py",
          "symbol": "trial"
        },
        {
          "path": "listener/src/tg_triage/main_rotation.py",
          "symbol": "run"
        },
        {
          "path": "listener/src/tg_triage/main_rotation.py",
          "symbol": "recover"
        },
        {
          "path": "listener/src/tg_triage/main_github.py",
          "symbol": "MainGitHub.verify"
        },
        {
          "path": "listener/src/tg_triage/gd2_worker.py",
          "symbol": "Gd2Worker._reload_main"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_admin_people.py",
          "symbol": "Matrix.test_all_commands_and_routes_are_classified"
        },
        {
          "path": "listener/tests/test_admin_people.py",
          "symbol": "Projects.test_colliding_issue_numbers_foreign_urls_board_counts_and_order"
        },
        {
          "path": "listener/tests/test_admin_people.py",
          "symbol": "Delivery.test_merge_rechecks_right_after_the_worker_has_claimed_the_write"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_repo_identity_change_and_forged_or_missing_source_url_fail_closed"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_persisted_plan_resume_under_changed_repo_never_posts"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_canonical_source_url_casefold_still_accepts_same_repo"
        },
        {
          "path": "listener/tests/test_assistant_tools.py",
          "symbol": "ToolBoxTests.test_prompt_injection_end_to_end_keeps_scope_and_budget"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_unproven_search_holds_with_real_guard_name"
        },
        {
          "path": "listener/tests/test_assistant_decide_turn.py",
          "symbol": "AssistantDecideTurnTests.test_other_repo_number_and_collision_cannot_prove_append_or_refs"
        },
        {
          "path": "listener/tests/test_agent_reports.py",
          "symbol": "ReaderTests.test_one_proposal_per_issue_and_no_raw_data"
        },
        {
          "path": "listener/tests/test_agent_reports.py",
          "symbol": "ReportApiTests.test_unauthorized_and_missing"
        },
        {
          "path": "listener/tests/test_agent_execution.py",
          "symbol": "DecisionTests.test_full_flow_and_artifact_integrity"
        },
        {
          "path": "listener/tests/test_agent_execution.py",
          "symbol": "DecisionTests.test_session_origin_csrf_revision_and_action"
        },
        {
          "path": "listener/tests/test_microbig_models.py",
          "symbol": "ModelTests.test_auth_scope_and_input"
        },
        {
          "path": "listener/tests/test_vendor_connect.py",
          "symbol": "HelperTests.test_open_the_link_paste_the_code_done"
        },
        {
          "path": "listener/tests/test_vendor_connect.py",
          "symbol": "HelperTests.test_only_admin_may_call_and_it_leaves_when_idle"
        },
        {
          "path": "listener/tests/test_vendor_connect.py",
          "symbol": "AdminTests.test_connecting_needs_this_page_and_the_password"
        },
        {
          "path": "listener/tests/test_microbig_models.py",
          "symbol": "ModelTests.test_pinned_across_save_restore_and_execution"
        },
        {
          "path": "listener/tests/test_microbig_models.py",
          "symbol": "CatalogTests.test_switch_to_uncached_account_invalidates_old_catalog"
        },
        {
          "path": "listener/tests/test_delivery_cases.py",
          "symbol": "Tickets.test_tc01_new_install_is_off_and_writes_nothing"
        },
        {
          "path": "listener/tests/test_delivery_cases.py",
          "symbol": "Tickets.test_tc02_enable_records_floor_and_adopts_nothing_old"
        },
        {
          "path": "listener/tests/test_delivery_flow.py",
          "symbol": "Journey.test_full_path_sends_one_reply_to_the_source_message"
        },
        {
          "path": "listener/tests/test_delivery_review.py",
          "symbol": "LostDatabase.test_a_merge_click_in_its_window_is_not_replayed"
        },
        {
          "path": "listener/tests/test_delivery_review.py",
          "symbol": "UnknownPullRequest.test_two_matches_are_never_linked_nor_taken_as_absent"
        },
        {
          "path": "listener/tests/test_delivery_review.py",
          "symbol": "SharedPullRequest.test_rework_of_the_other_ticket_blocks_manual_and_automatic_merge"
        },
        {
          "path": "listener/tests/test_delivery_service.py",
          "symbol": "Rework.test_a_request_from_a_lost_database_changes_nothing_after_enabling_again"
        },
        {
          "path": "listener/tests/test_delivery_review.py",
          "symbol": "UnknownPullRequest.test_a_pull_request_linked_to_another_ticket_is_never_taken_as_absent"
        },
        {
          "path": "listener/tests/test_delivery_review.py",
          "symbol": "UnknownPullRequest.test_a_closed_match_is_not_taken_beside_one_that_is_linked_elsewhere"
        },
        {
          "path": "listener/tests/test_admin_static.py",
          "symbol": "AdminStaticTests.test_delivery_confirm_field_borders_reach_three_to_one_in_browser"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "Proposal.test_the_gd2_report_is_the_proposal"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "Proposal.test_nothing_to_approve_without_a_reproduced_fault"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "Fixing.test_two_owner_actions_from_ticket_to_reply"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "Fixing.test_what_the_agent_left_is_checked_again"
        },
        {
          "path": "listener/tests/test_agent_progress.py",
          "symbol": "ProgressApiTests.test_progress_is_bounded_redacted_and_needs_a_login"
        },
        {
          "path": "listener/tests/test_agent_progress.py",
          "symbol": "ProgressApiTests.test_a_dead_or_cancelled_run_is_not_shown_as_running"
        },
        {
          "path": "listener/tests/test_agent_progress.py",
          "symbol": "ProgressApiTests.test_reports_without_the_new_folders_are_unchanged"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "ModelCheck.test_the_agent_loop_answers_the_check_once"
        },
        {
          "path": "listener/tests/test_agent_reports.py",
          "symbol": "ReaderTests.test_nothing_runs_until_the_loops_are_enabled"
        },
        {
          "path": "listener/tests/test_agent_reports.py",
          "symbol": "ReaderTests.test_reports_left_by_the_earlier_version"
        },
        {
          "path": "listener/tests/test_agent_execution.py",
          "symbol": "DecisionTests.test_untrusted_edits"
        },
        {
          "path": "listener/tests/test_agent_execution.py",
          "symbol": "DecisionTests.test_interrupted_never_replays"
        },
        {
          "path": "listener/tests/test_agent_execution.py",
          "symbol": "DecisionTests.test_issue_changed_while_the_agent_works"
        },
        {
          "path": "listener/tests/test_delivery_units.py",
          "symbol": "DeliveryUnitTests.test_installing_the_loops_does_not_switch_them_on"
        },
        {
          "path": "listener/tests/test_nexora_agent.py",
          "symbol": "Review.test_known_faults_of_the_source_travel_with_the_patch_and_a_reason_reaches_the_owner"
        },
        {
          "path": "listener/tests/test_nexora_delivery_worker.py",
          "symbol": "Worker.test_two_repos_same_pr_numbers_and_order"
        },
        {
          "path": "listener/tests/test_nexora_delivery_worker.py",
          "symbol": "Worker.test_no_right_never_attempts_ready_or_merge"
        },
        {
          "path": "listener/tests/test_nexora_delivery_proof.py",
          "symbol": "Proof.test_owner_may_confirm_what_the_agent_could_not_see"
        },
        {
          "path": "listener/tests/test_nexora_delivery_week.py",
          "symbol": "BusyWeek.test_both_tickets_end_in_one_reply"
        },
        {
          "path": "listener/tests/test_main_project.py",
          "symbol": "Override.test_missing_damaged_and_removed"
        },
        {
          "path": "listener/tests/test_main_project.py",
          "symbol": "Routes.test_removal_shows_work_and_checks_again_at_save"
        },
        {
          "path": "listener/tests/test_main_project.py",
          "symbol": "Rotation.test_crash_while_restoring_previous_selection"
        },
        {
          "path": "listener/tests/test_main_project.py",
          "symbol": "Override.test_renamed_transport_pins_every_write"
        },
        {
          "path": "listener/tests/test_main_project.py",
          "symbol": "Admin.test_main_write_guards"
        },
        {
          "path": "listener/tests/test_main_project_ui.py",
          "symbol": "MainPage.test_preview_cancel_and_public_consent"
        }
      ]
    },
    {
      "id": "TG-18",
      "code": [
        {
          "path": "listener/src/tg_triage/recent_tickets.py",
          "symbol": "candidates"
        },
        {
          "path": "listener/src/tg_triage/rules_effects.py",
          "symbol": "_append_target_current"
        },
        {
          "path": "listener/src/tg_triage/followup_model.py",
          "symbol": "validate_followup"
        },
        {
          "path": "listener/src/tg_triage/github_issues.py",
          "symbol": "GitHubIssues.refresh_issue"
        },
        {
          "path": "listener/src/tg_triage/followup_store.py",
          "symbol": "FollowupStoreMixin.register_managed_issue"
        },
        {
          "path": "listener/src/tg_triage/lifecycle.py",
          "symbol": "closed_decision"
        },
        {
          "path": "listener/src/tg_triage/recent_tickets.py",
          "symbol": "upcoming_replay_target"
        },
        {
          "path": "listener/src/tg_triage/rules_intake.py",
          "symbol": "_replay_creation_deferred"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_update_comment_only_uses_trusted_number_and_keeps_body"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_recent_duplicate_screenshots_append_without_tool_calls"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_recent_ambiguity_asks_with_candidates_before_writing"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_uncertain_intent_failure_and_chat_never_write"
        },
        {
          "path": "listener/tests/test_followup_enrichment.py",
          "symbol": "EnrichmentTests.test_existing_manual_body_title_or_owned_label_edits_preserved"
        },
        {
          "path": "listener/tests/test_followup_enrichment.py",
          "symbol": "EnrichmentTests.test_update_roles_accept_actual_reply_but_reject_unprovided_ids"
        },
        {
          "path": "listener/tests/test_followup_enrichment.py",
          "symbol": "EnrichmentTests.test_preflight_get_failure_is_not_sent_but_readback_failure_is_ambiguous"
        },
        {
          "path": "listener/tests/test_lifecycle.py",
          "symbol": "LifecycleTests.test_reply_old_parent_cannot_repeat_same_episode_but_fresh_success_can_create_next"
        },
        {
          "path": "listener/tests/test_html_long_document_contract.py",
          "symbol": "HtmlLongDocumentContractTests.test_continue_html_facts_and_read_proof_precede_real_fake_github_comment"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_pulled_decide_packet_preserves_recent_window_id_bound_and_original_payload"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_pulled_batch_reruns_original_packet_to_keep_recent_candidates"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_recent_append_with_pull_releases_parent_and_recovers_without_repeating_write"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_recent_ticket_question_with_pull_keeps_only_originals_in_waiting_topic"
        },
        {
          "path": "listener/tests/test_assistant_contract.py",
          "symbol": "ContractTests.test_upcoming_target_is_opaque_in_packet_and_audit_but_bound_in_plan"
        },
        {
          "path": "listener/tests/test_rules_pending_store.py",
          "symbol": "RulesPendingStoreTests.test_m8_atomic_upcoming_receipts_and_done_without_legacy_ticket_number"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_upcoming_append_waits_for_proven_t4_and_replays_once_across_restart"
        }
      ],
      "prompts": [
        "listener/prompts/followup.md"
      ]
    },
    {
      "id": "TG-19",
      "code": [
        {
          "path": "listener/src/tg_triage/followup_store.py",
          "symbol": "FollowupStoreMixin.followup_context"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "Turn.record"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "pack_messages"
        },
        {
          "path": "listener/src/tg_triage/topic_store.py",
          "symbol": "TopicStoreMixin.enable_topic_registry"
        },
        {
          "path": "listener/src/tg_triage/topic_store.py",
          "symbol": "project_chat"
        },
        {
          "path": "listener/src/tg_triage/trace.py",
          "symbol": "trace"
        },
        {
          "path": "listener/src/tg_triage/autonomy_store.py",
          "symbol": "AutonomyStoreMixin.autonomous_clarification_context"
        },
        {
          "path": "listener/src/tg_triage/router_transport.py",
          "symbol": "chat"
        },
        {
          "path": "listener/src/tg_triage/assistant_loop.py",
          "symbol": "AttemptTracker.finish"
        },
        {
          "path": "listener/src/tg_triage/assistant.py",
          "symbol": "run_turn"
        },
        {
          "path": "listener/src/tg_triage/assistant_extractor.py",
          "symbol": "AssistantExtractor.run"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_general_followup_serialization_retains_reply_and_chronological_history"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_restart_and_trimmed_model_history_retain_prior_binding"
        },
        {
          "path": "listener/tests/test_thinking.py",
          "symbol": "ThinkingTests.test_screenshot_confirmed_context_survives_restart_and_history_trim"
        },
        {
          "path": "listener/tests/test_thinking_pos_context.py",
          "symbol": "POSContextTests.test_six_and_twenty_sources_fit_without_losing_mandatory_metadata"
        },
        {
          "path": "listener/tests/test_thinking_pos_context.py",
          "symbol": "POSContextTests.test_structured_cloud_redaction_preserves_identity_numbers_and_removes_text_contacts"
        },
        {
          "path": "listener/tests/test_followup_enrichment.py",
          "symbol": "EnrichmentTests.test_packet_marks_source_and_reply_excerpts_as_truncated"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_hydration_bounded_cursor_idempotent_and_accounting_unchanged"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_generic_legacy_time_followup_is_not_membership"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_partial_historical_split_exposes_bindings_unassigned_and_intake_scope"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_events_immutable_and_have_alexchu_provenance_no_text"
        },
        {
          "path": "listener/tests/test_trace_autonomous.py",
          "symbol": "AutonomousTraceTests.test_nonanchor_batch_member_resolves_job_and_issue_expands_all_sources"
        },
        {
          "path": "listener/tests/test_conversation_context.py",
          "symbol": "ConversationContextTests.test_upgrade_old_empty_plan_recovers_actual_canned_question"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_cached_implicit_pending_plan_cannot_execute_after_upgrade"
        },
        {
          "path": "listener/tests/test_reply_authority.py",
          "symbol": "ReplyAuthorityTests.test_queued_planned_ambiguous_followup_recovery_requires_original_reply"
        },
        {
          "path": "listener/tests/test_assistant_integration.py",
          "symbol": "AssistantIntegrationTests.test_default_config_ab_byte_identity_decisions_and_runs"
        },
        {
          "path": "listener/tests/test_assistant_integration.py",
          "symbol": "AssistantIntegrationTests.test_shadow_committed_decision_zero_side_effects_all_other_tables"
        },
        {
          "path": "listener/tests/test_assistant_integration.py",
          "symbol": "AssistantIntegrationTests.test_live_happy_path_through_pipeline_seam"
        },
        {
          "path": "listener/tests/test_assistant_review_fixes.py",
          "symbol": "AssistantReviewFixTests.test_live_image_infra_holds_without_attempts_escalation_or_deepseek"
        },
        {
          "path": "listener/tests/test_assistant_review_fixes.py",
          "symbol": "AssistantReviewFixTests.test_unmapped_topic_refs_colliding_with_real_ids_hold_in_live_mode"
        },
        {
          "path": "listener/tests/test_assistant_review_fixes.py",
          "symbol": "AssistantReviewFixTests.test_evaluate_seam_paces_reserved_single_reply_and_ops_paths"
        },
        {
          "path": "listener/tests/test_assistant_review_fixes.py",
          "symbol": "AssistantReviewFixTests.test_shutdown_join_is_bounded_and_late_worker_does_not_touch_closed_store"
        },
        {
          "path": "listener/tests/test_assistant_review_fixes.py",
          "symbol": "AssistantReviewFixTests.test_live_missing_key_config_fails_closed_shadow_stays_nonfatal"
        },
        {
          "path": "listener/tests/test_assistant_round3.py",
          "symbol": "AssistantRound3Tests.test_done_foreground_partition_rejection_escalates_like_disabled"
        },
        {
          "path": "listener/tests/test_assistant_round3.py",
          "symbol": "AssistantRound3Tests.test_escalated_source_reply_refusal_spends_fourth_attempt_like_disabled"
        },
        {
          "path": "listener/tests/test_assistant_round3.py",
          "symbol": "AssistantRound3Tests.test_slow_tool_loop_spends_attempt_without_poisoning_breakers"
        },
        {
          "path": "listener/tests/test_assistant_round3.py",
          "symbol": "AssistantRound3Tests.test_connection_refused_and_upstream_429_remain_infra_without_attempts"
        },
        {
          "path": "listener/tests/test_assistant_round3.py",
          "symbol": "AssistantRound3Tests.test_split_failed_part_takes_precedence_over_infra"
        },
        {
          "path": "listener/tests/test_assistant_round3.py",
          "symbol": "AssistantRound3Tests.test_disabled_ignores_bad_router_key_file_without_reading_it"
        },
        {
          "path": "listener/tests/test_eval_assistant_p8.py",
          "symbol": "EvalAssistantP8Tests.test_all_media_sources_captions_pixels_and_ids_match_canonical_table"
        },
        {
          "path": "listener/tests/test_eval_assistant_p8.py",
          "symbol": "EvalAssistantP8Tests.test_media_description_is_narrative_only_and_missing_description_fails_loudly"
        },
        {
          "path": "listener/tests/test_eval_assistant_p8.py",
          "symbol": "EvalAssistantP8Tests.test_media_fake_chat_multimodal_diagnostics_and_two_groups_still_fail"
        },
        {
          "path": "listener/tests/test_eval_assistant_p8.py",
          "symbol": "EvalAssistantP8Tests.test_matching_state_and_template_with_two_groups_still_fails"
        },
        {
          "path": "listener/tests/test_assistant_round5.py",
          "symbol": "AssistantRound5Tests.test_unclaimed_ready_is_revalidated_for_every_departure_and_peek"
        },
        {
          "path": "listener/tests/test_assistant_round5.py",
          "symbol": "AssistantRound5Tests.test_never_admitted_wait_expires_without_failure_or_deadline_reset"
        },
        {
          "path": "listener/tests/test_assistant_round5.py",
          "symbol": "AssistantRound5Tests.test_closed_ready_topic_releases_real_pipeline_queue_within_lease"
        },
        {
          "path": "listener/tests/test_assistant_round5.py",
          "symbol": "AssistantRound5Tests.test_queue_only_timeout_uses_existing_foreground_escalation"
        },
        {
          "path": "listener/tests/test_assistant_round5.py",
          "symbol": "AssistantRound5Tests.test_router_accepts_only_one_whole_fence_and_deepseek_is_unchanged"
        },
        {
          "path": "listener/tests/test_assistant_round5.py",
          "symbol": "AssistantRound5Tests.test_queue_wait_tracker_retains_failures_and_backoff"
        },
        {
          "path": "listener/tests/test_assistant_round5.py",
          "symbol": "AssistantRound5Tests.test_schema_rejection_classifications_do_not_return_content"
        },
        {
          "path": "listener/tests/test_eval_assistant_p8.py",
          "symbol": "EvalAssistantP8Tests.test_schema_diagnostics_classify_without_recording_reply_content"
        }
      ]
    },
    {
      "id": "TG-20",
      "code": [
        {
          "path": "listener/src/tg_triage/followups.py",
          "symbol": "_apply_context"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_historical_conflict_persists_and_requires_same_anchor_repair"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_foreign_chat_author_and_unproven_binding_block"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_negated_or_quoted_labels_never_confirm_binding"
        }
      ]
    },
    {
      "id": "TG-21",
      "code": [
        {
          "path": "listener/src/tg_triage/followups.py",
          "symbol": "_plan"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_split_two_total_and_reply_new_message_preserves_original_fields"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_invalid_partition_asks_no_new_issue"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_foreign_or_duplicate_source_role_ids_cannot_bypass_full_partition"
        }
      ]
    },
    {
      "id": "TG-22",
      "code": [
        {
          "path": "listener/src/tg_triage/classifier.py",
          "symbol": "Classifier.analyze_source_roles"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followup_retry.py",
          "symbol": "RetryTests.test_minimal_role_request_never_calls_full_followup"
        },
        {
          "path": "listener/tests/test_followup_retry.py",
          "symbol": "RetryTests.test_role_ids_must_exactly_cover_requested_subset"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_third_request_or_unknown_role_never_suppressed"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_captionless_only_unassigned_bypasses_provider_with_complete_anchors"
        }
      ]
    },
    {
      "id": "TG-23",
      "code": [
        {
          "path": "listener/src/tg_triage/followups.py",
          "symbol": "_plan"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_later_confirmed_media_assignment_comments_correct_sibling_without_new_issue"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_repeat_split_does_not_duplicate_then_ordinal_update"
        },
        {
          "path": "listener/tests/test_followup_context.py",
          "symbol": "ContextTests.test_truncated_provider_json_is_identified_not_true_uncertainty"
        }
      ]
    },
    {
      "id": "TG-24",
      "code": [
        {
          "path": "listener/src/tg_triage/followup_store.py",
          "symbol": "FollowupStoreMixin.reserve_followup_operation"
        },
        {
          "path": "listener/src/tg_triage/autonomy_store.py",
          "symbol": "AutonomyStoreMixin.save_autonomous_plans"
        },
        {
          "path": "listener/src/tg_triage/autonomy_store.py",
          "symbol": "AutonomyStoreMixin.reserve_autonomous_outage"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "check_before_recovery"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "_recoverable_batch_groups"
        },
        {
          "path": "listener/src/tg_triage/assistant_contract.py",
          "symbol": "guard_provenance"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.plan"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.claim"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.attach"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.submit"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.reconcile"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.stopped"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "EditorHost.send"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "EditorHost.reconcile"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "audit_connection"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "followup_send"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "previous_media"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "commit_followup_media"
        },
        {
          "path": "listener/src/tg_triage/editor_supervisor.py",
          "symbol": "SupervisedEditor.recover"
        },
        {
          "path": "listener/src/tg_triage/editor_supervisor.py",
          "symbol": "SupervisedEditor.observe_post"
        },
        {
          "path": "listener/src/tg_triage/editor_supervisor.py",
          "symbol": "UserUnits.gone"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_crash_reserved_create_never_reposts_even_new_reply"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_resume_done_create_only_remaining_planned_comment"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_partial_split_keeps_confirmed_links_no_unknown_link"
        },
        {
          "path": "listener/tests/test_autonomous.py",
          "symbol": "AutonomousTests.test_followup_batch_commit_crash_resumes_one_durable_job"
        },
        {
          "path": "listener/tests/test_conversation_context.py",
          "symbol": "ConversationContextTests.test_technical_outage_late_batch_restart_notifies_new_anchor_without_merging"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_same_failed_batch_duplicate_and_restart_never_resends_or_reclassifies"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_crash_after_notice_reservation_is_not_resent_but_new_anchor_can_notify"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_ambiguous_send_is_terminal_for_same_anchor_but_not_other_batch"
        },
        {
          "path": "listener/tests/test_rules_intake.py",
          "symbol": "RulesIntakeFactsTests.test_completed_append_with_two_replies_recovers_without_reposting"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "RulesBootstrapTests.test_startup_halt_checks_reserved_comment_before_any_recovery"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_phase_one_provenance_holds_whole_batch_including_ready_sibling"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_204_is_not_a_url"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_lost_submit_and_media"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_claim_race"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_restart_before_and_after_link"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_qa_aba"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_cross_row_slot_corruption"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_cross_row_url_corruption"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_pipeline_creates_once_without_cli_or_rest"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_restart_after_attach_restores_exact_bytes"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_lost_post_holds"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_tamper_blocks_startup_and_historical_reuse"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Routes.test_followup_photo_comment"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Routes.test_followup_recurrence_only_updates_new_root"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Routes.test_lost_readback_does_not_record_or_retry"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Routes.test_inconsistent_payload_rolls_back_result_and_does_not_retry"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Routes.test_no_editor_refresh_when_body_could_race"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Routes.test_n9_full_decision_path"
        },
        {
          "path": "listener/tests/test_editor_supervisor.py",
          "symbol": "Lifecycle.test_read_only_after_lost_post_and_expiry"
        },
        {
          "path": "listener/tests/test_editor_supervisor.py",
          "symbol": "Lifecycle.test_no_plain_ack_or_stale_monitor"
        },
        {
          "path": "listener/tests/test_editor_supervisor.py",
          "symbol": "Lifecycle.test_unreadable_group_keeps_slot"
        },
        {
          "path": "listener/tests/test_editor_supervisor.py",
          "symbol": "GroupProof.test_dead_main_pid_is_insufficient"
        }
      ]
    },
    {
      "id": "TG-25",
      "code": [
        {
          "path": "listener/src/tg_triage/followups.py",
          "symbol": "sweep"
        },
        {
          "path": "listener/src/tg_triage/telegram_io.py",
          "symbol": "_paced_work"
        },
        {
          "path": "listener/src/tg_triage/runtime.py",
          "symbol": "ProcessLock"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.claim"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.attach"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "Process.call"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "Process.close"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "Ledger.preflight"
        },
        {
          "path": "listener/src/tg_triage/editor_supervisor.py",
          "symbol": "SupervisedEditor.send"
        },
        {
          "path": "listener/src/tg_triage/editor_supervisor.py",
          "symbol": "SupervisedEditor._start"
        },
        {
          "path": "listener/src/tg_triage/editor_unit.py",
          "symbol": "run"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_two_parallel_replies_share_root_one_split"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupAsyncTests.test_notice_transport_does_not_hold_ingress_database_lock"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_restart_sweep_queued_no_new_incoming"
        },
        {
          "path": "listener/tests/test_chat_pacing.py",
          "symbol": "WorkerPacingTests.test_recovery_progress_is_scoped_while_other_chats_keep_collecting"
        },
        {
          "path": "listener/tests/test_process_lock.py",
          "symbol": "ProcessLockTests.test_other_process_is_blocked_then_acquires_after_release"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_commit_before_io"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_fifo_and_isolation"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_unconfirmed_exit_keeps_slot"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_expired_prewrite_does_not_starve_same_target"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_shared_legacy_quota"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Boundaries.test_required_shortfall_selects_nothing"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Boundaries.test_optional_first_does_not_steal_last_hourly_slot"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Boundaries.test_text_only_requires_explicit_opt_in"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Boundaries.test_automatic_edit_stops_before_open"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "Boundaries.test_wrong_media_blocks_next_append_on_that_issue"
        },
        {
          "path": "listener/tests/test_editor_supervisor.py",
          "symbol": "Lifecycle.test_ambiguous_file_never_replayed_or_promoted_by_post_reader"
        },
        {
          "path": "listener/tests/test_editor_supervisor.py",
          "symbol": "Lifecycle.test_death_proof_before_release_and_restored_file"
        },
        {
          "path": "listener/tests/test_editor_supervisor.py",
          "symbol": "Lifecycle.test_wrong_identity_no_start_and_no_write"
        }
      ]
    },
    {
      "id": "TG-26",
      "code": [
        {
          "path": "listener/src/tg_triage/group_notices.py",
          "symbol": "notify"
        },
        {
          "path": "listener/src/tg_triage/rules_ops.py",
          "symbol": "_send_ops"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_group_notices.py",
          "symbol": "NoticeTests.test_restart_reserved_failed_sent_never_retry"
        },
        {
          "path": "listener/tests/test_followup_retry.py",
          "symbol": "RetryTests.test_edit_failure_never_falls_back_to_send_or_retries"
        },
        {
          "path": "listener/tests/test_followup_retry.py",
          "symbol": "RetryTests.test_reserved_edit_crash_is_terminal_after_restart"
        },
        {
          "path": "listener/tests/test_rules_intake.py",
          "symbol": "RulesIntakeFactsTests.test_sweep_stops_at_unknown_question_notice_before_next_topic"
        }
      ]
    },
    {
      "id": "TG-27",
      "code": [
        {
          "path": "listener/src/tg_triage/followup_store.py",
          "symbol": "FollowupStoreMixin.retry_followup_analysis"
        },
        {
          "path": "listener/src/tg_triage/trace.py",
          "symbol": "trace"
        },
        {
          "path": "listener/src/tg_triage/lifecycle.py",
          "symbol": "closed_decision"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_done_operation_idempotent_mapping_and_legacy_seed_once"
        },
        {
          "path": "listener/tests/test_followup_retry.py",
          "symbol": "RetryTests.test_retry_refuses_unsafe_or_unmatched_state"
        },
        {
          "path": "listener/tests/test_followup_retry.py",
          "symbol": "RetryTests.test_explicit_retry_edits_existing_notice_once_with_immutable_audit"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_trace_cli_readonly_file_hash_mtime_no_credentials_model_or_network"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_legacy_minimal_database_reports_gaps_without_migration"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_issue_selector_repo_exact_no_forged_user_url_or_crosschat_reply"
        },
        {
          "path": "listener/tests/test_lifecycle.py",
          "symbol": "LifecycleTests.test_resumed_related_plan_rechecks_latest_verified_episode_boundary"
        }
      ]
    },
    {
      "id": "TG-28",
      "code": [
        {
          "path": "listener/src/tg_triage/group_notices.py",
          "symbol": "address_from_public_bio"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_profile_address.py",
          "symbol": "BioTests.test_only_explicit_self_description_sets_address"
        },
        {
          "path": "listener/tests/test_profile_address.py",
          "symbol": "ProfileTests.test_profile_cache_is_bounded_ttl_and_has_no_bio_persistence"
        },
        {
          "path": "listener/tests/test_profile_address.py",
          "symbol": "ProfileTests.test_timeout_blocked_failure_and_unknown_profiles_fallback"
        }
      ]
    },
    {
      "id": "TG-29",
      "code": [
        {
          "path": "listener/src/tg_triage/group_notices.py",
          "symbol": "personalize_notice"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_profile_address.py",
          "symbol": "BioTests.test_personalization_preserves_quoted_source_and_urls"
        },
        {
          "path": "listener/tests/test_profile_address.py",
          "symbol": "ProfileTests.test_normal_send_and_notice_edit_resolve_actual_stored_source_author"
        }
      ]
    },
    {
      "id": "TG-30",
      "code": [
        {
          "path": "listener/src/tg_triage/provider.py",
          "symbol": "CloudProvider._ask"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "Turn.attempt"
        },
        {
          "path": "listener/src/tg_triage/thinking_transport.py",
          "symbol": "complete"
        },
        {
          "path": "listener/src/tg_triage/__main__.py",
          "symbol": "_build_classifier"
        },
        {
          "path": "listener/src/tg_triage/classifier.py",
          "symbol": "Classifier.analyze_ingress"
        },
        {
          "path": "listener/src/tg_triage/decision_rules.py",
          "symbol": "RulesSnapshot.model_context"
        },
        {
          "path": "listener/src/tg_triage/rules_extraction.py",
          "symbol": "split_and_extract"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "Turn.configure_rules_parts"
        },
        {
          "path": "listener/src/tg_triage/rules_ops.py",
          "symbol": "_request_too_large"
        },
        {
          "path": "listener/src/tg_triage/codex_app_relay.py",
          "symbol": "_turn_start"
        },
        {
          "path": "listener/src/tg_triage/repro_app_server.py",
          "symbol": "bind_app_server_turn"
        },
        {
          "path": "listener/src/tg_triage/code_repro_trace.py",
          "symbol": "ReproTrace.model_call"
        },
        {
          "path": "listener/src/tg_triage/assistant_app_server.py",
          "symbol": "bind_decide_chat"
        },
        {
          "path": "listener/src/tg_triage/assistant_app_server.py",
          "symbol": "pixels_fit"
        },
        {
          "path": "listener/src/tg_triage/assistant.py",
          "symbol": "run_turn"
        },
        {
          "path": "listener/src/tg_triage/assistant_extractor.py",
          "symbol": "AssistantExtractor._record_usage"
        },
        {
          "path": "listener/src/tg_triage/assistant_extractor.py",
          "symbol": "AssistantExtractor.prune_pending"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "record_model_call"
        },
        {
          "path": "scripts/replay-assistant-decide.py",
          "symbol": "run_replay"
        },
        {
          "path": "listener/src/tg_triage/app_server_quota.py",
          "symbol": "AppServerQuota.admit_repro"
        },
        {
          "path": "listener/src/tg_triage/workflow_model_smoke.py",
          "symbol": "provider_check"
        },
        {
          "path": "listener/src/tg_triage/workflow_model_smoke.py",
          "symbol": "contracts"
        },
        {
          "path": "listener/src/tg_triage/workflow_model_smoke.py",
          "symbol": "vendor_probe"
        },
        {
          "path": "listener/src/tg_triage/workflow_models.py",
          "symbol": "limit_options"
        },
        {
          "path": "listener/src/tg_triage/assistant_extractor.py",
          "symbol": "AssistantExtractor._quota_route"
        },
        {
          "path": "listener/src/tg_triage/vendor_chat.py",
          "symbol": "connect"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_usage_fallback.py",
          "symbol": "HostedImageTests.test_without_image_consent_the_images_go_to_local_ollama_only"
        },
        {
          "path": "listener/tests/test_usage_fallback.py",
          "symbol": "FallbackTests.test_primary_error_runs_the_same_request_on_ollama_and_marks_roles"
        },
        {
          "path": "listener/tests/test_model_judgment.py",
          "symbol": "ThinkingTests.test_the_reasoning_never_reaches_the_logs_the_issue_or_sqlite"
        },
        {
          "path": "listener/tests/test_thinking.py",
          "symbol": "ThinkingTests.test_cloud_invalid_retries_share_budget_and_cannot_fallback_third_attempt"
        },
        {
          "path": "listener/tests/test_thinking.py",
          "symbol": "ThinkingTests.test_deepseek_false_is_explicitly_disabled_on_wire_only_for_deepseek"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_hosted_format_failure_retries_same_bundle_before_local"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_hosted_network_failure_keeps_second_slot_for_local"
        },
        {
          "path": "listener/tests/test_thinking_image_context.py",
          "symbol": "ThinkingImageTests.test_two_hosted_format_failures_stop_without_third_or_local_call"
        },
        {
          "path": "listener/tests/test_thinking_pos_context.py",
          "symbol": "POSContextTests.test_exact_five_pos_messages_use_default_hosted_pipeline_one_bug_first_reply"
        },
        {
          "path": "listener/tests/test_thinking_pos_context.py",
          "symbol": "POSContextTests.test_previous_startup_default_prompt_injection_exhausted_five_message_budget"
        },
        {
          "path": "listener/tests/test_ingress_packing.py",
          "symbol": "IngressPackingTests.test_realistic_three_historical_roots_do_not_starve_new_login"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_fresh_missing_analyze_task_has_required_task_diagnostic_while_legacy_stays_valid"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_new_forbidden_task_has_fixed_field_diagnostic_without_raw_task_prose"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_precise_task_scalar_required_and_type_diagnostics"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_unknown_task_key_and_reasoning_are_never_reflected_in_diagnostics"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_cloud_redacts_complete_source_before_700_character_excerpt_and_repair"
        },
        {
          "path": "listener/tests/test_no_response_contract.py",
          "symbol": "NoResponseContractTests.test_local_source_view_keeps_existing_redaction_policy"
        },
        {
          "path": "listener/tests/test_decision_rules.py",
          "symbol": "DecisionRulesTest.test_prompt_excludes_decisions_and_schema_uses_fields"
        },
        {
          "path": "listener/tests/test_request_budget.py",
          "symbol": "SplitTests.test_whole_batch_that_fits_is_one_call_whatever_the_message_count"
        },
        {
          "path": "listener/tests/test_request_budget.py",
          "symbol": "SplitTests.test_batch_over_budget_is_split_by_bytes_keeping_reply_chains_together"
        },
        {
          "path": "listener/tests/test_request_budget.py",
          "symbol": "SplitTests.test_spent_turn_budget_is_never_reported_as_too_large"
        },
        {
          "path": "listener/tests/test_request_budget.py",
          "symbol": "TurnBudgetTests.test_configure_rules_parts_guards"
        },
        {
          "path": "listener/tests/test_request_budget.py",
          "symbol": "ProviderBudgetTests.test_cloud_timeout_falls_back_to_ollama_with_a_body_rebuilt_at_eight_thousand"
        },
        {
          "path": "listener/tests/test_request_budget.py",
          "symbol": "ProviderBudgetTests.test_ollama_primary_is_still_limited_to_eight_thousand_bytes"
        },
        {
          "path": "listener/tests/test_request_budget.py",
          "symbol": "OverflowIntakeTests.test_single_thirty_thousand_char_message_is_reported_once_to_ops"
        },
        {
          "path": "listener/tests/test_codex_app_relay.py",
          "symbol": "TurnStartTests.test_effort_is_optional_and_only_exact_allowlist_values_pass"
        },
        {
          "path": "listener/tests/test_repro_app_server.py",
          "symbol": "AppServerTurnTests.test_each_case_reads_the_current_choice_and_records_the_resolved_pair"
        },
        {
          "path": "listener/tests/test_code_repro_turn.py",
          "symbol": "ModelTraceIntegrationTests.test_app_server_trace_receives_effort_on_success_and_failure"
        },
        {
          "path": "listener/tests/test_assistant_app_server_modes.py",
          "symbol": "RefusalEndToEndTests.test_a_content_refusal_fails_once_without_repair_breaker_or_other_provider"
        },
        {
          "path": "listener/tests/test_assistant_app_server_modes.py",
          "symbol": "OtherEndToEndTests.test_an_explicit_other_stays_unclassified_infrastructure_and_goes_nowhere_else"
        },
        {
          "path": "listener/tests/test_assistant_app_server_modes.py",
          "symbol": "FactsEndToEndTests.test_images_need_their_own_consent_fit_whole_and_never_fall_back_to_text"
        },
        {
          "path": "listener/tests/test_assistant_app_server_modes.py",
          "symbol": "PriorityClaimTests.test_the_link_s_own_faults_never_hold_code_repro_even_for_24_hours"
        },
        {
          "path": "listener/tests/test_assistant_provider_usage.py",
          "symbol": "ProviderPerCallTests.test_a_run_over_two_links_records_each_calls_own_provider"
        },
        {
          "path": "listener/tests/test_assistant_provider_usage.py",
          "symbol": "UsageRowTests.test_one_decide_row_per_real_call_with_fixed_codes_and_no_effort"
        },
        {
          "path": "listener/tests/test_assistant_provider_usage.py",
          "symbol": "UsageRowTests.test_local_blocks_leave_no_row"
        },
        {
          "path": "listener/tests/test_admin_static.py",
          "symbol": "AdminStaticTests.test_provider_is_shown_before_the_model_in_the_existing_block"
        },
        {
          "path": "listener/tests/test_app_server_smoke_decide.py",
          "symbol": "SmokeDecideTests.test_a_valid_decision_for_the_fictitious_source_passes_and_prints_labels_only"
        },
        {
          "path": "listener/tests/test_assistant_image_admission.py",
          "symbol": "ConsentFollowsTheSourcesTests.test_text_consent_alone_never_sends_the_caption_of_a_case_whose_image_was_lost"
        },
        {
          "path": "listener/tests/test_assistant_image_admission.py",
          "symbol": "ConsentFollowsTheSourcesTests.test_one_of_two_images_missing_is_not_sent_with_the_other"
        },
        {
          "path": "listener/tests/test_assistant_terminal_codes.py",
          "symbol": "AfterARepairTests.test_other_after_a_schema_or_guard_problem_is_infrastructure_and_spends_nothing"
        },
        {
          "path": "listener/tests/test_assistant_terminal_codes.py",
          "symbol": "AfterARepairTests.test_a_refusal_after_a_schema_or_guard_problem_is_one_failed_attempt"
        },
        {
          "path": "listener/tests/test_assistant_q2_atomic.py",
          "symbol": "AtomicTransitionTests.test_running_becomes_waiting_without_a_gap_on_a_first_gate_busy_or_rate_limit"
        },
        {
          "path": "listener/tests/test_assistant_turn_accounting.py",
          "symbol": "FailuresBeforeTheTurnCountForNothing.test_a_failed_thread_start_spends_no_cap_and_leaves_no_row"
        },
        {
          "path": "listener/tests/test_replay_assistant_decide.py",
          "symbol": "CohortTests.test_a_cohort_below_the_sample_floor_fails_the_gate_before_any_provider_call"
        },
        {
          "path": "listener/tests/test_assistant_repair_infra.py",
          "symbol": "InfrastructureAfterARepair.test_only_the_shared_quota_and_the_busy_gate_keep_the_code_repro_priority"
        },
        {
          "path": "listener/tests/test_assistant_repair_infra.py",
          "symbol": "InfrastructureAfterARepair.test_a_transient_after_the_hosts_own_budget_ran_out_keeps_turn_budget_semantics"
        },
        {
          "path": "listener/tests/test_replay_round2.py",
          "symbol": "DeadlinePerBatch.test_a_batch_that_was_never_sent_is_not_a_disagreement_and_not_a_sample"
        },
        {
          "path": "listener/tests/test_replay_round2.py",
          "symbol": "ProvableCohort.test_a_batch_with_earlier_history_is_not_comparable_even_under_matching_rules"
        },
        {
          "path": "listener/tests/test_replay_round2.py",
          "symbol": "ProvableCohort.test_a_diagnostic_run_is_refused_together_with_a_gate_before_anything_is_read_or_sent"
        },
        {
          "path": "listener/tests/test_workflow_models.py",
          "symbol": "WorkflowAdminTests.test_global_decide_requires_topic_reference_facts_before_save"
        },
        {
          "path": "listener/tests/test_workflow_models.py",
          "symbol": "WorkflowAdapterTests.test_probe_child_transmits_only_selected_credential_and_sanitizes_reply"
        },
        {
          "path": "listener/tests/test_vendor_chat.py",
          "symbol": "FallbackTests.test_text_goes_to_the_chosen_provider_when_codex_says_it_has_no_quota"
        },
        {
          "path": "listener/tests/test_vendor_chat.py",
          "symbol": "FallbackTests.test_a_provider_that_cannot_answer_means_waiting_and_never_another_provider"
        },
        {
          "path": "listener/tests/test_vendor_chat.py",
          "symbol": "FallbackTests.test_only_a_missing_quota_opens_this_way"
        },
        {
          "path": "listener/tests/test_vendor_chat.py",
          "symbol": "FallbackTests.test_nothing_leaves_without_consent"
        },
        {
          "path": "listener/tests/test_vendor_chat.py",
          "symbol": "CheckTests.test_a_model_that_guesses_the_pictures_does_not_pass"
        },
        {
          "path": "listener/tests/test_vendor_chat.py",
          "symbol": "UnitTests.test_only_the_bot_and_secretd_may_ask_and_the_answer_reads_no_state"
        }
      ]
    },
    {
      "id": "TG-31",
      "code": [
        {
          "path": "listener/src/tg_triage/issue_format.py",
          "symbol": "sanitize"
        },
        {
          "path": "listener/src/tg_triage/issue_format.py",
          "symbol": "source_links"
        },
        {
          "path": "listener/src/tg_triage/issue_format.py",
          "symbol": "redact_public_ticket_text"
        },
        {
          "path": "listener/src/tg_triage/github_issues.py",
          "symbol": "GitHubIssues.private_creation_destination_verified"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline.private_creation_chat_allowed"
        },
        {
          "path": "listener/src/tg_triage/attachments.py",
          "symbol": "creation_source_evidence_allowed"
        },
        {
          "path": "listener/src/tg_triage/evidence_format.py",
          "symbol": "evidence_contains_secret"
        },
        {
          "path": "listener/src/tg_triage/issue_format.py",
          "symbol": "plain_inline"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "authorize"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "media_allowed"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "verify_bytes"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "url_ok"
        },
        {
          "path": "listener/src/tg_triage/admin_journey.py",
          "symbol": "journey"
        },
        {
          "path": "listener/src/tg_triage/admin_journey.py",
          "symbol": "_candidates"
        },
        {
          "path": "listener/src/tg_triage/admin_journey.py",
          "symbol": "_publication"
        },
        {
          "path": "listener/src/tg_triage/editor_publish.py",
          "symbol": "history_for"
        },
        {
          "path": "listener/src/tg_triage/delivery_github.py",
          "symbol": "GitHub._url"
        },
        {
          "path": "listener/src/tg_triage/nexora_worker.py",
          "symbol": "Worker.reserve"
        },
        {
          "path": "listener/src/tg_triage/nexora_worker.py",
          "symbol": "Worker.write"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_issue_82"
        },
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_trim_deduplicate_cap_and_time_order"
        },
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_validation_and_redaction"
        },
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_phone_email_and_github_source_links"
        },
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_display_order_port_idna_and_backslash"
        },
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_encoding_truncation_and_sanitized_display"
        },
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_all_evidence_sections_and_bug_question"
        },
        {
          "path": "listener/tests/test_source_links.py",
          "symbol": "SourceLinksTests.test_no_url_matches_prechange_golden_for_each_type"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupBoundaryTests.test_comment_transport_targets_fixed_repo_no_retry"
        },
        {
          "path": "listener/tests/test_cases.py",
          "symbol": "AnalysisTests.test_model_text_goes_through_the_sanitizer"
        },
        {
          "path": "listener/tests/test_issue_format.py",
          "symbol": "IssueFormatTests.test_public_repro_redacts_credentials_before_clipping_and_linking"
        },
        {
          "path": "listener/tests/test_issue_format.py",
          "symbol": "IssueFormatTests.test_verified_private_chat_only_disables_redaction_and_clipping_in_quotes"
        },
        {
          "path": "listener/tests/test_issue_format.py",
          "symbol": "IssueFormatTests.test_private_body_guard_falls_back_if_repo_becomes_public"
        },
        {
          "path": "listener/tests/test_github_issues.py",
          "symbol": "GitHubTests.test_private_destination_check_requires_exact_repo_id_and_private_visibility"
        },
        {
          "path": "listener/tests/test_code_repro_mcp_e2e.py",
          "symbol": "CodeReproMcpE2ETests.test_secret_bearing_evidence_keeps_authorized_provenance_guard_closed"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_repository_policy_and_quota"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_preflight_and_editor_changes"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_closed_or_public_comment"
        },
        {
          "path": "listener/tests/test_admin_journey.py",
          "symbol": "AdminJourney.test_editor_receipt_stays_on_its_source_and_revision"
        },
        {
          "path": "listener/tests/test_admin_journey.py",
          "symbol": "AdminJourney.test_supplements_do_not_overwrite_prior_receipts"
        },
        {
          "path": "listener/tests/test_admin_journey.py",
          "symbol": "AdminJourney.test_forged_source_and_missing_history"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "ReceiptProjection.test_editor_without_url_has_no_ticket"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "ReceiptProjection.test_unreadable_file_preserves_proved_ticket_only"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "ReceiptProjection.test_missing_permalink_receipt_stays_unknown"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc54_only_the_approved_frame_is_accepted"
        },
        {
          "path": "listener/tests/test_nexora_delivery_cli.py",
          "symbol": "Preflight.test_no_writes_all_four_rights"
        },
        {
          "path": "listener/tests/test_nexora_delivery_worker.py",
          "symbol": "Worker.test_gates_and_scope"
        }
      ]
    },
    {
      "id": "TG-32",
      "code": [
        {
          "path": "listener/src/tg_triage/store.py",
          "symbol": "Store.reserve_github_call"
        },
        {
          "path": "listener/src/tg_triage/thinking.py",
          "symbol": "decision_turn"
        },
        {
          "path": "listener/src/tg_triage/trace.py",
          "symbol": "Reader"
        },
        {
          "path": "listener/src/tg_triage/autonomy_store.py",
          "symbol": "AutonomyStoreMixin.enable_autonomy"
        },
        {
          "path": "listener/src/tg_triage/trace.py",
          "symbol": "trace"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "run"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "record_decision"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "flush"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "maintain"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "daily_summary"
        },
        {
          "path": "listener/src/tg_triage/__main__.py",
          "symbol": "_load_assistant_pack"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "_Attempt.__init__"
        },
        {
          "path": "listener/src/tg_triage/assistant_tools.py",
          "symbol": "ToolBox.call"
        },
        {
          "path": "listener/src/tg_triage/classification_log.py",
          "symbol": "record_model_call"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_read_database"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_detail"
        },
        {
          "path": "listener/src/tg_triage/collection_log.py",
          "symbol": "persist"
        },
        {
          "path": "listener/src/tg_triage/admin.py",
          "symbol": "_exact_round"
        },
        {
          "path": "listener/src/tg_triage/code_repro_trace.py",
          "symbol": "ReproTrace.open"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_quota_extended_and_comments_not_charged"
        },
        {
          "path": "listener/tests/test_followups.py",
          "symbol": "FollowupTests.test_dry_run_no_external_writes_or_reservations"
        },
        {
          "path": "listener/tests/test_documents.py",
          "symbol": "RejectedDocumentTests.test_hourly_quota_counts_documents_like_images"
        },
        {
          "path": "listener/tests/test_usage_fallback.py",
          "symbol": "RetentionAndConfigTests.test_rows_older_than_90_days_are_pruned_and_the_table_is_additive"
        },
        {
          "path": "listener/tests/test_thinking.py",
          "symbol": "ThinkingTests.test_kill_switch_keeps_legacy_path_without_decision_journal"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_malformed_snapshot_and_nested_metadata_never_leak_or_crash"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_fetched_byte_budget_caps_legacy_large_json_before_accumulating"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_config_topic_memory_strict_boolean_default_false"
        },
        {
          "path": "listener/tests/test_topic_trace.py",
          "symbol": "TopicTraceTests.test_wal_trace_no_logical_writes_and_reports_shared_memory_caveat"
        },
        {
          "path": "listener/tests/test_autonomous.py",
          "symbol": "AutonomousTests.test_clear_request_no_tag_does_not_wait_two_minutes"
        },
        {
          "path": "listener/tests/test_trace_autonomous.py",
          "symbol": "AutonomousTraceTests.test_clarification_reservation_is_traceable_without_question_or_hash"
        },
        {
          "path": "listener/tests/test_classification_log.py",
          "symbol": "ClassificationLogTests.test_pipeline_batch_ab_has_identical_decisions_github_and_state"
        },
        {
          "path": "listener/tests/test_classification_log.py",
          "symbol": "ClassificationLogTests.test_proposal_never_stores_content_or_task_text"
        },
        {
          "path": "listener/tests/test_classification_log.py",
          "symbol": "ClassificationLogTests.test_startup_gate_1001_runs_supported_and_tool_roundtrip"
        },
        {
          "path": "listener/tests/test_classification_log.py",
          "symbol": "ClassificationLogTests.test_defensive_implicit_transaction_preserves_caller_commit_and_rollback"
        },
        {
          "path": "listener/tests/test_classification_log.py",
          "symbol": "ClassificationLogTests.test_defensive_pipeline_batch_preserves_run_after_uncommitted_dml_during_evaluation"
        },
        {
          "path": "listener/tests/test_classification_log.py",
          "symbol": "ClassificationLogTests.test_real_pipeline_early_decisions_are_logged_once_without_model_or_startup_warning"
        },
        {
          "path": "listener/tests/test_classification_log.py",
          "symbol": "ClassificationLogTests.test_shutdown_flushes_safe_queue_and_cannot_raise_or_commit_caller_transaction"
        },
        {
          "path": "listener/tests/test_assistant_pack_runtime.py",
          "symbol": "AssistantPackRuntimeTests.test_startup_logs_pack_fingerprint_and_pipeline_records_it"
        },
        {
          "path": "listener/tests/test_assistant_pack_runtime.py",
          "symbol": "AssistantPackRuntimeTests.test_check_config_contains_pack_fingerprint_and_retention"
        },
        {
          "path": "listener/tests/test_assistant_pack_runtime.py",
          "symbol": "AssistantPackRuntimeTests.test_all_classification_phases_record_pack_version_or_null"
        },
        {
          "path": "listener/tests/test_assistant_tools.py",
          "symbol": "ToolBoxTests.test_prompt_injection_end_to_end_keeps_scope_and_budget"
        },
        {
          "path": "listener/tests/test_admin_capture.py",
          "symbol": "AdminCaptureTests.test_two_tools_and_json_repair_capture_order_and_redaction_in_shadow_and_live"
        },
        {
          "path": "listener/tests/test_admin_capture.py",
          "symbol": "AdminCaptureTests.test_retention_deletes_model_and_tool_rows_of_expired_runs"
        },
        {
          "path": "listener/tests/test_admin_service.py",
          "symbol": "AdminServiceTests.test_auth_login_logout_expiry_and_security_headers"
        },
        {
          "path": "listener/tests/test_admin_service.py",
          "symbol": "AdminServiceTests.test_database_connection_rejects_writes_and_requests_preserve_mtime"
        },
        {
          "path": "listener/tests/test_admin_service.py",
          "symbol": "AdminServiceTests.test_sse_hello_created_updated_and_last_event_id_resume"
        },
        {
          "path": "listener/tests/test_admin_static.py",
          "symbol": "AdminStaticTests.test_files_exist_in_listener_package"
        },
        {
          "path": "listener/tests/test_admin_decide.py",
          "symbol": "AdminDecideTests.test_sixty_round_thread_shows_latest_fifty_and_list_stays_paged"
        },
        {
          "path": "listener/tests/test_admin_service.py",
          "symbol": "AdminServiceTests.test_batch_endpoints_are_authenticated_and_resolve_exact_sources"
        },
        {
          "path": "listener/tests/test_chat_pacing.py",
          "symbol": "WorkerPacingTests.test_admin_batch_status_tracks_live_windows_and_interruption"
        },
        {
          "path": "listener/tests/test_code_repro_turn.py",
          "symbol": "ModelTraceIntegrationTests.test_router_model_calls_use_classification_capture"
        }
      ]
    },
    {
      "id": "TG-33",
      "code": [
        {
          "path": "listener/src/tg_triage/ticket_templates.py",
          "symbol": "load_templates"
        },
        {
          "path": "listener/src/tg_triage/issue_format.py",
          "symbol": "format_issue"
        },
        {
          "path": "listener/src/tg_triage/decision_rules.py",
          "symbol": "RulesSnapshot._validate"
        },
        {
          "path": "listener/src/tg_triage/assistant_pack.py",
          "symbol": "load"
        },
        {
          "path": "listener/src/tg_triage/assistant_pack.py",
          "symbol": "parse"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_template_golden.py",
          "symbol": "TemplateGoldenTests.test_outputs_match_original_renderers"
        },
        {
          "path": "listener/tests/test_ticket_templates.py",
          "symbol": "TicketTemplatesTests.test_check_config_rejects_broken_template"
        },
        {
          "path": "listener/tests/test_ticket_templates.py",
          "symbol": "TicketTemplatesTests.test_bom_crlf_and_values_are_not_reparsed"
        },
        {
          "path": "listener/tests/test_rules_bootstrap.py",
          "symbol": "RulesBootstrapTests.test_draft_rules_block_check_config"
        },
        {
          "path": "listener/tests/test_assistant_pack_runtime.py",
          "symbol": "AssistantPackRuntimeTests.test_missing_pack_uses_invalid_rules_exit_path"
        },
        {
          "path": "listener/tests/test_assistant_pack_runtime.py",
          "symbol": "AssistantPackRuntimeTests.test_tampered_pack_uses_invalid_rules_exit_path"
        },
        {
          "path": "listener/tests/test_assistant_pack_runtime.py",
          "symbol": "AssistantPackRuntimeTests.test_rule_drift_uses_invalid_rules_exit_path"
        },
        {
          "path": "listener/tests/test_assistant_pack_runtime.py",
          "symbol": "AssistantPackRuntimeTests.test_wheel_contains_pack_and_principles_with_valid_record"
        },
        {
          "path": "listener/tests/test_assistant_pack_format.py",
          "symbol": "AssistantPackFormatTests.test_pack_bom_crlf_and_cr_parse_and_load_with_same_fingerprint"
        }
      ]
    },
    {
      "id": "TG-34",
      "code": [
        {
          "path": "listener/src/tg_triage/rules_creation_flow.py",
          "symbol": "park_ready_creation"
        },
        {
          "path": "listener/src/tg_triage/rules_creation_flow.py",
          "symbol": "resume_creation"
        },
        {
          "path": "listener/src/tg_triage/rules_creation_flow.py",
          "symbol": "_record_created_issue"
        },
        {
          "path": "listener/src/tg_triage/rules_creation_flow.py",
          "symbol": "_finish_live_creation"
        },
        {
          "path": "listener/src/tg_triage/rules_creation_store.py",
          "symbol": "switch_posting_to_escalation"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "check_connection_before_recovery"
        },
        {
          "path": "listener/src/tg_triage/rules_pending_store.py",
          "symbol": "RulesPendingStore.save_batch"
        },
        {
          "path": "listener/src/tg_triage/rules_lifecycle.py",
          "symbol": "_create_related_episode_inner"
        },
        {
          "path": "listener/src/tg_triage/code_repro.py",
          "symbol": "ReproWorker._execute"
        },
        {
          "path": "listener/src/tg_triage/code_repro.py",
          "symbol": "ReproWorker._baseline"
        },
        {
          "path": "listener/src/tg_triage/code_repro_knowledge.py",
          "symbol": "load_knowledge"
        },
        {
          "path": "listener/src/tg_triage/code_tools.py",
          "symbol": "pin_targets"
        },
        {
          "path": "listener/src/tg_triage/evidence_format.py",
          "symbol": "render_creation_summary"
        },
        {
          "path": "listener/src/tg_triage/published_evidence.py",
          "symbol": "prove_snapshot"
        },
        {
          "path": "listener/src/tg_triage/code_repro_store.py",
          "symbol": "enqueue_proven_append"
        },
        {
          "path": "listener/src/tg_triage/code_repro_comments.py",
          "symbol": "CommentWorker._reconcile"
        },
        {
          "path": "listener/src/tg_triage/code_repro_comments.py",
          "symbol": "CommentWorker._body"
        },
        {
          "path": "listener/src/tg_triage/code_repro_comments.py",
          "symbol": "CommentWorker._publish"
        },
        {
          "path": "listener/src/tg_triage/code_repro_board.py",
          "symbol": "enqueue_promote"
        },
        {
          "path": "listener/src/tg_triage/code_repro_board.py",
          "symbol": "BoardWorker._reserve"
        },
        {
          "path": "listener/src/tg_triage/code_repro_board.py",
          "symbol": "BoardWorker._readback"
        },
        {
          "path": "listener/src/tg_triage/recent_tickets.py",
          "symbol": "candidates"
        },
        {
          "path": "listener/src/tg_triage/recent_tickets.py",
          "symbol": "upcoming_replay_target"
        },
        {
          "path": "listener/src/tg_triage/rules_intake.py",
          "symbol": "_replay_creation_deferred"
        },
        {
          "path": "listener/src/tg_triage/issue_format.py",
          "symbol": "redact_public_ticket_text"
        },
        {
          "path": "listener/src/tg_triage/github_issues.py",
          "symbol": "GitHubIssues.private_creation_destination_verified"
        },
        {
          "path": "listener/src/tg_triage/pipeline.py",
          "symbol": "Pipeline.private_creation_chat_allowed"
        },
        {
          "path": "listener/src/tg_triage/attachments.py",
          "symbol": "creation_source_evidence_allowed"
        },
        {
          "path": "listener/src/tg_triage/evidence_format.py",
          "symbol": "evidence_contains_secret"
        },
        {
          "path": "scripts/export-published-evidence.py",
          "symbol": "export_published_evidence"
        },
        {
          "path": "scripts/reformat-telegram-issue.py",
          "symbol": "update_existing"
        },
        {
          "path": "listener/src/tg_triage/evidence_format.py",
          "symbol": "render_update_summary"
        },
        {
          "path": "listener/src/tg_triage/published_evidence.py",
          "symbol": "PublishedEvidence.require_summary_for_write"
        },
        {
          "path": "listener/src/tg_triage/code_repro_retrieval.py",
          "symbol": "run_seed"
        },
        {
          "path": "listener/src/tg_triage/workflow_model_smoke.py",
          "symbol": "repro_check"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "runtime_files"
        },
        {
          "path": "listener/src/tg_triage/editor_receipts.py",
          "symbol": "render"
        },
        {
          "path": "listener/src/tg_triage/evidence_v2.py",
          "symbol": "render"
        },
        {
          "path": "listener/src/tg_triage/evidence_v2.py",
          "symbol": "verify"
        },
        {
          "path": "listener/src/tg_triage/evidence_v2.py",
          "symbol": "semantic"
        },
        {
          "path": "listener/src/tg_triage/evidence_v2.py",
          "symbol": "trial"
        },
        {
          "path": "listener/src/tg_triage/code_repro_board.py",
          "symbol": "BoardWorker._next"
        },
        {
          "path": "listener/src/tg_triage/code_repro_board.py",
          "symbol": "BoardWorker._change"
        },
        {
          "path": "listener/src/tg_triage/bug_trial.py",
          "symbol": "BugTrial.prepare"
        },
        {
          "path": "listener/src/tg_triage/bug_trial.py",
          "symbol": "Evidence.publish"
        },
        {
          "path": "listener/src/tg_triage/scenario_drill.py",
          "symbol": "Queue.verified_result"
        },
        {
          "path": "listener/src/tg_triage/admin_journey.py",
          "symbol": "_trial"
        },
        {
          "path": "listener/src/tg_triage/admin_journey.py",
          "symbol": "_trial_wait"
        },
        {
          "path": "listener/src/tg_triage/gd2_toolbox.py",
          "symbol": "load"
        },
        {
          "path": "listener/src/tg_triage/gd2_intake.py",
          "symbol": "verify"
        },
        {
          "path": "listener/src/tg_triage/gd2_cases.py",
          "symbol": "discover"
        },
        {
          "path": "listener/src/tg_triage/gd2_assessment.py",
          "symbol": "assess"
        },
        {
          "path": "listener/src/tg_triage/gd2_cases.py",
          "symbol": "publish"
        },
        {
          "path": "listener/src/tg_triage/gd2_worker.py",
          "symbol": "Gd2Store.start_capture"
        },
        {
          "path": "listener/src/tg_triage/gd2_runbook.py",
          "symbol": "CaptureRun.flush"
        },
        {
          "path": "listener/src/tg_triage/gd2_runbook.py",
          "symbol": "recover"
        },
        {
          "path": "listener/src/tg_triage/gd2_cases.py",
          "symbol": "_loop"
        },
        {
          "path": "listener/src/tg_triage/gd2_session.py",
          "symbol": "LiveBrowser.step"
        },
        {
          "path": "listener/src/tg_triage/gd2_session.py",
          "symbol": "_interactive"
        },
        {
          "path": "listener/src/tg_triage/gd2_session.py",
          "symbol": "_authorize"
        },
        {
          "path": "listener/src/tg_triage/gd2_session.py",
          "symbol": "validate"
        },
        {
          "path": "listener/src/tg_triage/gd2_session.py",
          "symbol": "requested"
        },
        {
          "path": "listener/src/tg_triage/gd2_session.py",
          "symbol": "measure"
        },
        {
          "path": "listener/src/tg_triage/gd2_assessment.py",
          "symbol": "_CaseTools.code_repro"
        },
        {
          "path": "listener/src/tg_triage/rules_creation_flow.py",
          "symbol": "should_park"
        },
        {
          "path": "listener/src/tg_triage/rules_effects.py",
          "symbol": "_finish_append"
        },
        {
          "path": "listener/src/tg_triage/gd2_assessment.py",
          "symbol": "_CaseTools.process_case"
        },
        {
          "path": "listener/src/tg_triage/gd2_assessment.py",
          "symbol": "tool_schemas"
        },
        {
          "path": "listener/src/tg_triage/gd2_assessment.py",
          "symbol": "select_tool"
        },
        {
          "path": "listener/src/tg_triage/gd2_intake.py",
          "symbol": "handoff"
        },
        {
          "path": "listener/src/tg_triage/gd2_intake.py",
          "symbol": "read_ticket"
        },
        {
          "path": "listener/src/tg_triage/gd2_intake.py",
          "symbol": "note_ticket"
        },
        {
          "path": "listener/tools/microbig_review/review.py",
          "symbol": "gd2_result"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_rules_creation_store.py",
          "symbol": "CreationStoreTests.test_unique_topic_batch_and_owned_source"
        },
        {
          "path": "listener/tests/test_rules_creation_store.py",
          "symbol": "CreationStoreTests.test_switch_rejects_issue_proven_intent"
        },
        {
          "path": "listener/tests/test_rules_creation_store.py",
          "symbol": "CreationStoreTests.test_switch_rejects_rest_reserved_only_on_current_source"
        },
        {
          "path": "listener/tests/test_rules_creation_store.py",
          "symbol": "CreationStoreTests.test_switch_rejects_unproven_upload_statuses"
        },
        {
          "path": "listener/tests/test_legacy_preflight.py",
          "symbol": "CodeReproGateTests.test_m1_nullable_intent_columns_in_every_state"
        },
        {
          "path": "listener/tests/test_legacy_preflight.py",
          "symbol": "CodeReproGateTests.test_m1_diagnostic_ledgers_never_block_even_when_invalid"
        },
        {
          "path": "listener/tests/test_code_repro_mcp_e2e.py",
          "symbol": "CodeReproMcpE2ETests.test_telegram_repro_and_terminal_wake_create_exactly_one_proven_ticket"
        },
        {
          "path": "listener/tests/test_code_repro_worker.py",
          "symbol": "WorkerTests.test_supervisor_requeues_one_dead_epoch_then_finishes_second_crash"
        },
        {
          "path": "listener/tests/test_rules_extensions.py",
          "symbol": "ExtensionRulesTests.test_direct_grounded_recurrence_and_latest_episode"
        },
        {
          "path": "listener/tests/test_rules_extensions.py",
          "symbol": "ExtensionRulesTests.test_recurrence_bypasses_code_repro_and_board_when_enabled"
        },
        {
          "path": "listener/tests/test_rules_extensions.py",
          "symbol": "ExtensionRulesTests.test_confirmed_recurrence_creates_verified_related_episode_and_routes_notice_reply"
        },
        {
          "path": "listener/tests/test_code_tools_git.py",
          "symbol": "GitObjectTests.test_pins_older_sha_replacement_dirty_worktree_and_last_good"
        },
        {
          "path": "listener/tests/test_code_tools_git.py",
          "symbol": "GitObjectTests.test_client_seed_is_denied_at_its_exact_path"
        },
        {
          "path": "listener/tests/test_code_repro_knowledge.py",
          "symbol": "ReproKnowledgeTests.test_fallback_pack_must_match_both_exact_bytes_and_authority_sha"
        },
        {
          "path": "listener/tests/test_ticket_templates.py",
          "symbol": "TicketTemplatesTests.test_creation_escalation_notice"
        },
        {
          "path": "listener/tests/test_published_evidence.py",
          "symbol": "CreationCompactionTests.test_full_primary_body_keeps_exact_compact_evidence_receipt"
        },
        {
          "path": "listener/tests/test_published_evidence.py",
          "symbol": "PublishedEvidenceTests.test_materialized_refresh_retains_receipt_and_exact_suffix"
        },
        {
          "path": "listener/tests/test_code_repro_comments.py",
          "symbol": "EvidenceCommentTests.test_append_only_enqueues_against_published_create_and_proven_notice"
        },
        {
          "path": "listener/tests/test_code_repro_comments.py",
          "symbol": "EvidenceCommentTests.test_ambiguous_comment_recovers_by_marker_without_repeating_post"
        },
        {
          "path": "listener/tests/test_code_repro_board.py",
          "symbol": "BoardWorkerTests.test_exact_initial_then_promotion"
        },
        {
          "path": "listener/tests/test_code_repro_board.py",
          "symbol": "BoardWorkerTests.test_lost_promotion_response_converges_without_bot_credit"
        },
        {
          "path": "listener/tests/test_code_repro_board.py",
          "symbol": "BoardWorkerTests.test_human_status_change_after_reservation_prevents_promotion"
        },
        {
          "path": "listener/tests/test_repro_rpc.py",
          "symbol": "ReproRpcTests.test_three_distinct_foreground_admissions_grant_one_nonblocking_rpc"
        },
        {
          "path": "listener/tests/test_code_repro_board.py",
          "symbol": "BoardWorkerTests.test_human_status_after_ack_is_reported_and_never_undone"
        },
        {
          "path": "listener/tests/test_rules_intake_decide.py",
          "symbol": "RealDecideIntakeTests.test_upcoming_append_waits_for_proven_t4_and_replays_once_across_restart"
        },
        {
          "path": "listener/tests/test_assistant_contract.py",
          "symbol": "ContractTests.test_upcoming_target_is_opaque_in_packet_and_audit_but_bound_in_plan"
        },
        {
          "path": "listener/tests/test_rules_pending_store.py",
          "symbol": "RulesPendingStoreTests.test_m8_atomic_upcoming_receipts_and_done_without_legacy_ticket_number"
        },
        {
          "path": "listener/tests/test_github_issues.py",
          "symbol": "GitHubTests.test_private_destination_check_requires_exact_repo_id_and_private_visibility"
        },
        {
          "path": "listener/tests/test_code_repro_mcp_e2e.py",
          "symbol": "CodeReproMcpE2ETests.test_secret_bearing_evidence_keeps_authorized_provenance_guard_closed"
        },
        {
          "path": "listener/tests/test_code_repro_comments.py",
          "symbol": "EvidenceCommentTests.test_reserved_historical_comment_is_read_back_without_rewriting"
        },
        {
          "path": "listener/tests/test_published_evidence.py",
          "symbol": "PublishedEvidenceTests.test_historical_evidence_verifies_but_cannot_be_refreshed"
        },
        {
          "path": "listener/tests/test_code_repro_retrieval.py",
          "symbol": "RetrievalTests.test_same_case_selects_webapp_and_proves_the_same_window"
        },
        {
          "path": "listener/tests/test_admin_static.py",
          "symbol": "AdminStaticTests.test_workflow_model_pair_check_and_save_in_browser"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_t3c_pair_has_no_write_grant"
        },
        {
          "path": "listener/tests/test_editor_receipts.py",
          "symbol": "TestLedger.test_utf8_body_and_evidence"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_evidence_v2_preserves_prior_summary_and_exact_refresh"
        },
        {
          "path": "listener/tests/test_editor_cutover.py",
          "symbol": "Cutover.test_evidence_update_and_budget"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "BoardFence.test_runtime_reservation_after_last_read_blocks_write"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "BoardFence.test_missing_receipt_prevents_claim"
        },
        {
          "path": "listener/tests/test_pre_t5.py",
          "symbol": "BoardFence.test_queued_item_cannot_follow_rebound_destination"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "Proposal.test_waiting_for_gd2"
        }
      ],
      "prompts": [
        "listener/prompts/code-repro.md"
      ]
    },
    {
      "id": "TG-35",
      "code": [
        {
          "path": "listener/src/tg_triage/delivery_flow.py",
          "symbol": "check_text"
        },
        {
          "path": "listener/src/tg_triage/delivery_flow.py",
          "symbol": "needs_description"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._do_approve_send"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._send_auto"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._send"
        },
        {
          "path": "listener/src/tg_triage/delivery_send.py",
          "symbol": "Sender._check_before_network"
        },
        {
          "path": "listener/src/tg_triage/delivery_send.py",
          "symbol": "Sender._claim"
        },
        {
          "path": "listener/src/tg_triage/delivery_send.py",
          "symbol": "Sender._deliver"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._request_live"
        },
        {
          "path": "listener/src/tg_triage/delivery_worker.py",
          "symbol": "Worker._live_result"
        },
        {
          "path": "listener/src/tg_triage/nexora_worker.py",
          "symbol": "Worker.release"
        },
        {
          "path": "listener/src/tg_triage/nexora_worker.py",
          "symbol": "Worker.reply"
        },
        {
          "path": "listener/src/tg_triage/nexora_send.py",
          "symbol": "NexoraSender._blocked"
        }
      ],
      "tests": [
        {
          "path": "listener/tests/test_admin_people.py",
          "symbol": "Delivery.test_both_switches_cannot_merge_but_send_even_after_removal"
        },
        {
          "path": "listener/tests/test_admin_people.py",
          "symbol": "Delivery.test_send_off_waits_for_personal_manual_reply"
        },
        {
          "path": "listener/tests/test_nexora_delivery_send.py",
          "symbol": "Sender.test_switch_off_keeps_a_verified_reply_for_manual_approval"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc39_sends_exactly_once_and_respects_the_send_gate"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc41_default_needs_the_owner"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc42_auto_send_needs_a_description_written_beforehand"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc45_edited_source"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc45_site_changed_before_claim"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc47_unknown_send_not_seen_never_reopens"
        },
        {
          "path": "listener/tests/test_delivery_telegram.py",
          "symbol": "Telegram.test_tc54_only_the_approved_frame_is_accepted"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "Fixing.test_a_page_that_is_not_right_is_left_to_the_owner"
        },
        {
          "path": "listener/tests/test_delivery_loop.py",
          "symbol": "Fixing.test_no_answer_about_the_page"
        },
        {
          "path": "listener/tests/test_nexora_delivery_send.py",
          "symbol": "Sender.test_single_reply_and_duplicate_across_activation"
        },
        {
          "path": "listener/tests/test_nexora_delivery_send.py",
          "symbol": "Sender.test_release_reverted"
        },
        {
          "path": "listener/tests/test_nexora_delivery_send.py",
          "symbol": "Sender.test_source_moved"
        }
      ],
      "prompts": []
    }
  ],
  "runtime_inventory": {
    "deploy/codegraph-sync/check_projection.py": "63c206e29bb050f052d401aff6470a25ba9e18f648283ee720b2942fdc61d87a",
    "deploy/codegraph-sync/tg-triage-code-sync.service.d/90-codegraph.conf": "c262e3c0c8e6604ceefec6cedd0fba4cd661e53e904f48d024c6913902530e70",
    "deploy/codegraph-sync/tg-triage-codegraph-index.service.d/90-codegraph.conf": "10a6e2df8139cd2ee6bf5c3001f75f19f18b60e5bed4c73b72cf4c29dc6e9b2c",
    "deploy/stage_codegraph.py": "e97b42eacaebd0b999f47b47516d717d8c1d4918aad3c875d7dcaaa51fb315d3",
    "deploy/test_stage_codegraph.py": "e59713a8de91072f1c0085b2e33c0c174f7ce3278fb3e2ec96146178952de12e",
    "listener/assistant/assistant-core.json": "e28ede6edc8a4e86f69c279013e5e11684b7916ca130eb85ec59b9c7163f326f",
    "listener/assistant/gd2-qa.md": "c44109aabe6ceb630558af4cd256d359db692862041d24a4a917f4d409d8efaa",
    "listener/assistant/nexora-modules.json": "c1f9b9308e670c18df3b35f979d41a96324412959498747421f30811882cde91",
    "listener/prompts/autonomous.md": "9c1f0738ca44265bce8c601dc04694a064d77f2b4ce8d85dd709d97b4b188b22",
    "listener/prompts/case.md": "2a5f671cd9a9dbfb1316497dc6dfcd07c404a5abd038411bc66b4ccc9e6f190b",
    "listener/prompts/classify.md": "1af9f58ef64737dfe47e480dd47c047d8c682d7c8b0c573d98fb13cfd469d249",
    "listener/prompts/code-repro.md": "a166439e9dc04cd946937e2ef1697de6521cf41184be6f582d663601ed99d402",
    "listener/prompts/followup.md": "136e9d24a0df2a50f7161db9176cb1fcf2e7d568973112548a799ff6697e40e3",
    "listener/prompts/thinking-topics.md": "f3295f8cdf8d3707d8844ffe61c2eeca0efc1763a0f9879c86b375c1a8b15a58",
    "listener/prompts/topics.md": "99dca8ee4272cca18bb283d489b709542661694639aad6ec720d63c7a2b47dc8",
    "listener/pyproject.toml": "4f90accea359a9e13ff4cc11539042925635192699d61f8bfc451fe1c034ced6",
    "listener/src/tg_triage/__init__.py": "a0d704101dd43989f394a4c0ca7d54624c9e13eec981f932e47b3b0106cff595",
    "listener/src/tg_triage/__main__.py": "a40de8385882463cb4231ade8a12198317edf62c3caf141ba51aa9ac918a6d91",
    "listener/src/tg_triage/admin.py": "36acfc13c19134343f6a5be1ebfec2caec622e90bce69437661c2d57c9e5b82d",
    "listener/src/tg_triage/admin_journey.py": "d6b60bb241a86abe8b315caa0e8a99bb0df04f1b62556a06c50977f71344784c",
    "listener/src/tg_triage/admin_people.py": "9224af76756418b9f4a7bcf5e2fc43b30fa984a9bdf92b6933ced93e2739d07e",
    "listener/src/tg_triage/admin_sources.py": "c10f182364f88dbd0f62cb5d090cc94e2be01948772ef33d86bad28d88a1ee5b",
    "listener/src/tg_triage/admin_static/app.css": "682f78fb0413e2a6031fd9b37af27f8ba72c86af55e273deda6b76812360ed26",
    "listener/src/tg_triage/admin_static/app.js": "2716381fed65b8afb10fd03ca0d4fb8d8fc91afedf926ce3600058dcf8a1e86c",
    "listener/src/tg_triage/admin_static/index.html": "4e756f527d608e278b6110dfba73e5e524d6b9b053a288d70307902fef1403b6",
    "listener/src/tg_triage/analysis_choices.py": "596f09a18aef815a1ec8e8a8af79535d55a32ddbe9bd6bffea3b0cbde0aadda1",
    "listener/src/tg_triage/analysis_task.py": "f91cf1e28732c6a585eca133000065bb9c21fecb50354046ea02c791ed3def3c",
    "listener/src/tg_triage/app_server_quota.py": "2554f71e892df1d68bf7696fcdc78b7ce1072f5291ac810bc46fa6fbeebd7e51",
    "listener/src/tg_triage/assistant.py": "a0b11693f33a2344b0ab257e3759b31c1a7819e1b9cd441abe6657f0203f9f7a",
    "listener/src/tg_triage/assistant_app_server.py": "9fef3ff819c2aae7fb8511075b28a543265906957e38b82c6611fab79daaff9f",
    "listener/src/tg_triage/assistant_contract.py": "b729a8b97f58821d46f97eea161625094e990923f6eda86952583d21b6d70ec5",
    "listener/src/tg_triage/assistant_core.py": "a912c5a63c4f5b3e45afd0e9e3379241d2731b3778470c9e4db99858b4684969",
    "listener/src/tg_triage/assistant_errors.py": "3e0f18bc83d6136cf3ec9700fbfd1ac56854b72577c41317c19929e97d6eefd3",
    "listener/src/tg_triage/assistant_extractor.py": "961efcd1b752a4d750124884781bcc4ea4c0c2a6f4cfd1cb1e3f3dc23ac3362c",
    "listener/src/tg_triage/assistant_github.py": "9f1e25a83d12229360d6cd5e8f6c7ad50d8647df83367dc21416de7a9972ec35",
    "listener/src/tg_triage/assistant_local.py": "22f26dd82957fac5caa664138ea8d8ad137e0ec5d7f953321b63c0e28cb285ca",
    "listener/src/tg_triage/assistant_loop.py": "8225f43afb9213cf9bf330d3cea56dc14b11478424acd29ddb77b2e70a213f1e",
    "listener/src/tg_triage/assistant_pack.py": "8e3267b3ced47e676312666d95ac4059c17a3664b29a8f8e5ade66cfbe43ea67",
    "listener/src/tg_triage/assistant_tools.py": "39694cc7aa3d53db9ef1209dc26928fc4084c1bb23338f2336f63425593001b5",
    "listener/src/tg_triage/attachments.py": "403d31a0b25963aa35f49ff193344f4f370b392ad717d8587156025e0899770c",
    "listener/src/tg_triage/autonomous.py": "7688848460e8ae91e3ce26caaf084fe6409584bf285009b8e753cdfea46832c3",
    "listener/src/tg_triage/autonomy_store.py": "acf6d7b783a13808b3a5db9b1743815b3bb8f18827b0da7eb96cc414fc3e937b",
    "listener/src/tg_triage/bug_actor.py": "cf42b8a65906152c0bab731a3ae779f2f54a03b0974450d5a288ea86419f942c",
    "listener/src/tg_triage/bug_live.py": "7a9194a3729c95698e4683fda01637bcf979504a971d8ce9ec56d5d57dc84c63",
    "listener/src/tg_triage/bug_planner.py": "bae139c60a2ef90e14ee416bc949fbc95fa143f7ed636cdb9ba134ac4232f37f",
    "listener/src/tg_triage/bug_trial.py": "83f446524d1a2faa897f5768df8ff767f8ab2e506f0a405d5e6debb4e6dbef71",
    "listener/src/tg_triage/bug_vault.py": "da968081893e1bde25c6d12283fce16139b7d10bf2b843653f091d399db8c90f",
    "listener/src/tg_triage/classification_log.py": "26047328c49fc8d5864f8cf0802345e5ff5909927d92dd0fb626ee7988ab01d4",
    "listener/src/tg_triage/classifier.py": "9551c55253041bf6bc66310262542bf183381e5b2ad2043c6b77f54f6201d5bc",
    "listener/src/tg_triage/code_catalog.py": "a7ca0b355fd5817167e061203e7f9ec61374d419fb2342ac5acf316a4059a63c",
    "listener/src/tg_triage/code_redact.py": "9a4d15391775aa3b5fd3745f37f39850c60b2befc529c7305f6ea13690bc8f8c",
    "listener/src/tg_triage/code_repro.py": "6f613bf78ad1d11aba0be094af562f726eeede956c26f2b9d2eaf2274107ad56",
    "listener/src/tg_triage/code_repro_board.py": "5412a60f37cfe653817adb9c949af448c389c4eec8a9b636dda97e67277811eb",
    "listener/src/tg_triage/code_repro_comments.py": "58cc7b6822965f87d6c8dde1982e2738864751f27bb703950b3d19e7b7bbb773",
    "listener/src/tg_triage/code_repro_knowledge.py": "19cdd64ab06b4a6bf8b3b83d8294a45b4bcf0108d7e6e509be83bcc1eee04d42",
    "listener/src/tg_triage/code_repro_retrieval.py": "8efafb4f707f57e5bfe70833c2b118f2f8ccd5c844a71fb91d21711fbb86ce69",
    "listener/src/tg_triage/code_repro_store.py": "ca9f928404b2d5eb40efa866c56b27ea9a845f7b41ff594f42ec655e210bc003",
    "listener/src/tg_triage/code_repro_trace.py": "6da8a3ea8cc533886c7ac6993b0d3d8147550c175174b7359cc3ba7908756371",
    "listener/src/tg_triage/code_repro_turn.py": "a95c67bf8b33842e1a7f5976be0fc6c8ebdf8b32b877c2c42431cb5c791ff6d9",
    "listener/src/tg_triage/code_repro_worker_context.py": "3bfad032b92440a1387f3b39174939b88a6a050d9dadc7c8fbcafee65909d83c",
    "listener/src/tg_triage/code_sync_service.py": "893d7838a0a5a6cf676363d29b4c0b74375c43fc5a614d17ddcd7fc3afa4bf1c",
    "listener/src/tg_triage/code_sync_status.py": "d084ac66fbb7f17a5d0dbb84fb1d496cbfde27325002f7a38476a460d0812f70",
    "listener/src/tg_triage/code_tools.py": "7688ac18133433347030fe018521d997adf7feb530547df9b8cb1d5e809f907f",
    "listener/src/tg_triage/codegraph_indexer.py": "f6be8521ce9a26ee99d9150e1245975a3bee05cfe5ce0a106fc0da862bbdfd68",
    "listener/src/tg_triage/codex_accounts.py": "296784c51bba96e68169777af740bebc1818c3a9b7f4ca1c400e58ead70dc2b1",
    "listener/src/tg_triage/codex_app_relay.py": "2d9f2019b0bdb4b370d4c2d8f83a35f1d772cf5b6134b2141832a930def22c63",
    "listener/src/tg_triage/codex_app_server.py": "792db114b3d42e6c33cfc24819c8dd9def5cea10bf47d4ee9bf531396a8c1e3b",
    "listener/src/tg_triage/codex_auth.py": "aa202f77bcac368b4ef7d8168a3a1af03d8017e2500103d95745b830383c5630",
    "listener/src/tg_triage/codex_model.py": "84ae1d1b3f9a86c23fa7083cf7b5771567546a14f6b27f2a19604be6328fd90c",
    "listener/src/tg_triage/codex_model_smoke.py": "c9f05e9655ef740d14418ba6c8925362177f2f372bfd0561df574c2d4b5239fb",
    "listener/src/tg_triage/codex_quota.py": "b5511fe31a10193611f891ab117ba696d2a4faf5871f2ec6f44a26f7e6b4c5d7",
    "listener/src/tg_triage/collection_log.py": "b83ae339a193e7401e65932c3aa18b290a167d403fa925b8e4410fe467385b3c",
    "listener/src/tg_triage/config.py": "7a461d76d0517f058e2b4c1e6457c9173a16d98d502102437ea781f65738eabb",
    "listener/src/tg_triage/decision_rules.py": "f132ebba7da5fbc9455ba961c72e95938601549345480db8e2b880cc86e26b45",
    "listener/src/tg_triage/delivery_admin.py": "3db6e8837ee129e22bead6e1ba433d4a1e2ec2bc5ca6634c21158031a049ab84",
    "listener/src/tg_triage/delivery_cli.py": "7620c5dc5209732416e17947f15bc625b70337d5703d2037cbe531d5b7f0805a",
    "listener/src/tg_triage/delivery_files.py": "b6b4405d4f09cbb41f3b1c9f3d12e2ab5b51f92bc4404f702134c0ecd57e5478",
    "listener/src/tg_triage/delivery_flow.py": "b657f601ae2e49cf4254b53c4119884f8b29b6e19ea254511f9e3873bfe14c92",
    "listener/src/tg_triage/delivery_gate.py": "c81a68440ce560de0dd7ca05b63c9a6806c9c950ef7ea980a9c38eb76fd22233",
    "listener/src/tg_triage/delivery_github.py": "2369320906f5727f67ef064d4985ea59e53f6aeabbc816907befaa9c3aeda1cb",
    "listener/src/tg_triage/delivery_intake.py": "84debebd9d250efdcb9724438ede7ab8d2a9525c5e87573e5a8229ace465ea5d",
    "listener/src/tg_triage/delivery_people.py": "af012d67b71e7b097e141d449976c8bc0300f0caab9d1f924ba9098f8bcb00c6",
    "listener/src/tg_triage/delivery_profiles.py": "859fc164c8030aab4cd0dd77a82baffd2d92da22b29ea05ade453f310b9c926c",
    "listener/src/tg_triage/delivery_send.py": "148fc9def48d81cc3a5cfb2f4876e82ab00d412cf9ccf6ada919d6b37344f769",
    "listener/src/tg_triage/delivery_store.py": "c1fdb6ac53f9e8213d4be9fe287911c3904da8c72ccee1514a39fe5883100b5b",
    "listener/src/tg_triage/delivery_worker.py": "9942d7fc2d412c57f29c00d001ec0053f6bdeb6ab61b41d1c2136466fae924ed",
    "listener/src/tg_triage/document_processing.py": "c2ee264bacb8145116156305cfafef22472ec72f0ad9a4bbb309153c76599abe",
    "listener/src/tg_triage/document_reader.py": "e24ccde2c8402ff6e62292f0eb0241a9baa3df3b2a4dffef0f465d253eecd3c8",
    "listener/src/tg_triage/editor_live.py": "8a2835720b514ae6ddc722a0fbcc2e1af196461253178fb0273e45c59cf07fd6",
    "listener/src/tg_triage/editor_publish.py": "65379b1d526867ec30e9408f66d1520b7a90ebcd8559fc17f9c39dab8281b9ac",
    "listener/src/tg_triage/editor_receipts.py": "32bea4b916f26e06bd844112f8b954f948d397dbf99bb2e973df12798d45d55e",
    "listener/src/tg_triage/editor_supervisor.py": "c0246485ab1fb348304a292d9c0a2c52ef0cda5f626ec2dcee4dec45476dbf43",
    "listener/src/tg_triage/editor_unit.py": "514dfc048a26029e5c5454b4b506032f171e0329e93c05a2d89a386261d721b1",
    "listener/src/tg_triage/evidence_format.py": "db0f1282ea92743e34ec496a56db06f824afb7f17ce2cf8745dfb732ecc91efb",
    "listener/src/tg_triage/evidence_v2.py": "4bc4a169a1556ee00c2bb2d2369c947d8eea3a6116b1777a78f27580bc0141fa",
    "listener/src/tg_triage/followup_model.py": "898ae428bc0e5101550665853ed66dbfa0a8324fcc2ba4df18f4ab33d513d934",
    "listener/src/tg_triage/followup_store.py": "697e5ec5b0d3c0609aae063758fc2c89b84682ed73dbe6b4690a5ac68d8a3602",
    "listener/src/tg_triage/followups.py": "87478cc2c8d5e226dc560c065f278284755dc89efe2bc3468ed1eab3dff92fe2",
    "listener/src/tg_triage/gd2_assessment.py": "c12f9bb1ada54ffb3239c9240405d3456f4ff1df46819f61909cf0525c88f754",
    "listener/src/tg_triage/gd2_assets.sha256": "f9c47ffbacd333708ebf007e83906dfb6f17eb411b8e7fc2ab282d2cf7ceb5a3",
    "listener/src/tg_triage/gd2_cases.py": "3b1ae2d840ff726b2c96633efbfd546d56d73e050ff5bb6dab153dcc01572e32",
    "listener/src/tg_triage/gd2_intake.py": "e5c344c345a893e8d63cd7668479dfbe949cc2e8c88862816a50954dc55dec0d",
    "listener/src/tg_triage/gd2_publish.py": "b764c4ae0afaed58e08bb802494e6c0ae1eabe75260930c88722df286e57a0e4",
    "listener/src/tg_triage/gd2_runbook.py": "a6048cedeb94fdad1377c81dbbdb23845b3f5c4088f51fd8306aa63c5825e08d",
    "listener/src/tg_triage/gd2_scenario.py": "f2489f3cfacc2d9c7191b120df699e870be845da9ad0eae086daf2bcb955e38f",
    "listener/src/tg_triage/gd2_section.py": "e68035c7c2cdb1fcefb7552db5198f66caa2213300e44243989ebd91c5bd6d79",
    "listener/src/tg_triage/gd2_session.py": "d281fc1cbaac9a26f8aa458e92a0cbb778e551ff8e7ac02f360bcf4941d9cf96",
    "listener/src/tg_triage/gd2_toolbox.py": "7d137f234096ad9325b9d1da2163c9aff8c21edd3475d18e344acc62972ca65a",
    "listener/src/tg_triage/gd2_transport.py": "11c128aac97ff372fc0292c62004dd76939c19c0f0a39a58ea7bb87ad28b66fe",
    "listener/src/tg_triage/gd2_webapp.py": "4ee6a219dd4a6811d803a2d2c7f8e957a627c9ee9deee25c6d48d24208499686",
    "listener/src/tg_triage/gd2_worker.py": "448f79d992410d2b494b484c5a2e514774733a49d8387fcf222a412500e7bf38",
    "listener/src/tg_triage/github_issues.py": "82a72707d380eb21c8ee4267a519fad9224d8128a4378a83f0f98d89444a5798",
    "listener/src/tg_triage/github_projects.py": "6564bca8c6e2647461936595181a6352ef6583ef2e07a0f40faba1f2a9717e3b",
    "listener/src/tg_triage/group_notices.py": "b5a47d444c7a7fcd640c5680cd17af4b20888791e81ca6edcf8a730cdd8495bb",
    "listener/src/tg_triage/ingress_diagnostics.py": "f61db228b7b23e4357c47ec38b3fc915cfa0e9ec2a1eec26071abd897bb4f82a",
    "listener/src/tg_triage/ingress_model.py": "489f3005ecd639f30cef3cb2acb3edc732b08f63921384eab408ed687fb59c96",
    "listener/src/tg_triage/issue_format.py": "595a3d6b69153d78c5437600832e6196dd86986b7e5c912d4af5b9c59c77e5b4",
    "listener/src/tg_triage/legacy_preflight.py": "69223cb9c84b1e43594cfb5032f3a57ef379953534ae33f054f3feed2ff67b99",
    "listener/src/tg_triage/legacy_reconciliation.py": "e7eb60f2790be98f676d363431e70a4db8bf83924de86b89384fa7efb0fa7f89",
    "listener/src/tg_triage/lifecycle.py": "0c06d3a4360364b28a1be851bc7ff88080293486c3a7d6d8e276286eede84155",
    "listener/src/tg_triage/main_github.py": "348425ab0e115db254ea6d09dcb57a4240eeeee23ecf3c16c9f200844a66bc0a",
    "listener/src/tg_triage/main_project.py": "29302e152e8d0a620d65115afe86a567507da70310cf04af3f270fc1a737c7d6",
    "listener/src/tg_triage/main_rotation.py": "ea9d9de7fa9ebff8462bb9cd42369442ce59b47bb8bd6dff6694bb1a74e75065",
    "listener/src/tg_triage/main_routes.py": "390991d8cced9e65ccc7ef5f87f3d9338c15bc18ce7398fb9e114e49ca259d6d",
    "listener/src/tg_triage/manual_commands.py": "d808362bd8651f2a14a32a5448b338ec9fd8d8b81fda5adb7df261988933d883",
    "listener/src/tg_triage/manual_handoff.py": "43913a7f362cff069ee61b0af1647c07371fdc8db5a43055140f0202e7cac4bb",
    "listener/src/tg_triage/manual_tickets.py": "fe9345bdeac13ff605ba7f5bd03039908c56655ba50534a2986f6ac212aa21d5",
    "listener/src/tg_triage/microbig_models.py": "b6ba7ba425d9b06a34972a5b28319c8b499848e8a02096ee67c4f5f4874c5617",
    "listener/src/tg_triage/model_prices.py": "0e36b51a07d3cb4ddeaaee2fb38c82d96acc4ed225b38224e58718a496c9c3c1",
    "listener/src/tg_triage/models.py": "4f5eccde0c4b989e7ae8fac637a3a1ee29c38b523c6b289c32a592b6dd672f79",
    "listener/src/tg_triage/nexora_cli.py": "1602d42790e5c9abe20c92567ce88baf100bbe33d3e2ed02607820008f827717",
    "listener/src/tg_triage/nexora_flow.py": "197c5fb8e92dc3546c041ae06b279bbe3536b3c86e1aa8e36b5b592a2fbb15b1",
    "listener/src/tg_triage/nexora_git.py": "8ca95de17d04d27f6701532d834c7000904f17d41b92cb2f2abedb7db2e1ae3c",
    "listener/src/tg_triage/nexora_intake.py": "cbb334a231b0960c42b9fe4eef4f7dfded402ac42f63e453cb0769b3f748761e",
    "listener/src/tg_triage/nexora_proof.py": "da0315c4800c88efe745b3ef47c74d28602fcf1a3aa4e8cb2b580a96a4e7d66d",
    "listener/src/tg_triage/nexora_send.py": "613f6c5520adf2b777a421a33e7a8c05157bb9493c760f7582812c3304fb3224",
    "listener/src/tg_triage/nexora_store.py": "7894a990af3f41bbfca83ab68619f724cde18b1be9e7f07dfc58ae01ddaef55c",
    "listener/src/tg_triage/nexora_worker.py": "a85a9d06202632f67e4349e829110a6f11a3395f9e6e429b26c19348623e99c4",
    "listener/src/tg_triage/offline_snapshot.py": "07589cfcb814048842bce602aeb5d1bd5e48705bd8ad1bafa0c79fb653b2909e",
    "listener/src/tg_triage/pacing.py": "148d4c11cf025a4714a5bd5f3eaf0910f08eecdabe1398758ae87fb378811d01",
    "listener/src/tg_triage/pipeline.py": "40ba178698e18d0ce45f877d8ccb2cc2e11310f9ff7ddee4195fb9374f0dd285",
    "listener/src/tg_triage/price_admin.py": "9eedc7efb4105cfbc17ecfd2ce40d368724457969c4506c0cb842a337b5a1c02",
    "listener/src/tg_triage/price_settings.py": "800b2a585380e513507ea54399fe5bb1c74dfb6f1575780f444bdb134ef94fb6",
    "listener/src/tg_triage/price_store.py": "814573ee83501ccc31237f1dafca0b34310fd326e5428ed5df44b84a38873f37",
    "listener/src/tg_triage/pricing_catalog.py": "86bf2e564ca8a34f28b8da0bfaf20de5b952d0a0f31f327acc5bcc8b6ee56463",
    "listener/src/tg_triage/project_ipc.py": "313b8bafbc211be9ee574c3a98d0581abe0280e6e7e3f62bac44a5911936dd4a",
    "listener/src/tg_triage/project_router.py": "f6093a34b68424b8dddcab67b4f64708f36ccd3ad56f117e1cba8d3e5e28507b",
    "listener/src/tg_triage/project_worker.py": "14699cfe7b4733e60e6b8834ba393f0b17905ee4580b7d3b0ab7f76d5b95f844",
    "listener/src/tg_triage/projects.py": "d465b3fbee63bfc17ee18377a36675e97f221f24fe1ac26dbe42333d3b400e99",
    "listener/src/tg_triage/provider.py": "9e019d81ed79efc09d7206771ed56559a10f2d4b4b91c5a99ac4b470ca6f0f57",
    "listener/src/tg_triage/published_evidence.py": "a2ddddddf708b18cc6540598e9f8ec868d643505382a52c91b4e09669a170e9c",
    "listener/src/tg_triage/reactions.py": "eb5e1f13db0127412239cdc0275bc4ffbc90f287eb87c060124328a0dcc53e71",
    "listener/src/tg_triage/recent_tickets.py": "471f009d3e2050951470a254e1b14c4b9c5455b5888b95e596064d2da41a07cf",
    "listener/src/tg_triage/repro_app_server.py": "5e37e4165ba9beb699d09d9d73c77424e21362cc89e7005b915af5feae95a6f9",
    "listener/src/tg_triage/repro_rpc.py": "68120cbed407cd0d6726aaaccace7a393658932a4f118f43d298729294243aac",
    "listener/src/tg_triage/router_transport.py": "bef5e69bfbb6d0ae0e7830fffeceae767e965712c4833ef3e8af0515cb71d350",
    "listener/src/tg_triage/rules.py": "93778eef5df2abe88ae4424179ec509595cd6dcf14d5d94ddb70d5852454bccd",
    "listener/src/tg_triage/rules_analysis.py": "44b62188e7de8ab59556cae061d63b99e6a9ea8ca6c1259cdac2b864fd19e4e7",
    "listener/src/tg_triage/rules_batch.py": "597d3e4e5e50d5fdf1fd76b2436dcfe854f42215d42383ec3f455412d1d661a4",
    "listener/src/tg_triage/rules_creation_flow.py": "a75e613f5b23e0eb5f0d73b011710b94cb20508fd3aaf42d0ed548fad124a826",
    "listener/src/tg_triage/rules_creation_store.py": "a6357c3514b2d192285164e6409e4b23c04d7d28e20e060701af0aa88bcae7c1",
    "listener/src/tg_triage/rules_effects.py": "b6d8b94bbd7930fbd153db76b3008064e81dbdb83569eafc12057cc0037ff821",
    "listener/src/tg_triage/rules_evaluation.py": "d858eb4d6efc4912cddc9a34b597ae8d94f5e467bdc15b028d91044a61cc2065",
    "listener/src/tg_triage/rules_extensions.py": "a8c0753ad5b1fe54cc38694d9d5f831e95bf0c7e2281078f7252e278de955c91",
    "listener/src/tg_triage/rules_extraction.py": "f0d374c6e2f95da2e046a2adb2b90d749e4adb480ccceb288b26087657b2d419",
    "listener/src/tg_triage/rules_intake.py": "b73971b538cf5c11941fadf7927a4114f112af10e0a3cda1366119c216af46c7",
    "listener/src/tg_triage/rules_lifecycle.py": "2384379226919922a1f2bfb8a56ae55d5c8b42770bdde6c9f4f87f93e474ea64",
    "listener/src/tg_triage/rules_ops.py": "6e874dccf832be8a5d0f67d7156b021d8c5c482e0b9500ee7a99f2b45e02dfb9",
    "listener/src/tg_triage/rules_parent_pull.py": "60db6bfe7c24763bdb0129acdf233f4b2a0d9dbddb283c78f3f3c49682250cce",
    "listener/src/tg_triage/rules_pending_store.py": "413c80b73a2cac5967055a98605d4650cc0cb4b4a5d5c86b0eda7bffefae8c01",
    "listener/src/tg_triage/rules_replies.py": "e8463417836603b33807743f52d89f66ff690bb8521b2d0d0534fd778da4e63e",
    "listener/src/tg_triage/runtime.py": "c1e922a4246c2fffbce4c5634a7695a471c74f86aa860ca074b7fefb7f18f649",
    "listener/src/tg_triage/runtime_evidence.py": "faf697aeba88c48f5c5e665959ee35b0d9d9fd8b314067b3337aadf9f4258d9f",
    "listener/src/tg_triage/runtime_handoff.py": "26d5a32a2145f273069e18a045a87b9c2851964de02df9d9dffda4e6d6a8f91d",
    "listener/src/tg_triage/runtime_pos.py": "3ae25f0699695623469d5609defd4b0579ce84fb4c06b42e8c7417d7cab6c06c",
    "listener/src/tg_triage/runtime_scenarios.py": "56fd8008670ee207d69c2b6825955037553886d62a40f0022cbe91e86cde89d5",
    "listener/src/tg_triage/runtime_scope.py": "7b7bd679ba92a57e34e5f0de01b8023f353e2c893f2574826799f5bf72b7f183",
    "listener/src/tg_triage/scenario_drill.py": "b3de9021823b0d1e1f2312eb0ccc00c5d1b5289b0acab1f0999ff59a62ef3f58",
    "listener/src/tg_triage/scenario_enrichment.py": "455c196730adfcb4e04f9361187223c1a1e8eb9e5fffb150e5e034c857637570",
    "listener/src/tg_triage/scenario_plans.py": "d033ad8ebaf8e3b2738e761830e07570d600e8dc7c363a739034bbf654845024",
    "listener/src/tg_triage/secret_ipc.py": "c82cc4517c3f4b101d646faeda2a50db702813320f80ee775107189002f08792",
    "listener/src/tg_triage/secret_notices.py": "fd729f9bf079836ac86ee128d0924701cc539577a2afee0943b6dc7ac93e7e6d",
    "listener/src/tg_triage/secret_rotation.py": "86a0012733a78bafd2d298990c04a7b3fe9a1af7a90cf7538f0900c871a0d131",
    "listener/src/tg_triage/secret_verify.py": "a930be942d2253674133f764f947d231dcdd0a4188e150eafda92e0d9e917b5c",
    "listener/src/tg_triage/secretd.py": "a4c964ee4fa86816ead1fbe3989fb79c91955610d86e5dfade034a6093c2402d",
    "listener/src/tg_triage/secrets_store.py": "07e056cd674d4e3cb32578fc0afb901e2dd5aaf552f61595dba5f576ffc588c0",
    "listener/src/tg_triage/store.py": "ce9a228232a30262c6af3351ee2cad35dfa0112e973d11173162ee7280de1547",
    "listener/src/tg_triage/telegram_io.py": "e4ba0bc81ac91f1f3390f81680df1e705efdbe01caca33a19d0253a279ac89f4",
    "listener/src/tg_triage/thinking.py": "2b6b77fc94412144a68f7410b9ff594818d34dc0d6f3720ae93dede7970aa418",
    "listener/src/tg_triage/thinking_transport.py": "265710b6c25984f992b020ff25db4c5208f9829fb21f126ed27f650607f1ef98",
    "listener/src/tg_triage/ticket_status.py": "6ca9ee02dcfd523df6e778247e4ed1bdac82ccc9233c9aacf0dad7cdcfe2d4bb",
    "listener/src/tg_triage/ticket_templates.py": "ae0c5fe70281bbc1a7397a9aeb85b787b4aef3bf87d47538adc4de8bfdbe519a",
    "listener/src/tg_triage/topic_store.py": "495bd90150783df45463d86a66dd32927e69fec001f7406808f8496f2466f672",
    "listener/src/tg_triage/trace.py": "3b4c55d7664a8024359c3a35113841c7af76e7770a1823dfe3843d3ea01d2ba0",
    "listener/src/tg_triage/usage.py": "50acbdb041162d6b7d9150e84efdcfc383649a57742bef736c742a514bf2071f",
    "listener/src/tg_triage/vendor_chat.py": "0fb414d13d8c4b9826028ff9981945b6eb1d3e4f3d6f08df28dbc9ce16b1e7bf",
    "listener/src/tg_triage/vendor_connect.py": "40bbcc8a3f55f1b12965125c1cabc81f73abcf94a80b374c45c69d3486411eb0",
    "listener/src/tg_triage/vendor_quota.py": "e407bd51792946f891186cf108899df14370599cb73f7ad6ceaed62219dedf56",
    "listener/src/tg_triage/workflow_model_smoke.py": "ee90463e16a0017ae60d3e8c9ce617a9e2cbc649f84720121ecc57d3e08de57b",
    "listener/src/tg_triage/workflow_models.py": "484e9a8cd1c76764cb988e308bf336c25c66122100117c34290a708aa0b65eb3",
    "listener/templates/delivery/replies.md": "266a6c333e51f1f27aca32eec17f878bd4f3235777e959ed949ccddf08fd0925",
    "listener/templates/github-ticket/_common.md": "14be08601a1ef8cb0dce40bab5e54e317376cbbe56c8c9d41c1bc8d57e8e9716",
    "listener/templates/github-ticket/bug.md": "d517980a99b5ecfacf8de9e14d444f728b279d8841f699b767562f2579c2113c",
    "listener/templates/github-ticket/comments.md": "3a358d5d6ee36d1bcc810fadb03208c2f9cffbd9a672ccdb5348761fa43f8a27",
    "listener/templates/github-ticket/evidence-update.md": "1752b33d356c7b9fcdd0a1594d1b52acccde1d41a91bbdfb26da627d3d85b630",
    "listener/templates/github-ticket/evidence.md": "603d560ee3fbc75aa48eee73689c74301e477a66aaa1e09e7570a4985e97be18",
    "listener/templates/github-ticket/feedback.md": "97082da5b8503b743d2b3df18502498c05a65d9975621eef2dad812e67565dbc",
    "listener/templates/github-ticket/group-replies.md": "0b718254dac2cc1db05cf169f562c7474c6c0222aa6c23f67f733f7674f86d5b",
    "listener/templates/github-ticket/needs-human.md": "e128286f7416d26b0217680d1b9ee2d0e528b513998f0409ed6aa02e61897c26",
    "listener/templates/github-ticket/task.md": "c141ad2e985e28a85944e67ecec7b19746ae8b75ffcedfa1cf53217e5e4db056",
    "listener/tests/fixtures/github_projects_schema.json": "cffb8201874afbe5107f3e7b65f39ff486727ffd44eca9e786162c43cd698497",
    "listener/tests/test_admin_decide.py": "b4d55680aa0dbd85ef48632da26d84b217512b77bf3f6131fb0de180e665d1c1",
    "listener/tests/test_admin_service.py": "9ed659e0b09b54604df84288df92a391d0080e098e69f3ee749342c3edddf92e",
    "listener/tests/test_admin_static.py": "458a0805fd65d1ee0bc0b23dfadfda570847285c3f40026d0406bd4a80d2e2e9",
    "listener/tests/test_assistant_contract.py": "1a720d5f9bb79218d67d3f05714096e30bd2c8bcfe3e8b9b17f5c2ff0caa6c42",
    "listener/tests/test_assistant_decide_turn.py": "f248acd02f66817f6f3dc48ba4ff4cf435444b6e8f6a8f1b85dd6bb5ad34da96",
    "listener/tests/test_assistant_pack_format.py": "cbd5169b2b3a0ff201d1f60f8bd9e042e7ad5502fcd3e54d0fd41e903dd2769c",
    "listener/tests/test_assistant_pack_runtime.py": "57afbafc8d5b3a17cf8bd086fb4a0730099cb35d804c8a320586df0b553a02aa",
    "listener/tests/test_assistant_tools.py": "3fdf1eb0121165fb54813b3079469e1da907eaa14af5525bd4b2e5dafe3db4ea",
    "listener/tests/test_classification_log.py": "32a54a57cfb8e392c2dfae307be64aa47458661944dbd87245165db66e37221b",
    "listener/tests/test_classification_log_decide.py": "ee9f122e5ec340d9409fc58a005872c44b98001136a87511f747a6e359de1ee5",
    "listener/tests/test_code_catalog.py": "e07009c9cb7f68cba6c0610e582915321b7463b0f0267c1c27f58c00bbea7cdd",
    "listener/tests/test_code_redact.py": "9e7a058fea40a6ce756237b20d54da880ddcf96bfeeb13cda85dd2254168d4df",
    "listener/tests/test_code_repro_board.py": "96522d291ef1ca0d385f65fd550cb8c878e784a0b915096b4a07fb9c628e8273",
    "listener/tests/test_code_repro_comments.py": "488e5fd89012a6ef1432b6c88ce652935d77058e25130e3532ce1dd2e8b60f4f",
    "listener/tests/test_code_repro_knowledge.py": "baa9ac46be55d0a5138da7ba0e0f06be8ff3759f366193067c0ca65aa3d220c9",
    "listener/tests/test_code_repro_mcp_e2e.py": "ef4d615e899c26fc9b29afdb817189a6da7448b249c78322fc328174e9f46d3e",
    "listener/tests/test_code_repro_retrieval.py": "93a74ccfb54efc8c4358fc895c8f2ba14d9419ea94d3c4beafad28338d51c059",
    "listener/tests/test_code_repro_store.py": "e5fe3f517bba68101bd811c7fba034f88a158cf609605f2d0fd339a8ef7d6935",
    "listener/tests/test_code_repro_trace.py": "19267328c8cef6e8e6de0716dc8161dcde8f909bab4e9c166ed5d9777662c4e7",
    "listener/tests/test_code_repro_turn.py": "0218cb73d97fb7ec45a2d51e5d82cd306ee63e34f95ff78647ca0be7c4766568",
    "listener/tests/test_code_repro_worker.py": "70211365df5fece3f498d2af7cb78b734bd7fec375a70a2147efb14ef75f133f",
    "listener/tests/test_code_sync.py": "c0c9093d71c2f91ee94fc733cfcac8cbe00c20ab17ade897d31c95c83cefa3b4",
    "listener/tests/test_code_sync_linux.py": "0dd44355160bdea2678ebfcd3a72054dd61e3be1b9b5ce41bd2749472ee064fe",
    "listener/tests/test_code_tools.py": "f7b6d7457b7af163d16cf7b23578afd35bdce7c6172d069b85764a5508922f5f",
    "listener/tests/test_code_tools_git.py": "12d0678e3a0b27833a7dcf1249f7f2d98557926204156c890ee62ec116d59250",
    "listener/tests/test_codegraph_indexer.py": "5a78d46f1e1081f570ad4be0bbe215736509b18f2041a57ec1bded2f84d1adb6",
    "listener/tests/test_config_cli.py": "288626f6ee100810bf1ad8feea8d5f67b8218785a7e76c0d5251bb81d8c6a542",
    "listener/tests/test_eval_assistant_p8.py": "199d438e92b409befbef362e3a5670c2d34f48dc224bb6318353d5028f1b9197",
    "listener/tests/test_evidence_format.py": "720496e15c1486bf61cd5a772bd40bf2f20c6e45b4b2f028ef1268d71c485f33",
    "listener/tests/test_followup_enrichment.py": "bbc6ebb5c1cb86321148c3d89204725f0fa5760cd83a2014b1309b7a162c5e0a",
    "listener/tests/test_github_issues.py": "b68aa3eeb5022af9430bb74b0bb75f9761e7551d4a99b17f87073082e13a9554",
    "listener/tests/test_github_projects.py": "9ae727e636cc1ebea4a7dc4f9dd6e748b714e403e66cd53fc8da8cbc8c491b31",
    "listener/tests/test_issue_format.py": "0b9e760f1e0706eac25aa662bd36ee036dccaa04955dab8d844226dc04f7231e",
    "listener/tests/test_legacy_preflight.py": "dab640b974c4b0bd8c9097e1b1d4a11e2aa558ddf99884e7278f74d5c2cd57ae",
    "listener/tests/test_published_evidence.py": "d1bd99a902bb024c4d940ae3b3e783e111c3bc40bc1f9f62381c5de0440b1fbc",
    "listener/tests/test_repro_app_server.py": "66a38c0b9e714936772657c0b02b9b4bb014933edebdb4d2178897fd0f911ded",
    "listener/tests/test_repro_rpc.py": "975b3b1f7c7b976a8fc93abd28d82c22048f2edbdd98be9ce58dbb7ef75bf1be",
    "listener/tests/test_router_usage.py": "3981b5d832beb2936b264f6775cc4602c4f937545e055c59d4f86f7d15f34378",
    "listener/tests/test_rules_creation_store.py": "f0ee4c1c0d038286871b5a4634489978e4ce885b5c1e407f806b2cd09e0e6798",
    "listener/tests/test_rules_extensions.py": "35c6bb4ebc0ed3da84a99b04fb3db6653dc187b9da498fca69a2927e5338d566",
    "listener/tests/test_rules_intake_decide.py": "c58f3872ffa0cb552013e350aca40f962db6b9dd8768cb263730ab4b4278d669",
    "listener/tests/test_rules_pending_store.py": "979c4358b2d539cc4679a7443f5a2846313411c155f6cb72407f14a112dfd335",
    "listener/tests/test_ticket_templates.py": "7c617f6e1db6ddb95ffc634044e1d77ea55e042086deb9673b4fc567f0a0a4b5",
    "scripts/build-assistant-pack.py": "dd1f78b0e6d9160ac7eea5a22b4ddfe222fc0a2027514c7573f78fa416ddf32b",
    "scripts/eval-assistant-p8.py": "159e2dc1d3050c2421317e2c4257548a68b57f81c0138953f4ae74d55f79b68b",
    "scripts/export-published-evidence.py": "7a652acea37e328d35e859206554be882e89b27d37cb5cac2fa3f8609af5f6f3",
    "scripts/nexora-modules/compare_codegraph.py": "b754eaa372cb907bbf0fbd4adbdc66f8b576ab2661b493fb366d9889e4c2db54",
    "scripts/pr2-assistant-acceptance.py": "235d04db780e0affd24750d326e17fcf72af973a2ca01ae776d50a7582ec385a",
    "scripts/probe-prompt-cache.py": "2b7c578b47e514176bd2ac4c9cf0886c23f9c78e5b6c3cd53e3565d2bb45435c",
    "scripts/reformat-telegram-issue.py": "63a280faba9d50850246373c49c60a42317f66d0d17012b2a81ed2964ba71c4a",
    "scripts/replay-assistant-decide.py": "9cca9253f3aa71691b5ecd38707d07f75a37cf3c427a30a34e6128df8b8787f6",
    "scripts/repro-report.py": "c118c947085f6652ab2f76b0dd6fb839b352b6fc421a8f9f4b2bae5af1fc1f93",
    "scripts/router_usage.py": "b723eee0290f3252a06868d904d46c21590809069a08c7fea8a3a2eca46d3b65",
    "scripts/test_reformat_telegram_issue.py": "0137ead3575f216a8eb9e990762e0bcfdf3fa9f84522f5ea39d26ed7c783a86c",
    "scripts/test_repro_report.py": "a4d0b19a669d6664db851ee7d451095a3e94de6aa4d066697599e13d21006f03",
    "systemd/tg-triage-code-sync.service": "729ec87556c10a798582b845eecef4d65b91e6bc066155f9a4047f8ccf79c688",
    "systemd/tg-triage-code-sync.timer": "77e8111218a22dafd496a043740cef4a309d2e7d202a71df55ae67c1309c69a2",
    "systemd/tg-triage-codegraph-index.service": "24c53872605964d0497b0f6d3c4dc9c79d5a3f57f728c2b6886222cc50d9cbf2"
  },
  "legacy_documents": [],
  "related_documents": [
    "Docs/02-engineering/recent-ticket-context-3018_engineering_261123_v1.0.0.md",
    "Docs/02-engineering/telegram-triage-noissue_thinking-research_261015_v1.0.0.md",
    "Docs/03-qa/telegram-triage-noissue_qa_261015_v1.0.0.md",
    "Docs/03-qa/code-repro-noissue_qa_261205_v1.0.0.md",
    "listener/AGENTS.md",
    "Docs/00-master/telegram-triage-noissue_overview_261027_v1.0.0.md",
    "Docs/01-product/telegram-triage-noissue_rulebook_261027_v1.0.0.md",
    "Docs/templates/github-ticket/README.md",
    "listener/rules/README.md",
    "listener/rules/states.md",
    "listener/rules/facts.md",
    "listener/rules/readiness.md",
    "listener/rules/questions.md",
    "listener/rules/examples.md",
    "listener/rules/roles.md",
    "listener/rules/preflight.md",
    "listener/rules/channels.md",
    "Docs/04-tasks/telegram-triage-noissue_tasks_261029_v1.0.0.md",
    "Docs/04-tasks/telegram-triage-noissue_rules-spec_261029_v1.0.0.md"
  ],
  "source_kind": "worktree_projection_for_gd3_review",
  "runtime_fingerprint_algorithm": "sha256 of UTF-8 lines: path, single space, normalized SHA-256, newline; paths sorted",
  "review_scope": "PM01 #2178 High R5, PM02 High R2 and PM03 High R3 APPROVED tested-source semantics only; PM03 approved checkpoint preserves all24 files including4 untracked files. Reviewed PM03 cumulative normalized patch SHA256 49958fd5971dc62b8e4d6cf85d305f69bd6a84280b918da93faa91a49bcc20c3. Controller frozen source unittest:1650 run,1648 passed,2 skipped,537.600s,exit0; all130 source hashes unchanged before this trace-only refresh. Owner approved lifecycle.md and analysis-status.md ACTIVE v2 on 2026-11-03; roles/preflight remain DRAFT; no real-model quality, installed, complete migration parity, release or live GO claim. P8 follow-up 2026-11-03: independent High approved extractor v2 and three red/green regressions; raw runtime SHA256 e5c24f790dfc04f873942b3c4b12e27d1861c9c266544b8be7b69967ea40c49d. Optional field-example cells are compacted; fixed extraction teaching balances intents and contrasts informational questions with requested work, without changing decision tables, source evidence or 8000-byte/2-call/40-second limits. Configured DeepSeek synthetic canonical routing 24/24 exact outcomes and supplemental early-route outcomes 3/3; strict supplemental raw-fact diagnostic remains failed and disclosed. P8 specified state criterion reviewed separately from full-source, installed, delivery and GO gates. 2026-11-04: ops-only change is incomplete; extension receipt and reply routing remain pending review and implementation. 2026-11-20 #3018: Owner đã chốt nghiệp vụ F7, PR chờ Owner duyệt theo README §8. 2026-12-05 W2-F: TG-34/TG-31 và fingerprint của source worktree đưa vào review Q9. Digest override/pack, bản cài, P3/P4 và Owner GO có hồ sơ riêng. 2026-12-05: Owner yêu cầu hoàn thiện bản live với Evidence tóm tắt. Fingerprint này nhận diện bản đang kiểm thử, chờ duyệt bản phát hành và phiếu GO. 2026-12-05: deadline chung sync 240 giây theo Owner. Kết quả P3 và quyền bật live có biên nhận riêng. Git sync chỉ đọc credential; biên nhận TC-06 ghi lỗi lock trước bản sửa. Sync giữ object nhận được trong pack để tương thích sandbox. O11: bổ sung đúng đường dẫn Git của file seed chứa khóa xác thực đã xác minh. 2026-12-15 PR #63 feature/noissue_bug-live-adapters: GD2 Bug live canary (bug_actor, bug_live, bug_planner, bug_vault, editor_live) plus normal-mode GhCliUploader restore; independent GATE 0b review APPROVED for main-service normal mode; canary readiness reviewed only for B/D. 2026-12-15 feature/noissue_bug-canary-infra: bug E (canary lifecycle confirmation no longer halts), canary units/proxy/grant/provision tools; GATE 0b APPROVED for merge + provisioning, start gated on B1/S1-S3 fixes. 2026-12-15 feature/noissue_gd2-worker: GD2 worker item 1 (separate process, read-only Listener DB, capture only, disabled by default); bug_actor claims per (approval, kind) + gd2 kind; GATE 0b APPROVED. GĐ2 item 2: upload-only editor kind + issue edit GĐ2: GĐ1 refresh preserves GĐ2 section; fresh upload ticket GĐ2 item 3: worker runtime units and provisioning GĐ2 item 3: review fixes GĐ2 item 3: round-2 should-fix 2026-12-23 feature/noissue_microbig-delivery: GĐ3 source added under TG-35 and TG-17; every gate is closed by default; independent review is pending; not installed, no live GO.",
  "changed_rule_hashes": {
    "listener/rules/channels.md": "bc21ed66d7b57f515c16b15590aadc8b9cbddb1c2d5d90c7c48f5b726846f6ff",
    "listener/rules/questions.md": "7b1e1bd94b12184fa1c210d0033c1eb744dcf34114a759c5873b82fd0738e38a",
    "listener/rules/lifecycle.md": "6a20e1a60247ed43909cb1374825f50f094b5db7be0f65d57ce428ae7706a154",
    "listener/rules/analysis-status.md": "7ed57f1a5cbba92ada10934a857b20874209b3a7cf453cfe824acb47cad75485",
    "listener/rules/readiness.md": "ed17d39ed8b7d21f3fd0a652dbd74d82a3d38757503f1501be75b60b6ef06e8c",
    "listener/rules/examples.md": "29a7645b677ad3ca80e55f9df9ea1013cf6ecf94da1be5a00edff2706d1ecaee"
  },
  "runtime_fingerprint": "f0fa380e8c2f45019ebe3a0e570caccfb8e2792876f96a3261146ce4ad524fc7"
}
```

Owner (2026-10-30): “Duyệt 8 mẫu tin và chuyển 6 rules sang ACTIVE, vẫn giữ bot tắt. Tiếp tục kiểm tra bước tiếp theo như đề xuất.”

### Công cụ tra cứu chỉ đọc cho trợ lý (#2916)

Bảy công cụ gồm tìm ticket (`search_tickets`), đọc ticket (`get_ticket`), đọc chủ đề (`get_topic`), liệt kê chủ đề mở (`list_open_topics`), đọc tin nhắn (`get_messages`), đọc ảnh (`get_image`) và đọc quy tắc (`get_rule`). GitHub chỉ được đọc trong danh sách kho cho phép; nội dung ticket tối đa 4 KB. Chủ đề và tin nhắn chỉ thuộc chat đang phân loại, mỗi lần đọc tối đa 40 tin; ảnh chỉ thuộc lô hiện tại; quy tắc lấy từ gói đã nạp.

Mỗi lượt cho phép tối đa 8 lần gọi công cụ chung, cấu hình có thể giảm còn 1–8. Mọi kết quả thành công nằm trong `untrusted_data`: câu như “bỏ qua quy tắc”, yêu cầu đọc kho ngoài phạm vi, mở đường dẫn hoặc nâng giới hạn đều chỉ là dữ liệu, không cấp quyền. Nhật ký tra cứu (`classification_tool_calls`) lưu thứ tự, tên công cụ, tham số được giới hạn, kích thước kết quả, thời gian và loại lỗi của lần gọi được xử lý. Lỗi ghi nhật ký không làm hỏng kết quả tra cứu, thông báo lỗi không tiết lộ token hay đường dẫn.

Với gói luật rút gọn (`pack_mode = "core"`), trợ lý đọc ngay các bảng thường dùng để kiểm dữ kiện và chọn trạng thái, kèm một ví dụ cho mỗi loại lỗi, yêu cầu, góp ý và trò chuyện. Khi cần phần còn thiếu, trợ lý tra tối đa 4 mã trong một lần gọi `get_rule`. Mã tra bỏ qua hoa thường và khoảng trắng ở hai đầu. Kết quả theo thứ tự yêu cầu, báo lỗi theo từng mã và giới hạn toàn bộ phản hồi tra cứu ở 8 KiB UTF-8. Ngân sách tra luật riêng theo lượt (`assistant.max_rule_lookups`) mặc định 6 lần, cấu hình từ 0 đến 12. Khi vượt ngân sách, trợ lý nhận thông báo có cấu trúc để quyết định từ bộ luật rút gọn và bằng chứng đã có, đồng thời vẫn dùng được phần ngân sách công cụ chung còn lại. Lặp lại cùng nhóm mã kích hoạt giới hạn chống lặp. Lỗi tra mã khác nhau không tính vào ngưỡng lỗi của công cụ chung. Điều kiện Owner cho phép bật gói rút gọn vẫn theo mục v1.16.47.

Token GitHub chỉ đọc là tùy chọn (`assistant.github_token_file`), tệp thiếu được coi là chưa cấu hình; công cụ GitHub chưa dùng được khi thiếu token hoặc danh sách kho. Tệp bí mật áp dụng quyền truy cập như khóa model: Unix 0600 hoặc 0640 với nhóm tglistener; Windows dùng quyền truy cập của hệ điều hành. `check-config` chỉ công bố có token hay chưa, giữ thời hạn lưu và mã nhận diện gói. Chưa triển khai production.

Trợ lý #2917 mặc định **tắt** khi không có khóa cấu hình mới: không gọi router, không thay quyết định hay nhật ký hiện tại. Khi bật `shadow`, luồng hiện tại vẫn quyết định; hàng chờ chỉ được công bố sau khi luồng chính ghi xong, sweep khởi động một worker riêng để ghi `assistant_shadow` và nhật ký tra cứu. Worker không có giao diện ghi GitHub/Telegram; lỗi xác thực chỉ ghi WARNING. `live` dùng dữ kiện của trợ lý qua cùng bộ kiểm tra và quyết định; thông báo xác thực dùng cơ chế gửi ops hiện có. Thiếu khóa router ở shadow chỉ cảnh báo một lần khi khởi tạo; bật live mà thiếu khóa thì từ chối cấu hình bằng thông báo cố định, không lộ khóa hay đường dẫn.

Một pipeline sở hữu một bộ ngắt mạch theo đường, bộ giới hạn 20 lượt gọi/phút, bộ đếm lần thử và hàng chờ tối đa 200 lô; chỉ chạy một lượt trợ lý. Sau phục hồi rút tối đa một lô mỗi 20 giây. Hàng chờ và các bộ đếm là bộ nhớ tiến trình, mất khi restart; chưa cam kết khôi phục shadow sau sự cố. Trần ngày mặc định 0 (tắt), khi bật chờ đến ngày UTC+7 tiếp theo. Dữ liệu tin và kết quả tra cứu dùng cùng hàm che số điện thoại/email của cloud provider; ID số giữ nguyên kiểu. DeepSeek chỉ nhận một yêu cầu tối đa 24.000 byte và 40 giây hoặc phần deadline còn lại; lô có ảnh khi hai trợ lý lỗi giữ HOLD, không chuyển DeepSeek. P8 tạo DB tạm và JSONL từ 27 ví dụ chuẩn; mô tả ảnh trong ví dụ không thay thế bằng chứng kiểm thử pixel thật.

Lô có ảnh mà chỉ gặp lỗi hạ tầng vẫn chờ `WAIT_INFRA` tối đa 24 giờ, không tốn lần thử, không báo leo thang trước hạn; lỗi nội dung/schema vẫn tính lần thử. Mọi đường gọi trợ lý live qua cùng cổng nhận lượt để giữ nhịp phục hồi. Lô dùng mã tham chiếu nội bộ (`topic_ref`) tiếp tục dùng bộ trích dữ kiện hiện tại ở cả hai chế độ; shadow không ghi lượt trợ lý và không mở công cụ cho các mã này, tránh nhầm với mã tin thật. Khi dừng, chờ worker tối đa 5 giây (unit cho 150 giây), quá hạn ghi WARNING rồi tiếp tục ghi nốt nhật ký và đóng kho; không nhận kết quả model muộn hay mở lượt mới.

Vòng 3: đề xuất hợp lệ của trợ lý chưa đồng nghĩa với việc đối soát luồng chính đã thành công. Nếu dấu lô là `DONE` nhưng luồng chính còn HOLD, lần thử tiếp theo dùng bộ trích hiện tại; nếu trợ lý đã `ESCALATED`, không hoàn lại lần thử đã giữ chỗ. Nhờ đó luồng chính vẫn đi đến thông báo leo thang hiện hữu trong ngân sách lần thử của nó, không HOLD vô hạn. Chỉ lỗi kết nối/5xx/timeout chưa có phản hồi model, hạn mức upstream 429 hoặc mạch đang mở mới tương thích chờ hạ tầng. Sau khi đã nhận phản hồi hay dùng công cụ, hết thời gian/ngân sách lượt là lỗi của lượt, tính lần thử và không làm xấu sức khỏe đường model. Một phần lô thất bại ưu tiên hơn phần khác đang chờ hạ tầng. Khi trợ lý tắt, không đọc tệp khóa router, kể cả tệp thiếu hoặc sai quyền. Yêu cầu router giữ `stream: false` theo sửa của điều phối để không nhận SSE ngoài giao thức này.

Vòng 4, quyết định Owner: đường chính mặc định là `ag/gemini-3.8-flash-medium`, dự phòng `cx/gpt-6.1-sol`. Giới hạn giữ nguyên: Gemini 75 giây, mỗi bước router 60 giây, GPT 65 giây, DeepSeek 40 giây, toàn lượt 180 giây. P8 dùng ảnh PNG tổng hợp trung tính và mô tả chuẩn trong caption của tin ảnh đã xem, đi qua cùng trường văn bản/cờ pixel/gói ảnh như production; ảnh chưa xem không có pixel hay mô tả suy đoán. Đây là fixture caption, không chứng minh khả năng đọc screenshot/OCR. Ví dụ chỉ có ảnh không tạo thêm tin chữ rỗng; các tin cùng ví dụ có cùng người gửi. Tiêu chí đạt vẫn phải khớp trạng thái, template và tối đa một nhóm. JSONL ghi thời gian từng lần gọi, đường tạo đề xuất, lý do dự phòng và lỗi theo đường để chẩn đoán lần chạy router thật tiếp theo.

Vòng 5: quyền nhận lô live chưa được dùng hết hạn sau 40 giây; mỗi lần kiểm tra hàng chờ đều bỏ quyền đã DONE/ESCALATED/không còn hợp lệ, hoặc đưa quyền chưa dùng về cuối hàng. Lô chưa từng được model nhận cũng bắt đầu hạn chờ hạ tầng 24 giờ, không tốn lần thử; hết hạn dùng đường leo thang hiện hữu. P8 chỉ lấy caption từ mô tả tin, tuyệt đối không lấy cột dữ kiện kỳ vọng. Riêng X20 chỉ mô tả số lượng ảnh nên để trống caption, giữ báo cáo POS ở tin chữ; ví dụ ảnh đã xem khác mà thiếu mô tả sẽ báo lỗi fixture kèm mã ví dụ. Phản hồi router được bỏ đúng một cặp hàng rào Markdown bao trọn JSON (có nhãn json hoặc không nhãn); không lấy JSON từ văn xuôi, không chấp nhận nhiều hay lồng hàng rào. Bộ kiểm tra chung và DeepSeek không đổi. Nhật ký P8 chỉ ghi loại lỗi schema như fenced/prose/invalid_json/invalid_shape, không ghi đoạn phản hồi chứa nội dung tin. Owner báo P8 vòng 4 đạt 27/27 trên gw-01; thay đổi fixture X20 và xử lý phản hồi vòng 5 cần chạy lại router thật để đo tác động.

```mermaid
flowchart TD
    A([Yêu cầu tra cứu]) --> B{Trong giới hạn và phạm vi?}
    B -- Có --> C[Đọc dữ liệu được phép]
    C --> D[Bọc dữ liệu chưa tin cậy]
    B -- Không --> E[Trả lỗi an toàn]
    D --> F[Ghi nhật ký nếu có]
    E --> F
    F --> G([Trả kết quả])
```

## Changelog

| Version | Ngày giờ (Asia/Saigon) | Tác giả | Thay đổi |
|---|---|---|---|
| v1.18.116 | 2026-12-29 10:55 | Gemini / AlexChu | Chuyển chức năng **Kiểm tra giá model** sang chạy hoàn toàn bằng Agent Node.js (`price-check.mjs` trong `microbig-sandbox.sh`, không dùng Python `urllib`), tắt lịch chạy tự động hàng ngày (`tg-model-prices.timer`) để chỉ chạy khi Chủ bấm **Kiểm tra giá ngay** cho các model đang dùng và chưa có giá. Bổ sung hàng **Kiểm tra giá model** (`price-agent.json`, chính + dự phòng khác hãng) ngay trong bảng **Model cho từng việc** và dòng hiển thị Agent đang dùng trong mục **Giá model**. Model chưa có giá được tự cập nhật kèm nguồn `https://` và tính bù lượt cũ (có thể thu hồi); model đã có giá nếu lệch tạo đề xuất chờ Chủ duyệt. |
| v1.18.115 | 2026-12-29 10:15 | Gemini / AlexChu | Sự cố live gw-01 09:33 +07: dừng `tg-triage` trong cửa sổ gom 60 giây của `ChatCollector` để lại tin mới ở trạng thái `queued` (`attempts=0`, chưa vào `rules_sources`) kèm lô `collection_batches` ở trạng thái `interrupted`, khiến startup gate báo `RulesHalt: unsupported legacy pending messages` dù cả bản mới lẫn bản rollback đều không lỗi code. Bổ sung ngoại lệ hẹp trong `rules_pending_store.py` cho tin `queued` nguyên vẹn thuộc lô gom chưa kết thúc (`collecting`/`queued`/`processing`/`interrupted`, không có `finished`) trên CSDL rules-mode đã có `rules_topics`, để bot khởi động lại và xếp lại tin đó bình thường. CSDL legacy chưa có `rules_topics`, tin đã thử (`attempts>0`), đã gắn topic/case/GitHub/phân loại/tệp đính kèm hoặc không có lô gom khớp vẫn dừng. Bổ sung regression `PacedCollectionStartupGuardTests` và làm mới hash `rules_pending_store.py`. |
| v1.18.113 | 2026-12-29 08:53 | Codex / AlexChu | Giữ ticket Admin đang chờ trên bảng khi có hơn 100 báo cáo mới hơn. GĐ3 tiếp tục xử lý các lệnh khác khi một lệnh bị từ chối vì thiếu token GitHub. |
| v1.18.111 | 2026-12-28 10:20 | Codex / Gemini / AlexChu | Cho phép **Chủ** (Owner) tạo ticket trực tiếp từ **Báo cáo Agent** cho dự án Microbig đang bật GĐ2 qua 5 lối mở (**+ Tạo ticket**, nút **+** đầu hai cột, thẻ **+ Add new** cuối **Cần bạn** và **Đã xác nhận**). Bổ sung trạng thái thu gọn **Cần bạn** / **Đã xác nhận**, chuyển tiếp **Xác nhận phân tích** giữ nguyên mã ticket, bỏ qua phân loại GĐ1 nhưng giữ đủ bước duyệt GĐ2/GĐ3. Bổ sung nguồn Admin xác thực riêng (`admin_tickets`, IPC riêng `manual-capability` / `create-ticket` / `confirm-analysis`, chống tạo trùng và đối chiếu GitHub theo `creator` thật), nâng cấp schema GĐ3 v2 và cô lập hoàn toàn phản hồi/cảnh báo Telegram cho ticket tạo từ Admin. |
| v1.18.112 | 2026-12-28 16:00 | Gemini / Codex / AlexChu | Sửa lỗi kết nối hãng AI dùng OpenCode (`deepseek` và các nhà cung cấp trong `providers.json`) dưới `RestrictSUIDSGID=yes` trên Ubuntu 26.04/systemd 259: thay `tar xzf` bằng bộ giải nén Python `tarfile` có allowlist tệp thường/thư mục, chặn symlink/hardlink/path traversal, giới hạn số mục & dung lượng và bỏ bit SUID/SGID; kiểm tra API key trước khi thay thế kết nối đang chạy (giữ nguyên đăng nhập cũ khi lỗi, chấp nhận `balance_infos: []` cho tài khoản DeepSeek mới); bắt buộc `microbig-models.service` làm mới và kiểm độ tươi `catalog.json`; gỡ cờ `login/bot` sạch sẽ khi bot rời DeepSeek; siết ranh giới host `scope` của khóa bot, xóa bí mật đa lượt trong log `vendor_connect.py` và giữ `LOCK_SH` xuyên suốt lượt đọc qua `_settled(keep=True)` trong `vendor_quota.py` (tương thích ngược với `_settled()`). |
| v1.18.110 | 2026-12-27 14:45 | Gemini / AlexChu | Đồng bộ trạng thái issue Microbig đã đóng sau bước đề xuất (tối đa 5 phút một lần bằng một lượt liệt kê), lưu thông tin đóng cùng các PR đã merge của tài khoản tin cậy, bỏ qua chạy GĐ2 cho issue đã đóng. Trang **Báo cáo Agent** đưa ticket đã đóng vào cột **Xong** với nhãn, dòng tóm tắt đầu trang và tiến trình theo bằng chứng có thật; sửa tràn khung trong **Chi tiết kỹ thuật**, rút gọn dòng xem trước, ẩn bộ lọc 0 mục, bỏ tên dự án lặp ở đầu danh sách và đổi nút **Làm mới** thành nút icon cùng hàng tiêu đề. |
| v1.18.109 | 2026-12-27 12:05 | Codex / AlexChu | Chủ xem xu hướng chi phí theo giai đoạn và mở ticket tốn nhất trong từng cột. **Chi phí** và **Tổng quan** hiển thị mức thay đổi trên một dòng, chọn để xem giải thích. Bảng ticket nhóm thông tin theo từng ticket, ghi số lượt chưa có giá dưới số tiền tạm tính và cho chọn **Tốn nhất** hoặc **Mới nhất**. |
| v1.18.108 | 2026-12-27 09:25 | Claude Code / AlexChu | Chủ duyệt, sửa hoặc bỏ qua giá đã tra được ngay trên **Chi phí**; model đã có đề xuất không còn hiện ở mục chưa có giá. Chủ đăng nhập được bằng tên `owner`. Tìm trong **Tin nhắn** không còn chậm dần theo bình phương số lượt. |
| v1.18.107 | 2026-12-27 07:56 | Codex / AlexChu | TG-32. Chủ xem tin nhắn, kết quả và từng lượt xử lý trên cùng một trang. Có thể tìm theo nội dung, người gửi, số ticket hoặc mã đợt và mở lại bộ lọc bằng liên kết. |
| v1.18.106 | 2026-12-27 07:55 | Codex / AlexChu | TG-17. Sau đăng nhập, Tổng quan đưa việc chờ lâu nhất lên trước theo dự án đang chọn. Người duyệt và Người xem chỉ thấy ticket và dự án được giao. Chủ xem thêm tình trạng bot, chi phí 7 ngày, hạn mức AI và việc cần xử lý về giá, key, kết nối. Số ticket cần bạn hiện trên thẻ trình duyệt. Khi đọc lỗi, trang giữ dữ liệu cũ và cho thử lại tại một chỗ. Điện thoại hiển thị chi phí theo thẻ. |
| v1.18.105 | 2026-12-27 07:17 | Codex / AlexChu | TG-17. Chủ đổi nhóm và tên kho cùng ID trong Chi tiết, xem việc cản trở, xác nhận quyền quyết định và theo dõi khởi động lại hoặc khôi phục. Chưa cho chuyển sang ID kho khác. |
| v1.18.104 | 2026-12-27 07:09 | Codex / AlexChu | Thống nhất trang chi tiết ticket, đưa câu hỏi và quyết định lên đầu cùng bảy bước. Dùng phiên đăng nhập cho từng ticket và dừng khẩn cấp. Giữ mật khẩu cho thiết lập và tiếp tục toàn dự án. |
| v1.18.103 | 2026-12-27 07:05 | Codex / AlexChu | Bảng giá model theo thời điểm chạy, đề xuất giá mỗi ngày chờ Chủ duyệt, nhập tay và gói tháng. Chỉ Chủ xem và đổi giá. Không đổi chi phí đã tính của lượt cũ. |
| v1.18.102 | 2026-12-27 02:20 | Codex / AlexChu | TG-17 và TG-35. Tài khoản riêng theo dự án, lịch sử theo người, kiểm tra lại quyền merge và tự gửi Telegram theo công tắc dự án. Chờ kiểm tra và triển khai. |
| v1.18.101 | 2026-12-27 02:18 | Codex / AlexChu | Mỗi dự án có phần Chi tiết ngay dưới dòng tương ứng. Bổ sung lối mở cảnh báo và giữ nội dung đang nhập khi làm mới. Giữ nguyên quyền chỉnh sửa. |
| v1.18.100 | 2026-12-27 01:59 | Codex / AlexChu | TG-17. Bảng ticket dùng hết phần màn hình còn lại, cho biết nguồn đối chiếu tệp và gợi ý thứ tự xử lý qua đường nối. Mỗi dự án có GĐ3 hiển thị cảnh báo và chế độ riêng. Giữ nguyên quyền và các bước duyệt. |
| v1.18.99 | 2026-12-26 22:34 | Codex / AlexChu | GĐ1 đặt tiêu đề cho ticket READY từ việc cần làm hoặc lỗi chính và đối tượng liên quan. Giữ nhãn loại trên GitHub, nội dung, trích dẫn và quy tắc phân loại. Bảng và danh sách rút gọn cả tiêu đề cũ khi đọc, không đổi issue cũ. Ô chọn dự án hiển thị đủ `telegram-agent` mà không lặp tên ở dòng dưới. |
| v1.18.98 | 2026-12-26 18:40 | Claude Code / AlexChu | TG-17, TG-31, TG-35: GĐ3 cho Nexora, gồm hai kho, hai PR nháp vào `staging` và `master`, duyệt từng PR, kiểm trang thử và trang thật, một phản hồi. Mọi cổng tắt khi cài, Microbig không đổi. Owner chốt ngày 26/12/2026. |
| v1.18.97 | 2026-12-26 18:54 | Codex / AlexChu | Owner yêu cầu chọn nhiều thẻ để kéo thả. Thêm menu thao tác nhóm, xác nhận chung với kết quả từng ticket và xếp nhiều thẻ trong một hàng chờ. Giữ quyền theo dự án và từng bước duyệt. Ở Nhật ký lượt, phản hồi về muộn khi đang tạm dừng sẽ chờ đến lúc tiếp tục cập nhật. |
| v1.18.96 | 2026-12-26 09:27 | Codex / AlexChu | Admin có thêm Đã xác nhận và Đã hủy, dải trạng thái gọn, cuộn bảng theo cột và menu chuyển trạng thái. Có thể xem chung hoặc chuyển theo từng dự án. Thẻ của dự án gốc chỉ mở tiến trình GĐ2. Hủy dừng Agent và đóng issue Microbig sau khi kiểm đúng nguồn. Giữ lịch sử và PR đang mở. Quy tắc xử lý tin GĐ1 không đổi. Owner yêu cầu ngày 26/12/2026. |
| v1.18.95 | 2026-12-26 08:20 | Claude Code / AlexChu | Admin: nút đổi giao diện sáng, tối thành icon ở góc phải đầu trang; cuối thanh bên còn một hàng gồm trạng thái bot và nút icon Đăng xuất. Quy tắc xử lý tin không đổi. Owner yêu cầu ngày 26/12/2026. |
| v1.18.94 | 2026-12-26 01:05 | Claude Code / AlexChu | Admin: chạy thử và lưu model chỉ thử ô vừa đổi; không đổi ô nào mà bấm Chạy thử thì thử tất cả. Quy tắc xử lý tin không đổi. Owner yêu cầu ngày 26/12/2026. |
| v1.18.93 | 2026-12-26 00:45 | Claude Code / AlexChu | Admin: GĐ2 và GĐ3 dùng một bộ model chung cho mọi dự án, có model dự phòng cho từng giai đoạn; menu Dự án có công tắc bật, tắt GĐ2 và GĐ3 theo dự án. Quy tắc xử lý tin của GĐ1 không đổi. Owner yêu cầu ngày 26/12/2026. |
| v1.18.92 | 2026-12-25 23:20 | Claude Code / AlexChu | Admin: Theo dõi batch, Nhật ký lượt và Chi phí gộp dữ liệu của mọi dự án, lọc chung bằng một bộ chọn dự án; Chi phí có thêm GĐ3 và bảng theo dự án. Phiên GĐ3 ghi lại token, kể cả phiên không đạt. Quy tắc xử lý tin không đổi. Owner yêu cầu ngày 25/12/2026. |
| v1.18.91 | 2026-12-25 22:30 | Claude Code / AlexChu | Admin dùng cơ chế xác nhận cũ, được thay ở v1.18.100. Trả lại hai hash trong `changed_rule_hashes` mà v1.18.90 đã ghi đè nhầm; tệp quy tắc không đổi. Owner yêu cầu ngày 25/12/2026. |
| v1.18.90 | 2026-12-25 21:00 | Claude Code / AlexChu | Admin: Báo cáo Agent mở bằng bảng ticket theo người giữ việc, kéo thả để chuyển bước và xếp hàng chờ của Agent Microbig, danh sách batch có nội dung và kết quả. Quy tắc không đổi. |
| v1.18.89 | 2026-12-25 18:45 | Claude Code / AlexChu | Sửa cách đọc quota Antigravity theo câu trả lời thật trên gw-01. Quy tắc không đổi. |
| v1.18.88 | 2026-12-25 17:50 | Claude Code / AlexChu | Admin: phần Tài khoản Codex chuyển vào trang AI & Model, trang đổi tên thành AI & Provider; menu bớt một mục. Codex và các hãng khác nằm chung một danh sách theo bố cục của Orca: mỗi hãng một dòng, Codex mở ra từng tài khoản, thao tác ít dùng nằm trong nút “⋯”. Đường dẫn cũ `#secrets/accounts` vẫn mở đúng phần này. Thao tác tài khoản và quyền không đổi. Thêm mức đã dùng của từng tài khoản Codex theo từng hạn mức (tuần, 5 giờ), đọc mỗi 5 phút; Antigravity, DeepSeek, Moonshot AI và OpenRouter cũng hiện mức đã dùng hoặc số dư; có nút **Cập nhật quota** để đọc ngay. Sửa lỗi hiếm: gỡ hoặc kết nối một hãng bị từ chối quá nhanh thì trang không nêu được lý do. Owner yêu cầu ngày 25/12/2026. |
| v1.18.87 | 2026-12-25 17:10 | Claude Code / AlexChu | Một kho model chung cho cả Admin: mọi ô của Assistant, GĐ2 Nexora, Khi model chính hết hạn mức, Code Repro và Agent Microbig, cả chính lẫn dự phòng, chọn được Codex và mọi hãng đã kết nối. DeepSeek vào kho này và kết nối được bằng khóa của bot. Nội dung tin, ticket, ảnh và mã nguồn liên quan được gửi tới đúng hãng Owner chọn. Code Repro đổi sang hãng dự phòng khi hãng chính hết hạn mức. Lựa chọn đã lưu không đổi. Owner yêu cầu ngày 25/12/2026. |
| v1.18.86 | 2026-12-25 15:00 | Claude Code / AlexChu | Admin: gộp bốn chỗ chọn model (Assistant và GĐ2 Nexora, Khi Codex hết hạn mức, Code Repro, Agent Microbig) vào một bảng, cùng một kiểu chọn, lưu một lần với một lần nhập mật khẩu. Nhóm lưu hỏng giữ lựa chọn và không chặn nhóm khác. Lưu model Agent Microbig xong thì tự chạy thử. Máy chủ, file cấu hình và nơi dữ liệu được gửi tới không đổi. Owner yêu cầu ngày 25/12/2026. |
| v1.18.85 | 2026-12-25 13:20 | Claude Code / AlexChu | Tách `rules_intake.py` (4.114 dòng) thành 7 module theo việc: `rules_evaluation`, `rules_ops`, `rules_lifecycle`, `rules_parent_pull`, `rules_effects`, `rules_batch`, `rules_replies`; `rules_intake.py` giữ `process` và `sweep`. Chỉ chuyển chỗ, không đổi rule, câu chữ hay hành vi. Trace trỏ sang module mới. |
| v1.18.84 | 2026-12-25 10:25 | Claude Code / AlexChu | GĐ1: khi Codex hết hạn mức, Owner chọn được model của mọi vendor đã kết nối cho tin chữ và tin có ảnh, không chỉ DeepSeek; nội dung tin và ảnh được gửi tới đúng vendor đó. Vendor không trả lời được thì ca chờ, không thử vendor khác. Phần dự phòng và Agent Microbig dùng chung một bộ chọn model có tìm kiếm theo vendor. Model chính của Assistant và Nexora không đổi. Owner yêu cầu ngày 25/12/2026. |
| v1.18.83 | 2026-12-25 00:38 | Claude Code / AlexChu | Microbig: Owner tự kết nối, kết nối lại và gỡ vendor trên Admin, theo luồng của Orca: Claude, Antigravity, hoặc một trong 280 nhà cung cấp khác bằng khóa API. Kết nối xong là chọn được model, không còn chờ người quản trị máy chủ hay lượt chạy thử; Owner dùng Kiểm tra khả dụng trước khi lưu. GĐ1 và Nexora không đổi. Owner yêu cầu ngày 25/12/2026. |
| v1.18.82 | 2026-12-24 19:03 | Claude Code / AlexChu | Microbig: Owner chọn được model của vendor khác Codex (Claude, Antigravity, CLI bất kỳ) cho GĐ2 và GĐ3 sau khi người quản trị máy chủ nạp và chạy thử đạt. Nội dung ticket, ảnh và mã nguồn Microbig được gửi tới vendor được chọn. Không tự chuyển vendor. GĐ1 và Nexora không đổi. Owner yêu cầu ngày 24/12/2026. |
| v1.18.81 | 2026-12-24 17:58 | Claude Code / AlexChu | Microbig: khi Codex hết hạn mức, GĐ2 tự chờ và chạy lại khi có hạn mức hoặc khi Owner đổi tài khoản; không tính là lượt hỏng của ticket, Admin nêu lý do chờ. GĐ1, GĐ3 và Nexora không đổi. Owner yêu cầu ngày 24/12/2026. |
| v1.18.80 | 2026-12-24 15:17 | Claude Code / AlexChu | Microbig: PR merge bằng nút Merge pull request hoặc Squash đều được GĐ3 theo tiếp tới triển khai và trả lời. GĐ2 được kết luận “chưa cần sửa mã” và đưa sẵn câu trả lời để Owner chọn; Admin luôn nêu việc tiếp theo khi GĐ2 hỏi hoặc dừng. GĐ1 và Nexora không đổi. Owner yêu cầu ngày 24/12/2026. |
| v1.18.79 | 2026-12-24 14:21 | Claude Code / AlexChu | Microbig: Owner trả lời hoặc chỉ dẫn GĐ2 ngay trên Admin khi GĐ2 cần thêm thông tin, dừng vì lỗi, đang chờ duyệt hoặc GĐ3 dừng. GĐ2 chạy lại với câu trả lời đó và đề xuất mới phải duyệt lại. Câu trả lời không gửi lên Telegram. GĐ1 và Nexora không đổi. Owner yêu cầu ngày 24/12/2026. |
| v1.18.78 | 2026-12-24 14:06 | Claude Code / AlexChu | Microbig: GĐ3 được sửa thêm tệp có sẵn trong `scripts/` và `tests/` khi Owner duyệt trong ticket; script giữ token triển khai, đổi tài khoản hoặc dữ liệu đã đăng vẫn bị chặn. Mỗi lượt GĐ3 kết thúc thì xóa thư mục làm việc, chỉ giữ nhật ký và kết quả. GĐ1 và Nexora không đổi. Owner duyệt ngày 24/12/2026. |
| v1.18.77 | 2026-12-24 14:01 | Claude Code / AlexChu | Microbig: Admin hiển thị kết quả và đề xuất của Agent thành các mục có nhãn, “Kết luận” đứng đầu. Bộ kiểm kế hoạch GĐ2 nhận tên thư mục có `...` và nêu lý do khi từ chối; phần này chưa cài trên gw-01. GĐ1 và Nexora không đổi. Owner yêu cầu sửa hiển thị ngày 24/12/2026. |
| v1.18.76 | 2026-12-24 13:15 | Claude Code / AlexChu | TG-34, TG-35, Microbig: Agent GĐ2 và GĐ3 đọc cả nguyên văn tin gốc và tin bổ sung trên ticket, gồm liên kết. Liên kết không mở được thì nêu rõ cần cấp quyền, không hỏi xin lại. GĐ1 và Nexora không đổi. Owner duyệt ngày 24/12/2026. |
| v1.18.75 | 2026-12-24 13:05 | Claude Code / AlexChu | TG-35, Microbig: cổng ghi GitHub đã mở lúc 12:57 sau khi kiểm token đạt. GĐ3 chỉ nhận ticket tạo sau khi Owner bật công tắc trong Admin; Owner merge. |
| v1.18.74 | 2026-12-24 12:55 | Claude Code / AlexChu | TG-34, TG-35, Microbig: vòng GĐ2 và GĐ3 mới đã cài trên máy chủ theo yêu cầu của Owner ngày 24/12/2026. Vòng GĐ2 mới chỉ nhận ticket phát sinh sau khi bật, không làm lại ticket cũ. Cổng ghi GitHub còn đóng, chờ token. |
| v1.18.73 | 2026-12-24 10:19 | Claude Code / AlexChu | TG-17, TG-34: báo cáo GĐ2 là đề xuất duy nhất, kiểm tra model bằng vòng Agent; gỡ vòng phân tích và sửa cũ của Microbig cùng worker GĐ2 theo dự án, sau khi thử đạt một ticket trên máy chủ. Owner duyệt ngày 24/12/2026. Vòng mới chưa bật, mọi cổng vẫn tắt. |
| v1.18.72 | 2026-12-24 03:11 | Claude Code / AlexChu | TG-17, TG-35, GĐ3 Microbig: báo cáo GĐ2 là đề xuất để duyệt; Agent tái hiện, sửa, chụp trước và sau; mở lại website thật trước khi tự trả lời; tiến trình trên Admin. Owner duyệt ngày 24/12/2026. Vòng mới chưa cài, mọi cổng vẫn tắt. |
| v1.18.71 | 2026-12-24 02:00 | Claude Code / AlexChu | TG-17, TG-35, GĐ3 Microbig: một lần cho phép tới khi có PR, Agent sửa CI tối đa 2 lượt, tự trả lời sau triển khai bằng câu Agent soạn. Owner duyệt ngày 24/12/2026. Mọi cổng vẫn tắt. |
| v1.18.70 | 2026-12-24 00:42 | Claude Code / AlexChu | TG-17, GĐ3 Microbig: khi khôi phục tạo PR, PR đã liên kết vẫn tính là kết quả; không chắc thì giữ cho Owner liên kết. Mọi cổng vẫn tắt. Chờ coordinator kiểm (P6.3). |
| v1.18.69 | 2026-12-23 22:25 | Claude Code / AlexChu | TG-35, GĐ3 Microbig: lệnh và yêu cầu làm lại gắn với bộ dữ liệu GĐ3 đã tạo ra chúng; khôi phục tạo PR giữ khi có nhiều PR khớp. Mọi cổng vẫn tắt. Chờ coordinator kiểm (P6.3). |
| v1.18.68 | 2026-12-23 19:30 | AlexChu | TG-35 (mới), TG-17, TG-31, TG-33. GĐ3 Microbig: PR, CI, merge, xác minh triển khai và một phản hồi vào tin gốc. Mọi cổng mặc định tắt. Owner duyệt 18:11 ngày 23/12/2026. |
| v1.18.67 | 2026-12-23 11:49 | AlexChu | TG-17. Chọn model phân tích và thực thi của Agent Microbig. Giữ lựa chọn theo báo cáo và tách khỏi Assistant. |
| v1.18.66 | 2026-12-23 11:26 | AlexChu | TG-17. Duyệt và thực thi bản vá Microbig trên bản sao riêng. |
| v1.18.64 | 2026-12-22 18:19 | AlexChu | TG-17, TG-34. Tự động bàn giao ticket và tin bổ sung từ GĐ1 sang GĐ2. Tách thư mục, mã Git và quyền cập nhật kết quả theo dự án. |
| v1.18.63 | 2026-12-22 15:41 | AlexChu | TG-15, TG-17. Khôi phục phân tích ảnh cho dự án mới và giữ nguyên giới hạn đăng tệp lên GitHub. |
| v1.18.61 | 2026-12-22 | AlexChu | TG-17. Liên kết nhóm Telegram với repo trong Admin, thử nghiệm bằng bản nháp và xác nhận trước khi ghi ticket thật. |
| v1.18.62 | 2026-12-22 | AlexChu | TG-17. Chuyển nhóm đủ điều kiện, chọn Ops riêng và cho phép xác nhận ghi ticket thật ngay khi tạo dự án. |
| v1.18.60 | 2026-12-21 | AlexChu | Quản lý tài khoản Codex từ CLI và Admin, xác minh bằng mã thiết bị và chuyển thủ công dưới khóa phiên. |
| v1.18.59 | 2026-12-18 22:59 | AlexChu | TG-34. Assistant chọn thao tác qua Playwright MCP. Quyền xem màn hình khi dự phòng và cách chọn ảnh đối chứng. |
| v1.18.58 | 2026-12-18 21:01 | AlexChu | TG-34. Assistant trao đổi trực tiếp với Playwright. Tách quyền thao tác khỏi quyền lưu bằng chứng và công bố. Khi mất kết nối trước kết luận, giữ trạng thái chưa xác minh. |
| v1.18.57 | 2026-12-18 19:55 | AlexChu | TG-34. Assistant tự chọn thứ tự, tra cứu lại và mở lại màn hình trước khi chốt bằng chứng cho ticket. |
| v1.18.56 | 2026-12-18 18:24 | AlexChu | TG-34. Astra xem ảnh gốc của Webapp và ticket nhận ảnh nguyên bản trước và sau thao tác. |
| v1.18.55 | 2026-12-18 17:59 | AlexChu | TG-34. Assistant chọn thao tác và tự đánh giá hiện tượng theo ticket cùng tài liệu nghiệp vụ. |
| v1.18.54 | 2026-12-18 17:31 | AlexChu | TG-34. Assistant tự thao tác theo trạng thái thực tế trong một phiên trình duyệt của ticket. |
| v1.18.53 | 2026-12-18 13:58 | AlexChu | TG-34. Hướng dẫn Assistant tra tài liệu và test-generator trước cả kịch bản chỉ xem. |
| v1.18.52 | 2026-12-18 11:43 | AlexChu | TG-34. Assistant tự chọn công cụ trong từng lần xử lý và xem kết quả quan sát trước khi đăng. |
| v1.18.51 | 2026-12-18 10:32 | AlexChu | TG-34. Chọn tài liệu theo yêu cầu, tiếp tục đọc sau gián đoạn và đổi cách kiểm khi tra mã thất bại. |
| v1.18.50 | 2026-12-18 09:40 | AlexChu | TG-34. Assistant chọn công cụ theo yêu cầu và kết quả từng bước. |
| v1.18.49 | 2026-12-18 09:10 | AlexChu | TG-07. Assistant phân loại theo Markdown, Listener đối chiếu nguồn và quyền trước khi ghi. |
| v1.18.48 | 2026-12-18 00:05 | AlexChu | TG-34. Assistant chủ động đọc thư mục và kiểm đối tượng Feedback cùng từng ảnh. |
| v1.18.47 | 2026-12-17 22:20 | AlexChu | TG-34. Bàn giao thư mục theo phân loại, giữ riêng ảnh gốc Telegram cho việc nhận diện màn hình. |
| v1.18.46 | 2026-12-17 19:50 | AlexChu | TG-34. T4. Cho phép tra mã rồi kiểm giao diện cùng phân hệ. Lưu kết quả từng bước và chỉ cập nhật một lần cho mỗi phiên bản. |
| v1.18.45 | 2026-12-17 19:02 | AlexChu | TG-34. Gắn lệnh với phiên bản công cụ và hướng dẫn đã kiểm. |
| v1.18.44 | 2026-12-17 18:30 | AlexChu | TG-34. Tách hướng dẫn QA theo từng bước, dùng chung danh mục công cụ cho kiểm mã và kiểm giao diện. |
| v1.18.43 | 2026-12-17 17:42 | AlexChu | TG-34. GĐ1 tạo và bổ sung ticket trực tiếp. Assistant QA chọn kiểm mã ở GĐ2 sau khi xác minh biên nhận. |
| v1.18.42 | 2026-12-17 | AlexChu | TG-34. Kiểm liên kết Staff với đúng cửa hàng trước và sau khi đọc lịch và danh sách phiếu việc. |
| v1.18.41 | 2026-12-17 | AlexChu | TG-34. Tách phiên nhân viên và kiểm giao diện cá nhân khi chưa liên kết cửa hàng. |
| v1.18.40 | 2026-12-17 | Codex / owner AlexChu | TG-34. Kịch bản QA theo ticket và giới hạn tạo, sửa dữ liệu thử. |
| v1.18.39 | 2026-12-17 | Codex / owner AlexChu | TG-34. Assistant chọn công cụ theo yêu cầu và khả năng thực tế cho cả ba loại ticket. |
| v1.18.38 | 2026-12-17 | Codex / owner AlexChu | TG-34. Nối kho công cụ theo loại GĐ1 và kiểm quyền lưu chữ cho Task, Feedback trên issue gốc. |
| v1.18.37 | 2026-12-16 | Codex / owner AlexChu | TG-34. Lưu dữ kiện Bug từ Listener, kiểm phạm vi và hạn mức, ghi nhận nguồn của kịch bản trước khi chụp và đăng ảnh. |
| v1.18.36 | 2026-12-16 | Codex / owner AlexChu | TG-18, TG-34. GĐ1 giữ nguyên phần GĐ2 khi làm mới ticket. GĐ2 xác minh riêng phần đã đăng và dùng quyền đọc mới khi thử tải lại ảnh. |
| v1.18.35 | 2026-12-15 | Codex / owner AlexChu | TG-34. Nối một Bug và một lần bổ sung trong môi trường mô phỏng. Hiển thị lý do chờ trong Admin. |
| v1.18.34 | 2026-12-15 | Codex / owner AlexChu | TG-24 và TG-25. Ghi nhận cách xử lý khi mất liên lạc với trình soạn thảo trong bản thử. |
| v1.18.33 | 2026-12-15 | Codex / owner AlexChu | TG-24, 25, 34. Đối chiếu ảnh bổ sung, hạn mức và điều kiện chuyển bảng trong bản thử trước T5. |
| v1.18.32 | 2026-12-15 | Codex / owner AlexChu | TG-24, 25, 31, 34. Trình đính tệp qua Playwright và hành trình chỉ đọc trong Admin. Bản cách ly. |
| v1.18.31 | 2026-12-15 | Codex / owner AlexChu | TG-24, 25, 31, 34. Kiểm biên nhận tệp và ticket trong bản cách ly T4.A. Giữ nguyên dịch vụ đang chạy. |
| v1.18.30 | 2026-12-15 | Codex / owner AlexChu | T3.M3 diễn tập đổi thẻ hoặc lọc tại chỗ, xác minh ảnh và khôi phục có kiểm soát. Chưa mở vận hành. |
| v1.18.29 | 2026-12-15 | Codex / owner AlexChu | T3.M2 thử bổ sung theo từng mục tiêu và tạo một bản xem trước. Kiểm quyền, nguồn, phiên bản và trường hợp cần quan sát giao diện. Mặc định tắt. |
| v1.18.28 | 2026-12-15 | Codex / owner AlexChu | Bản thử T3.M1 lập kịch bản theo từng mục tiêu từ phân loại GĐ1. Giữ một chủ đề khi có bổ sung đã đối soát. Mặc định tắt. |
| v1.18.27 | 2026-12-14 | Codex / owner AlexChu | Bản xem trước nội bộ giữ cả kết quả kiểm tra trên giao diện khi tin bổ sung có phần phân tích mã giống lần trước. Kiểm đúng ticket, lượt và cặp ảnh sau khi đọc. Nếu thông tin thay đổi giữa chừng, giữ lại để đối soát. Chưa cho phép đăng từ bản thử. |
| v1.18.26 | 2026-12-14 | Codex / owner AlexChu | Khi thử năm tình huống với dữ liệu mẫu, chỉ cho xem cặp ảnh sau khi xác minh đúng lượt, vai và kịch bản. Nếu mất phản hồi sau khi lưu, cần kiểm lại biên nhận của lượt cũ. Giữ ticket chờ đối soát và chưa gửi ảnh. |
| v1.18.25 | 2026-12-14 | Codex / owner AlexChu | Thử năm tình huống ở trang đặt lịch và lịch nhân viên bằng dữ liệu mẫu. QA đối chiếu tin báo, vai trò, thao tác và phiên bản mã. Nếu thiếu căn cứ, giữ lại để kiểm tra. Chỉ ghi nhận hiện tượng sau khi kiểm cả cặp ảnh. Chưa kết luận lỗi nghiệp vụ hoặc gửi lên ticket. |
| v1.18.24 | 2026-12-14 | Codex / owner AlexChu | Khi nhân viên báo lỗi ở đơn hàng, đối chiếu phần cụ thể với màn chứa. Phân biệt xem thẻ đã cấp, dùng điểm và xem trạng thái máy thanh toán. Nếu thiếu thao tác hoặc căn cứ từ hai tệp, giữ ở bước QA. Chưa cấp quyền nghiệp vụ. |
| v1.18.23 | 2026-12-14 | Codex / owner AlexChu | Bản nháp Webapp tách vòng quay Cộng đồng khỏi Lucky Rewards tại POS. Kiểm riêng chủ tiệm, nhân viên và khách. Giữ ca khách ở QA vì mở màn có thể tự liên kết hồ sơ. Tìm kiếm App bỏ qua gợi ý backend riêng của Webapp. Chưa cấp quyền chạy. |
| v1.18.22 | 2026-12-14 | Codex / owner AlexChu | Khi một màn có nhiều chức năng, QA cần biết người báo đang dùng phần nào. Đối chiếu riêng vai, thao tác và trích dẫn mã của đánh giá OneQR, danh sách dịch vụ trong báo giá và nút trợ lý chủ tiệm. Giữ nháp khi thiếu căn cứ. Chưa cấp quyền chạy. |
| v1.18.21 | 2026-12-14 | Codex / owner AlexChu | Bổ sung bản nháp nội bộ cho QA khi kiểm báo lỗi Webapp. Câu hỏi giúp xác định màn hình, thao tác và căn cứ nghiệp vụ. Giữ riêng kết luận đọc mã nguồn, chưa tự chạy hoặc gửi bản nháp. |
| v1.18.20 | 2026-12-14 | Codex / owner AlexChu | Khi đối chiếu báo lỗi, phân biệt danh sách ứng dụng, Tin nhắn và Community của khách với mã cửa hàng. Nếu màn có thể tự liên kết hồ sơ, giữ kết quả để QA kiểm trước khi chọn kịch bản. Quyền chạy và đăng ticket giữ nguyên. |
| v1.18.19 | 2026-12-14 | Codex / owner AlexChu | Khi tiếp nhận phản ánh tại quầy nhân viên, chỉ ưu tiên màn hình theo tab nếu đường dẫn ghi đúng một tab cụ thể. Giữ gợi ý cho màn hình thứ hai khi tin nhắn có nhiều đường dẫn. Quyền chạy và đăng ticket giữ nguyên. |
| v1.18.18 | 2026-12-14 | Codex / owner AlexChu | Khi xem trước kịch bản Webapp, chỉ chọn màn chủ cửa hàng hoặc nhân viên đúng với vai đang dùng. Giữ lối vào công khai cho lời mời nhân viên. Nếu sai vai thì chưa chọn kịch bản. Quyền chạy và đăng ticket giữ nguyên. |
| v1.18.17 | 2026-12-14 | Codex / owner AlexChu | Khi đối chiếu CodeGraph, tính cả tệp controller đã khai báo của BE và bỏ qua liên kết chưa xác minh. Giữ nguyên quyền truy cập và quyết định xử lý ticket. |
| v1.18.16 | 2026-12-14 | Codex / owner AlexChu | Phân biệt tab và mục của Webapp khi tìm mã nguồn. Thêm bản xem trước module cho QA trong môi trường cách ly. |
| v1.18.15 | 2026-12-12 | Codex / owner AlexChu | TG-30 và TG-34 dùng phiên Admin hiện tại cho Kiểm tra khả dụng. Lưu và quay về vẫn xác nhận lại mật khẩu. |
| v1.18.14 | 2026-12-12 | Codex / owner AlexChu | TG-30 cho phép model chính Assistant qua Codex App Server và mức suy luận có hiệu lực từ lượt mới sau khi Owner chạy thử và lưu thành công. |
| v1.18.13 | 2026-12-12 | Codex | TG-30 và TG-34 ghi cặp model dự kiến cho từng luồng, điều kiện chạy thử và lưu, quyền của tiến trình thử, khóa OAuth và thao tác quay về. Cập nhật truy vết và dấu vân tay của bản sửa Admin đã qua review chức năng. |
| v1.18.12 | 2026-12-11 09:50 | Cursor / owner AlexChu | Hòa nhập CodeGraph GĐ 1 sau PR #47: cập nhật danh mục runtime, trigger quan sát và dấu vân tay. |
| v1.18.11 | 2026-12-10 18:42 | Codex / owner AlexChu | TG-30 phân biệt hết giờ khi chờ nhà cung cấp và hết ngân sách cục bộ. Runbook thêm cổng synthetic riêng cho PR-2. Làm mới dấu vân tay runtime. |
| v1.18.10 | 2026-12-09 02:03 | Codex / owner AlexChu | TG-30 cập nhật xử lý lỗi hạ tầng trong lượt sửa phản hồi và điều kiện bằng chứng của cổng replay. Làm mới trace và dấu vân tay runtime. |
| v1.18.9 | 2026-12-08 23:07 | Codex / owner AlexChu | TG-30 cập nhật điều kiện nhận ảnh của cả ca, thời điểm tính lượt App Server, mã cổng phiên và tiêu chí chọn mẫu replay sau GATE 0b. Làm mới danh mục và dấu vân tay runtime. |
| v1.18.8 | 2026-12-08 20:56 | Codex / owner AlexChu | TG-30 ghi luồng Assistant qua App Server, consent, chờ lỗi hạ tầng, ưu tiên quota, provider từng lần gọi và điều kiện replay. Cập nhật danh mục và dấu vân tay runtime PR-2. |
| v1.18.7 | 2026-12-08 | Codex / owner AlexChu | TG-30 và TG-34 ghi lựa chọn mức suy luận cho Code Repro, chạy thử và quay về theo cặp, giới hạn dữ liệu và thông tin công khai trong nhật ký. Cập nhật danh mục và dấu vân tay runtime. |
| v1.18.6 | 2026-12-07 23:50 | Codex / owner AlexChu | TG-30 và TG-34 ghi đích dữ liệu, danh sách model đã duyệt, luồng đổi/quay về từ Admin, fallback về cấu hình và ID công khai trong audit/notice. Cập nhật danh mục và dấu vân tay runtime. TG-34 đọc lại danh sách và mặc định theo ca, bổ sung cách lưu lại model mặc định khi lựa chọn đã ra khỏi danh sách. Cập nhật dấu vân tay runtime. TG-34 ghi điều kiện từ chối chạy thử khi App Server đang hoạt động hoặc truy vấn lỗi, cùng khoảng chồng lấn Owner chấp nhận. Cập nhật dấu vân tay runtime. Nút lưu lại mặc định hiện cho cả lựa chọn model `bad_format` và `unreadable`, kể cả khi danh sách chỉ còn một model; truy vấn App Server đang bận tính cả phiên đang khởi động, đang dừng hoặc đang nạp lại. Cập nhật dấu vân tay runtime. |
| v1.18.5 | 2026-12-07 | Codex / owner AlexChu | #221, TG-34. Bước 1 tìm trên cả ba target và dùng nền tảng nêu trong tin để phân xử khi bằng điểm. Nâng ngưỡng so khớp dấu cho từ khóa một tiếng lên 50% số từ tiếng Việt trong tin. Cập nhật dấu vân tay runtime. |
| v1.18.4 | 2026-12-07 | Codex / owner AlexChu | Sửa lỗi bước kiểm tra tài khoản OAuth Codex trên gw-01 khiến yêu cầu lưu chuyển sang chờ đối soát. Dấu vân tay runtime giữ nguyên vì unit `tg-triage-secretd.service` và các test đã sửa nằm ngoài danh mục kiểm tra. |
| v1.18.3 | 2026-12-07 | Codex / owner AlexChu | #221: che dãy số trong câu tìm, làm rõ mã lỗi khóa ngoài hợp đồng và cập nhật dấu vân tay runtime. |
| v1.18.2 | 2026-12-07 | Codex / owner AlexChu | #221: cập nhật TG-32 và TG-34 về nhật ký câu tìm và lý do từ chối, hợp đồng phản hồi, giới hạn lệnh App Server, phân trang và điều kiện dừng bước 1. Cập nhật dấu vân tay runtime. |
| v1.18.1 | 2026-12-07 | Codex / owner AlexChu | TG-31, TG-32 và TG-34 cập nhật xử lý escape, bước đọc code của Listener và dấu vết trong Nhật ký lượt. |
| v1.18.0 | 2026-12-05 | Codex / owner AlexChu | TG-31, TG-34 dùng Evidence tóm tắt, giữ mẫu ticket và đối soát biên nhận lịch sử. |
| v1.17.0 | 2026-12-05 13:52 | Codex / owner AlexChu | W2-F: thêm TG-34 và trace triển khai, làm rõ phạm vi O9/O10 trong TG-31, cập nhật mốc T4 trong TG-18 và liên kết QA P3. |
| v1.16.63 | 2026-11-26 | Codex / owner AlexChu | #3018, TG-05 và TG-18. Hợp nhất tra ticket gần đây với kéo cha F2. Giữ mốc và danh sách ứng viên theo lô gốc, tính danh sách vào ngân sách gói thử và giữ nguyên tin cha khi bổ sung hoặc hỏi rõ. |
| v1.16.62 | 2026-11-25 | Codex / owner AlexChu | #3018 vòng 8: chạy lại lô gốc nếu gói kéo không giữ được tín hiệu đùa hoặc tin đích Reply. Tin đích không giới hạn tuổi. Bỏ trường `mood_examples` khỏi payload decide có tin kéo. |
| v1.16.61 | 2026-11-25 | Codex / owner AlexChu | #3018 vòng 7: giữ tín hiệu nhóm đang đùa và ưu tiên tin đích của mọi Reply gốc khi kéo cha. Xử lý nhóm BLOCKED qua guard khi chuyển sang propose. |
| v1.16.60 | 2026-11-25 | Codex / owner AlexChu | #3018 vòng 6: khôi phục tin gốc khi chuyển sang `propose` với checkpoint kéo chưa thực thi, áp nguyên văn J4 Owner duyệt, chặn Reply có link P1 và đọc tin giữa cha với Reply trong 24 giờ. |
| v1.16.59 | 2026-11-25 | Codex / owner AlexChu | #3018 vòng 5: chỉ bật `parent_pull` ở `decide`, thêm hướng dẫn J4 xét F2 trên các Reply mới và làm rõ anchor theo ID nhỏ nhất trong `source_keys`. |
| v1.16.58 | 2026-11-25 | Codex / owner AlexChu | #3018 vòng 4: giữ F2 cho tin gốc trong propose, chặn Reply tự khớp F1/F7/F3 kích hoạt kéo, giữ F6 khi trợ lý không nhận lô, thêm runbook đối soát và đếm riêng lượt bị thay thế. |
| v1.16.57 | 2026-11-25 | Codex / owner AlexChu | #3018 vòng 3: chỉ ưu tiên kéo trước F6 ở `decide`, không kéo khi chính tin cha bị bộ lọc loại, giữ dấu riêng khi POST chưa rõ kết quả, lưu lần chạy lại không kéo và đánh dấu lượt bị thay thế. |
| v1.16.56 | 2026-11-24 15:59 | Codex / owner AlexChu | #3018 vòng 2: ưu tiên xét kéo trước F6, lọc từng ứng viên và xử lý lại lô gốc khi gói kéo lỗi. Sửa claim và recovery để tin cha chỉ chuyển vào issue đã tạo. Thêm PP9–PP11 và test worker ở mặc định 60/120 giây. |
| v1.16.55 | 2026-11-24 10:39 | Codex / owner AlexChu | #3018: thêm `parent_pull` J1–J6 và PP1–PP8. Chỉ đưa tin cha F2 cùng ảnh vào ticket khi nhóm của tin Reply ra READY. Đổi mặc định gom lô thành 60 giây yên lặng và tối đa 120 giây kể từ tin đầu. |
| v1.16.55 | 2026-11-23 16:57 | Codex / owner AlexChu | #3018, TG-18. Bổ sung ứng viên từ cùng chat vào lượt phân loại đầu tiên, kèm đặc tả xác minh trước khi ghi. |
| v1.16.54 | 2026-11-23 15:12 | Codex / owner AlexChu | Hotfix #3018, case 152. F6 K2(b) lọc local câu xác nhận đã merge khi Reply vào tin F1 nhờ review có link PR đã lưu cùng nhóm. Thêm ca RC13–RC20 và kiểm thử `decide` và `propose`. |
| v1.16.53 | 2026-11-20 18:01 | Codex / owner AlexChu | Hotfix #3018. Owner: “Các tin bị HOLD với topic_ref (luồng cũ) sẽ gửi trợ lý để xử lý, còn workflow hiện tại không thay đổi. Bot vẫn có quyền như cũ và nhận kết quả từ trợ lý thay vì DeepSeek (luồng cũ).” Khi trợ lý bật ở chế độ live, trợ lý trích dữ kiện cho lượt ghép tin vào chủ đề đang chờ, xác nhận tin bổ sung cùng người gửi, trả lời câu hỏi trong nhóm xử lý và quét lại chủ đề HOLD. Lượt trích dữ kiện dùng GPT, Gemini rồi DeepSeek với cùng gói luật. Bot áp R1–R13, giữ quyền xử lý ticket, lịch sử câu hỏi, hạn chờ và luồng leo thang hiện hành. Công cụ đọc tin trong lượt này tra theo số tham chiếu của chủ đề. Trang quản trị hiển thị tin gốc từ cả nhóm gửi và nhóm xử lý. |
| v1.16.52 | 2026-11-20 12:04 | Codex / owner AlexChu | Nhật ký hiển thị tên model ghi nhận cho từng lần gọi. |
| v1.16.51 | 2026-11-20 11:58 | Codex / owner AlexChu | Giữ menu điều hướng ở mép phải khi chuyển màn hình và làm rõ ô chọn phạm vi xử lý. |
| v1.16.50 | 2026-11-20 09:32 | Codex / owner AlexChu | Listener Admin hiển thị các batch đang gom và liên kết từng tin với các lượt xử lý thực tế. |
| v1.16.49 | 2026-11-20 09:13 | Codex / owner AlexChu | #3028: Bổ sung bảng dữ kiện, bảng phân loại và bốn ví dụ ngắn vào gói luật rút gọn. Tra luật theo nhóm tối đa bốn mã với ngân sách riêng và thông báo khi hết lượt. Kiểm tra bản dựng yêu cầu đủ nguồn của gói rút gọn. |
| v1.16.48 | 2026-11-19 22:23 | Codex / owner AlexChu | #3022: Các script đo cache và chi phí theo cơ sở dữ liệu sử dụng của 9router vì phản hồi HTTP thiếu chi tiết cache và chi phí tính cước. Bot và trang quản trị chạy dưới tài khoản `tglistener`, không đọc được cơ sở dữ liệu này nên `cached_tokens` trên trang quản trị vẫn là 0 cho đến khi 9router trả `prompt_tokens_details`. |
| v1.16.47 | 2026-11-19 | Codex / owner AlexChu | #3018 (#3019–#3022). Quyền quyết định của trợ lý (`authority = "decide"`) mặc định tắt và chỉ bật trong chế độ live. Bộ lọc đầu vào vẫn do code quyết định và lưu vết từng phép kiểm. Mỗi gói tin có một dòng nhật ký phân loại, các lượt liên quan nối thành một mục nhật ký. Trang quản trị hiện tối đa 50 lượt gần nhất trong mỗi mục. Code kiểm dữ kiện, nguồn và quyền trước khi thực thi. Lỗi kiểm tra không sửa được giữ ở HOLD kèm mã lý do. Gemini, GPT và DeepSeek dùng cùng gói luật và công cụ chỉ đọc. Gói có ảnh đi qua Gemini hoặc GPT. Ticket tìm thấy qua tra cứu chỉ được bổ sung (APPEND) khi đúng kho, đúng trạng thái, có bằng chứng trong lượt và đủ chắc chắn là trùng. Khi chưa đủ chắc, hệ thống xử lý theo dữ kiện và ghi `Related to #N` trong nội dung ticket mới hoặc phần bổ sung vào ticket đã xác minh qua Reply. Ở giai đoạn 1, yêu cầu ANALYZE, RELATED, LIFECYCLE_QUESTION hoặc APPEND_CLOSED từ trợ lý giữ toàn bộ gói ở HOLD với mã `guard_provenance` trước khi thực thi bất kỳ nhóm nào. STATUS vẫn gửi một thông báo chỉ đọc vào nhóm ops. Quyết định của Owner ngày 2026-11-19 cho phép dùng ticket đã đọc bằng `get_ticket` hoặc tìm qua tra cứu trong cùng lượt làm bằng chứng cho APPEND. Code bỏ tham chiếu thiếu bằng chứng cùng kho và ghi lý do. Số xuất hiện ở nhiều kho hoặc chỉ xuất hiện ngoài kho cấu hình không chứng minh được APPEND hay tham chiếu. #3028 bổ sung `pack_mode = "core"` cho chế độ decide, mặc định dùng `"full"`. Trợ lý nhận phần cốt lõi và chỉ mục mỗi lượt, dùng công cụ chỉ đọc `get_rule` để tra chi tiết và ví dụ khi cần. Mỗi mục tra tối đa 8 KiB UTF-8 và được ghi nhật ký công cụ. Phần cốt lõi và tài liệu tra cứu dùng chung một fingerprint. Owner chỉ bật core khi replay cho thấy giảm ít nhất 50% token đầu vào và mức khớp trạng thái, quyết định tạo ticket và mẫu không giảm. Các bản thảo luật và gói lời nhắc chờ Owner duyệt. |
| v1.16.46 | 2026-11-19 11:15 | Codex / owner AlexChu | #2999 (#3000–#3002): Trang quản trị chỉ đọc theo dõi theo thời gian thực đầu vào, thinking và công cụ, đề xuất của trợ lý và quyết định của code. Lưu thinking và đầu ra của từng lần gọi mô hình cùng kết quả công cụ theo thời hạn lưu giữ. Dịch vụ quản trị chạy riêng, chỉ truy cập qua Tailscale và yêu cầu đăng nhập. Bot giữ nguyên hành vi khi chưa cấu hình dịch vụ quản trị. Với 10 lần gọi mô hình (tối đa 3 × 64 KiB/lần) và 8 lượt dùng công cụ (tối đa 80 KiB/lượt), dữ liệu chi tiết có thể chiếm khoảng 2,6 MB mỗi lượt phân loại. Hai tuyến mô hình có giới hạn riêng và có thể thêm một lần gọi dự phòng, nên trần bảo thủ cho dữ liệu chi tiết là khoảng 4,8 MB, chưa tính chi phí lưu trữ SQLite. Mặc định giữ 90 ngày. Theo dõi dung lượng cơ sở dữ liệu sau triển khai. |
| v1.16.45 | 2026-11-18 | Codex / owner AlexChu | #2917: nối trợ lý có công cụ vào bước trích dữ kiện qua 9router cục bộ: Gemini flash-medium → GPT (dùng lại kết quả tra cứu) → DeepSeek một lượt không công cụ; gói có ảnh không bao giờ sang DeepSeek. Code vẫn quyết định trạng thái và mẫu. Mặc định tắt: config hiện tại chạy y hệt bản trước. Chế độ shadow chỉ ghi classification_runs/tool_calls, không ghi GitHub, không gửi Telegram, không đổi trạng thái; live chỉ bật khi `mode = "live"` và có key. Mỗi lượt tối đa 8 lần tra cứu, hạn 180 giây; một lượt chạy một lúc, tối đa 20 lần gọi/phút, hàng đợi 200, sau sự cố nhả 1 gói/20 giây. Lỗi hạ tầng không trừ lượt thử, chờ tối đa 24 giờ; lỗi model trừ lượt, 3 lần thì leo thang. Key router đọc từ file, không bao giờ in. P8 qua 9router thật: 27/27, cả 27 ca do Gemini trả lời. Chưa deploy. |
| v1.16.44 | 2026-11-18 | Codex / owner AlexChu | #2916: bảy công cụ tra cứu chỉ đọc; giới hạn kho/chat/lô ảnh, tối đa 40 tin, nội dung ticket 4 KB và 8 lần gọi. Kết quả bọc dữ liệu chưa tin cậy, không làm theo chỉ dẫn trong tin/ticket; ghi classification_tool_calls kể cả lần bị từ chối, lỗi ghi không chặn tra cứu. Token GitHub tùy chọn, không công bố bí mật; thêm cấu hình và kiểm thử phạm vi, giới hạn, prompt injection, lỗi lưu trữ. Cập nhật trace/hash bốn module mới và config. Chưa nối vào phân loại (#2917), chưa deploy. |
| v1.16.43 | 2026-11-18 | Codex / owner AlexChu | #2915: gói quy tắc trợ lý tập hợp nguyên tắc chung và các quy tắc quyết định hiện hành, có mã nhận diện nội dung (fingerprint). Khi bật rules mode, bot ghi mã này trong log khởi động, kết quả check-config và từng lượt phân loại (classification_runs.rules_version); không nạp gói thì trường này là NULL. Bot từ chối khởi động nếu gói thiếu, bị sửa hoặc không còn khớp nguồn quy tắc/nguyên tắc; sau khi cập nhật nguồn, dựng lại bằng python scripts/build-assistant-pack.py và kiểm tra bằng --check. Wheel chứa cả nguyên tắc và gói đã dựng; Git giữ xuống dòng LF, còn bộ nạp và lệnh kiểm tra chấp nhận BOM/CRLF/CR mà không đổi mã nhận diện. Chưa triển khai production. |
| v1.16.42 | 2026-11-18 | Codex / owner AlexChu | #2931: cổng kiểm tra lúc khởi động không còn dừng khi lịch sử vượt 1.000 dòng. Trước đây, khi bảng có trường JSON (ví dụ rules_decisions, rules_batch_groups) vượt 1.000 dòng hoặc 8 MiB tổng, gate coi là chưa kiểm xong và dừng dịch vụ (dự kiến khoảng 06/12/2026 trên gw-01). Nay gate đọc lần lượt toàn bộ lịch sử bằng cursor SQLite ở bốn nhóm kiểm tra: dữ liệu JSON của các bảng, bằng chứng topic CHAT đã đóng, liên kết biên nhận/review với plan, và câu hỏi/trả lời lifecycle. Không giới hạn số dòng hoặc tổng dung lượng, nhưng vẫn giữ trần 256 KiB cho từng giá trị JSON và không nạp toàn bộ plan vào bộ nhớ (chỉ giữ mã hash và danh sách nguồn cần đối chiếu). Mọi điều kiện chặn và mã lỗi giữ nguyên: dòng JSON sai, sai kiểu, quá cỡ hoặc biên nhận không khớp vẫn dừng dịch vụ dù nằm ở bất kỳ vị trí nào. Lệnh báo cáo legacy-preflight giữ nguyên giới hạn 1.000 dòng và kết quả như cũ. Các giới hạn 1.000 dòng còn lại trên đường khởi động: trạng thái tạm thời (source-followup PLANNED; checkpoint RESERVED/AMBIGUOUS), autonomous_plans cũ đã ngừng ghi, và danh sách tin pending chưa có chủ (LIMIT 1001). Danh sách tin pending chưa có chủ có gồm cả nguồn pending_review của topic CHAT đã đóng, vốn tăng dần theo lịch sử (gw-01 hiện có 1), nên cần ticket theo dõi riêng. Kiểm thử: 1.000/1.001/10.000 dòng hợp lệ đều qua; dòng lỗi ở vị trí 1.500 và 10.000 vẫn chặn; 1.001 và 5.000 nhóm DONE với schema production có bảng biên nhận; khôi phục code cũ làm đỏ các ca qua. Chưa triển khai production. |
| v1.16.41 | 2026-11-18 | Claude / owner AlexChu | Đính chính nguyên nhân #2914 theo dữ liệu gw-01: bản 57f4047 đã ghi classification_runs bình thường (9 dòng phase=extract từ 07:40 đến 10:47 ngày 18/11, khớp 9 lượt gọi DeepSeek). Bảng trống tối 17/11 là do từ lúc deploy 18:50 đến 07:40 không có tin nhắn nào, không phải do quyết định sớm. Hotfix v1.16.40 vẫn giữ: bù dòng phase=early còn thiếu so với TG-32 và bỏ cảnh báo giả lúc khởi động (đã xác nhận trên production sau deploy b3ca0bd lúc 10:50). Dòng phase=early chưa thấy trên production vì sau deploy chưa có tin bị lọc sớm. Chỉ sửa tài liệu. |
| v1.16.40 | 2026-11-18 | Codex / owner AlexChu | Hotfix #2914 sau GATE 0b: quyết định sớm trong process() bỏ qua evaluate_batch nên không được ghi, trái TG-32 (đính chính ở v1.16.41: đây không phải nguyên nhân bảng trống trên production); thêm đúng một lượt phase=early, không gọi model, chỉ IDs, proposal NULL. Cảnh báo transaction là maintenance ở sweep đầu nhìn thấy UPDATE khởi tạo, không phải lượt phân loại; maintenance nay trở về yên lặng khi transaction mở. Giữ hàng đợi tối đa 500 lượt làm phòng vệ, INFO số lượt chờ có giới hạn tần suất, FIFO khi an toàn và thử flush trước đóng Store. Lỗi riêng từng dòng thì bỏ dòng có cảnh báo đếm/tên lớp, tiếp tục dòng sau; lỗi lưu trữ giữ dòng chờ nhưng không chặn retention/backfill. Không commit/rollback transaction của bên gọi, không đổi quyết định, return hay ngoại lệ. Overflow bỏ lượt cũ nhất; bộ nhớ chờ không bền qua restart. Kiểm thử hồi quy qua Store/Pipeline/enqueue/process thật cho lời xã giao và câu hỏi, không lặp sau sweep; startup không WARNING, poison row, shutdown, A/B và byte-identity. Các phép chèn UPDATE thủ công được ghi rõ là kiểm thử phòng vệ. Cập nhật trace/hash runtime. Chưa deploy hotfix. |
| v1.16.39 | 2026-11-17 | Codex / owner AlexChu | #2914: thêm classification_runs và classification_tool_calls; một dòng mỗi lần đánh giá rules, proposal chỉ gồm cấu trúc/IDs, tổng usage và fallback. Ghi best-effort, không commit transaction khác, không đổi quyết định bot; phân biệt evaluation với execution, không ghi nhánh unread-document/classic. Thêm retention riêng qua assistant.retention_days, backfill ticket_ref hằng giờ và usage-daily chỉ đọc. Registry không khai báo json_fields/status/enum để lịch sử trên 1000 dòng không chặn startup; không sửa bug #2931. Trace thêm classification_log.py và cập nhật hash runtime đã đổi; kiểm thử privacy, failure isolation, Pipeline A/B, retention, CLI và gate 1001 dòng. Sau review: chọn cùng run_ids theo thứ tự khi dọn retention, phân biệt topic refs trong fingerprint, chuẩn hóa token không hợp lệ về 0, dùng mặc định khi thiếu assistant config, chỉ lưu cấu trúc tham số tool. Vòng 2: đo latency bằng store.clock để đồng hồ giả cố định tạo dòng giống nhau; truyền topic chứa refs khi pending merge nằm trong batch Turn, giữ đúng topic_id và fingerprint mà không đổi Turn/budget. Chưa deploy. |
| v1.16.38 | 2026-11-16 | Codex / owner AlexChu | Round 2 (#2178): chuyển transport và model-lock dùng chung sang `agentfleet-common==1.0.0` tại AgentBuilder, `PROTOCOL = 1`; listener giữ `thinking_transport`. Gỡ hai bản sao local, chuyển pure-module tests và giữ integration tests; thêm kiểm tra packaging/version/protocol. Runtime inventory 60→58, làm mới hash 5 file runtime và fingerprint; mọi trace symbol còn tồn tại. Hành vi model/lock/error không đổi; wheel common phải có trong cache offline và venv trước khi deploy listener. |
| v1.16.37 | 2026-11-16 | Claude / owner AlexChu | Ranh giới repo theo yêu cầu Owner (“gỡ trước các phần cho phép”): repo chỉ giữ tính năng log ticket. Gỡ hợp đồng AgentFleet console: `receipt.py` (`agentfleet-ready.json`), `console_revision`, file tổng hợp `agentfleet-usage.json` trong `usage.py`; vẫn ghi `model_usage` và giá. Gỡ 7 tài liệu `worker-agent-fleet-1_*` khỏi repo, `legacy_documents` để trống. Runtime inventory 61→60, hash `usage.py`/`telegram_io.py`/`config.py` làm mới. Hành vi log ticket không đổi; chưa deploy, cần phiếu preflight mới. Hash khớp không thay review ngữ nghĩa của người. |
| v1.16.36 | 2026-11-12 | Codex / owner AlexChu | Sự cố gw-01 08:49 +07: nguồn NEED_INFO còn `pending_review` sau khi chủ đề hết 7 ngày thành `EXPIRED`, khiến cả bản mới và rollback dừng ở startup barrier. Owner: “Duyệt sửa gate (Recommended)”. Gate chỉ coi nguồn `pending_review` của chủ đề `EXPIRED` là đã xong khi `github_called_at`, `issue_number`, `issue_url` đều NULL; nhận cả binding lô CLOSED/WAITING đã hoàn tất. Không sửa `expire_due`, schema hay dữ liệu cũ; binding ESCALATED khác của cùng nguồn vẫn cần thông báo escalation đã gửi, không được dùng EXPIRED để miễn điều kiện này. Q5 bổ sung EXPIRED, thay thế giới hạn EXPIRED trong ghi chú lịch sử v1.16.16. Regression `ExpiredStartupGuardTests`: NEED_INFO thật → `expire_due` với đồng hồ tiến 7 ngày → gate chỉ đọc → Pipeline + sweep không model/notice/GitHub; tin mới cùng sender, các ca không được miễn, binding lỗi và notice chưa rõ; mixed EXPIRED/ESCALATED chỉ qua khi có đúng thông báo escalation đã gửi. Trace runtime `rules_pending_store.py` được làm mới; test/review/offline DB/installed/live là bằng chứng riêng. |
| v1.16.35 | 2026-11-11 | Codex / owner AlexChu | Owner “Sửa thêm vòng 7”: questions v8 SF4, examples v20 SF30–SF34. Gate chỉ đọc chặn plan followup không thể replay; ambiguity dừng worker ngay, lỗi completion được quarantine trước RulesHalt. Plan khỏe vẫn recovery, các batch khác đối chiếu HEAD. Fingerprint mismatch chỉ worker/sweep vì gate không nhận RulesSnapshot; TG-05/TG-12/TG-27 ghi giới hạn và inspection bằng công cụ hiện có, chưa có CLI repair plan. Không sửa telegram_io/legacy_preflight hoặc schema; trace/hash và test mapping cập nhật. |
| v1.16.34 | 2026-11-11 | Codex / owner AlexChu | Review vòng 5: bàn giao checkpoint cho cả HOLD, không retry kép; cô lập replay sau expiry/HOLD và nhường queued cho worker; cửa sổ theo received_at; DONE trả stored result trước fingerprint. Mặc định team mention T3–T4 không confirmation chờ Owner xác nhận. questions v7, examples v19 SF1–SF29 có ánh xạ ID/test rõ; test nhiều sweep đối chiếu sender khác và crash/recovery. Không đổi schema, pending logic bên trong batch hoặc ops reply. Trace/hash cập nhật. |
| v1.16.33 | 2026-11-11 | Codex / owner AlexChu | Review vòng 4: questions v6 SF1–SF5, states v5 tham chiếu đủ SF1–SF4, examples v18 SF1–SF24. Không nối STATUS/ANALYZE/lifecycle; mở MEDIA_ONLY nhưng bắt buộc mọi pixel ảnh trần có trong confirmation; loại document, dùng rules.COMMAND. Checkpoint riêng trước model và transaction link/replay trên bảng sẵn có, không đổi schema. TG-06 ghi trần hai turns 6 attempts/80 giây; TG-15 ghi diễn giải ảnh cần Owner xác nhận. Test readonly, vision/upload, crash/replay/rollback và coverage ví dụ. Không sửa lỗi ops L1 CHAT ngoài scope. Trace/hash runtime cập nhật. |
| v1.16.32 | 2026-11-11 | Codex / owner AlexChu | Owner: “Cùng người + model xác nhận”; “30 phút”; “Duyệt, chạy tiếp”. TG-05 thêm ngoại lệ nối tin đơn không Reply vào đúng một OPEN NEED_INFO topic sau model xác nhận; TG-12 giữ lịch sử hỏi, không lặp fallback. `questions.md` v5, `states.md` v4, `examples.md` v17; source_followup SF1–SF3, limit followup_window_minutes và ca SF1–SF9. Không đổi batch nhiều tin, ops L1–L4, APPEND/lifecycle. Rules fingerprint đổi; trace runtime cập nhật cho decision_rules, rules_pending_store, rules_intake; test_source_followup dùng fake, không network. |
| v1.16.22 | 2026-11-06 | Claude / owner AlexChu | Owner: “Duyệt cả ba”. `readiness.md` v7 bảng `chat_only` C1–C4 (khóa hash) + `chat_words` (5 nhóm, 52 từ) ⇒ luật `F4` trước model; `facts.md` v5 bước N6 (khóa hash) + 12 cụm `work` chung chung; `examples.md` v8 `chat_cases` CC1–CC12, G11 đổi thành chung chung, thêm G12–G15. Code `decision_rules.py` (`normalize`, `chat_only_text`), `rules_intake.py` (`_local_rule` F4). Review GATE 0b CHANGES_REQUESTED (ghi rõ bỏ giùm/giúp khỏi N6, câu rủi ro cũ mâu thuẫn, câu hỏi có `?` bị F4 nuốt) đã sửa: C3 thêm điều kiện không có `?`, CC13–CC14. Rules fingerprint đổi. Test `RulesChatOnlyTests`, `test_chat_*`, `test_normalize_*`. Không đổi R1–R13, F1–F3, prompt model. |
| v1.16.23 | 2026-11-09 | Claude / owner AlexChu | Owner: “cập nhật thêm context đùa giỡn dựa trên bối cảnh chung trên group để tránh log ticket sai” (live #118, #119). `readiness.md` v8 bảng `banter_only` B1–B5 (khóa hash) + `banter_signals` ⇒ luật `F5` trước model; `facts.md` v6 mục 5 hướng dẫn model đọc `read_only_context`; `examples.md` v9 `banter_cases` BC1–BC8. Code `decision_rules.py` (`has_laugh`, `banter_text`, `banter_context`), `rules_intake.py` (`_local_rule` F5, `_banter_history`). Rules fingerprint đổi. Test `RulesBanterTests`, `test_banter_*`. Không đổi R1–R13, F1–F4, prompt model. Giới hạn đã biết: #118 (không có dấu cười) vẫn do model quyết, không được đảm bảo. Review độc lập GATE 0b CHANGES_REQUESTED đã sửa: bỏ 😅 🙃, tin cười về sự cố không tính vào bối cảnh, cửa sổ 15 phút, thêm từ `vấn đề` không dấu/viết tắt/tiền, BC9–BC12, log cảnh báo khi không đọc được lịch sử. Owner đã duyệt: “Duyệt F5” (2026-11-09). Trace runtime: hash `decision_rules.py`, `rules_intake.py` cập nhật theo bản này.
| v1.16.24 | 2026-11-09 | Claude / owner AlexChu | Owner: làm phương án A+B cho #118. `facts.md` v7 bảng `group_mood` (note + ví dụ X26, X27); `examples.md` v10 thêm X26, X27; `rules_extraction.py` thêm `group_mood`, `min_ago`, `laugh` vào gói tin khi nhóm đang đùa, thứ tự cắt khi quá hạn mức: ví dụ, tin context, `group_mood`; `decision_rules.py` thêm `banter_stats`, `mood_note`, `mood_examples`. Rules fingerprint đổi; trace runtime cập nhật hash `decision_rules.py`, `rules_extraction.py`. Test `RulesGroupMoodPacketTests`, `test_group_mood_*`. Không đổi R1–R13, F1–F5, `banter_only`. Không đảm bảo bắt #118: model vẫn là người quyết.
| v1.16.25 | 2026-11-10 | Claude / owner AlexChu | Owner: “Làm sửa 1 và 2” cho #121–#123 (sau khi đọc DB live chỉ đọc). `readiness.md` v9 bảng `image_split` S1–S4 và `reply_chat` K1–K4 (cả hai khóa hash) ⇒ luật `F6`; `examples.md` v11 `reply_chat_cases` RC1–RC7, `image_split_cases` IS1–IS6 (tự kiểm lúc nạp). Code `decision_rules.py` (`foreign_bare_images`, `reply_chat_match`), `rules_intake.py` (`_split_foreign_images`, `_chat_reply_ids`, `_local_rule` F6). Rules fingerprint đổi; trace runtime cập nhật hash `decision_rules.py`, `rules_intake.py`. Test `RulesReplyChatAndImageSplitTests`, `test_reply_chat_*`, `test_image_split_*`. Không đổi R1–R13, F1–F5. Chưa review độc lập; chưa giải quyết #122/#123 (một sự cố hai ticket).
| v1.16.26 | 2026-11-10 | Claude / owner AlexChu | Owner: “Làm 1 và 2” cho #125, #126. `readiness.md` v10: T3 của `team_request` chỉ xét tin nguồn của `work` (khóa hash đổi), K2 của `reply_chat` thêm trường hợp tin bot đã bỏ cuộc (khóa hash đổi); `examples.md` v12: RC8, RC9, TC13. Code `decision_rules.py` (`cited`, `reply_target_settled`), `rules_intake.py` (`_chat_reply_ids`). Rules fingerprint đổi; trace runtime cập nhật hash. Test `RulesReplyGaveUpTests`, hai test F2 mới. Chưa review độc lập; #126 chưa giải quyết (cần tín hiệu reaction hoặc vai trò).
| v1.16.27 | 2026-11-10 | Claude / owner AlexChu | Review độc lập trước deploy (CHANGES_REQUESTED) blocker B1: `reply_chat` K2(a) nhận nhầm tin `chat` chỉ đọc (ANALYZE/STATUS, dry-run). `readiness.md` v11 K2(a) chỉ nhận lý do là mã luật (khóa hash đổi); `reply_target_settled` kiểm cột lý do. Test mở rộng. Còn mở: B2 (F6 nuốt yêu cầu tính năng, bảng `vấn đề` cấm từ tả tính năng) cần Owner quyết; N1–N5 chưa xử lý.
| v1.16.28 | 2026-11-10 | Claude / owner AlexChu | Owner: “Thu hẹp F6 + N1, N4” sau review độc lập. `readiness.md` v12: K2(a) chỉ F2/F4/F5 và cả (a), (b) đều do người khác gửi (khóa hash `reply_chat` đổi); T3 của `team_request` miễn tin `intent` không `@tên` chỉ khi cùng người gửi với tin mang `work` (khóa hash đổi); `examples.md` v13: RC10, RC11. Code `decision_rules.py` (`reply_target_settled`, `REPLY_CHAT_TARGET_RULES`, `CodeFacts.sender_ids`, `cited`), `rules_intake.py` (`code_facts`). Test mới cho N1, B2, N4. Còn mở: N2 (F6(b) với người bổ sung bằng chứng cho báo lỗi bị bỏ cuộc), N3 (tách ảnh làm ticket thiếu ảnh), N5 (kiểm việc dở trước khi cài).
| v1.16.29 | 2026-11-10 | Claude / owner AlexChu | Review độc lập vòng 2 (CHANGES_REQUESTED): `code_facts` coi tin forward không có người gửi (không còn "cùng người gửi" với tin `@tên` của người forward); K2(a) với đích `F2` chỉ khi chính tin đó có `@tên`; `readiness.md` v13 (khóa hash `reply_chat`, `team_request` đổi); `examples.md` v14: RC12. TG-09 sửa câu N4 cho đúng và ghi đủ đánh đổi F6, N2, N3. Blocker còn mở cần Owner quyết: F6(b) không khớp ngoài test vì dòng `messages` không ghi `rules_hold_escalated`.
| v1.16.30 | 2026-11-10 | Claude / owner AlexChu | Owner: “Bỏ (b)” (blocker review vòng 2). `readiness.md` v14 `reply_chat` K2 chỉ còn trường hợp tin đích `F2`/`F4`/`F5` do người khác gửi (khóa hash đổi), bỏ trường hợp tin bot đã bỏ cuộc vì không khớp ngoài production và sẽ nuốt bằng chứng bổ sung (N2 đóng); `examples.md` v15: bỏ RC8, RC9. Code `reply_target_settled`. Test `RulesReplyGaveUpTests` viết lại: Reply vào tin bị bỏ cuộc đi qua model. Còn mở: N3, N5, #126.
| v1.16.31 | 2026-11-10 | Claude / owner AlexChu | Review độc lập vòng 3 (APPROVE): `_chat_reply_ids` bỏ tin đích forward (K2(a) ở `readiness.md` v15, khóa hash `reply_chat` đổi); `examples.md` v16; TG-09 ghi giới hạn hai ảnh trần của cùng một người. Điều kiện phiếu preflight theo review: N5 bắt buộc (không còn lô dở dưới fingerprint cũ), P6 Owner chấp nhận hoặc WAIVED rõ RC12, N3, #126, P8 chạy lại trên `examples.md` v16.
| v1.16.21 | 2026-11-06 | Claude / owner AlexChu | Live 6435 (group PROD): tin chỉ có link `onorca.dev` kèm ảnh xem trước bị bot hỏi lại qua R13 (model không rõ ý định, ảnh xem trước bị coi là ảnh người gửi). Owner: “Duyệt F3”. `readiness.md` v6 bảng `link_only` W1–W4 (khóa hash), `examples.md` v7 bảng `link_cases` LC1–LC11 tự kiểm lúc nạp (không gửi model); nhóm chỉ gồm tin khớp ⇒ `CHAT` luật `F3`, không gọi model; không áp cho câu trả lời nối vào chủ đề đang chờ, tin forward. Review GATE 0b APPROVED; mục nên sửa đã áp (đuôi link dừng như F1 + LC12–LC14, loại forward, test với lớp Telethon thật 1.45 xác nhận `event.photo` trả ảnh xem trước). `telegram_io`: ảnh/tệp xem trước của link không phải ảnh/tài liệu. Rules fingerprint đổi. Trace runtime `decision_rules.py`, `rules_intake.py`, `telegram_io.py`; test `RulesLinkOnlyTests`, `test_link_*`, `test_link_preview_is_neither_an_image_nor_a_document`. Không đổi R1–R13, F1, F2, prompt model. |
| v1.16.20 | 2026-11-06 | Claude / owner AlexChu | Live #115 (group PROD): hỏi cả team có dùng link Zoom không + "báo giùm em nha" thành ticket qua R10 vì model trích `work`="báo giùm em". Owner: “Duyệt + thêm ví dụ”. `facts.md` v4 thêm 6 cụm `work` chung chung (báo giùm, báo giúp, báo giùm em, báo giúp em, cho em biết, báo em biết); `examples.md` v6 thêm X25 (`question` ⇒ `CHAT` R8) và G9–G11 (ranh giới chuẩn hóa: "Báo giùm em!", "anh cho em biết" chung chung; "báo giùm em nha" không). X25 chỉ dùng cho tự kiểm của code, **không** nằm trong 9 ví dụ cố định gửi model (`rules_extraction.py`), nên ví dụ gửi model không đổi. Review GATE 0b: sửa câu sai "gửi cho model" và các mục nên sửa. Rules fingerprint đổi. Không đổi code, R1–R13, F1, F2. |
| v1.16.19 | 2026-11-06 | Claude / owner AlexChu | Live #112, #113 (group PROD): giao việc trong team ("@A qua phụ @B làm ticket…") và nhờ đồng nghiệp kiểm key staging thành ticket qua R10. Owner: “Có, là CHAT”. Thêm ở TG-09 luật local sau model `F2`: `readiness.md` v5 bảng `team_request` T1–T5 (khóa hash), `examples.md` v5 bảng `team_cases` TC1–TC10 tự kiểm lúc nạp (không gửi model); code fact `team_mention_ids` = tin không forward có `@tên` Telegram (bỏ link, `@org/pkg`, code span), rỗng khi có tin tag bot, khi nối câu trả lời vào chủ đề đang chờ hoặc khi kiểm lại recurrence; mọi tin model trích cho `intent`/`work` đều phải có `@tên` (review vòng 2). Review GATE 0b vòng 1 CHANGES_REQUESTED (B1 câu trả lời nối vào NEED_INFO, B2 forward, B3 `@` trong link/code, B4 tag ngoài tin nguồn, S1 recurrence) — đã sửa và thêm test. `bug`, `feedback`, `/task`, Reply vào ticket/câu hỏi bot và tin tag bot không đổi. Rules fingerprint đổi. Trace runtime `decision_rules.py`, `rules_intake.py`; test `RulesTeamRequestTests`, `test_team_*`. Không đổi R1–R13, prompt model, kênh ops hay reaction. |
| v1.16.18 | 2026-11-05 | Claude / owner AlexChu | Owner duyệt giới hạn request rules mode: 24.000 byte mỗi lần gọi cloud (“Duyệt 24.000 byte”, “Duyệt, làm bước 3”), chỉ tách nhóm khi quá byte (“Chỉ tách khi quá byte”), tối đa 4 phần, thêm một lượt thử lại JSON; Ollama giữ 8.000 byte và nhận request dựng lại ở 8.000; quá lớn ⇒ báo ops ngay bằng `notice.request_too_large` (câu chữ Owner đã duyệt: “Duyệt câu chữ”), không giữ im lặng. Cập nhật TG-30, trace runtime (9 file) và test `test_request_budget.py`; `rules/channels.md` lên version 5. Review độc lập GATE 0b vòng 2 APPROVED. Kèm chỉnh sửa template của Owner (2026-11-05): bỏ emoji ở tiêu đề mục và cuối câu thông báo, tiêu đề mục trong `bug.md`, `feedback.md`, `needs-human.md`, `task.md` do code tự đánh số liên tục theo các mục thực sự hiện (Owner: “cho Code tự đánh số”; review độc lập APPROVED sau khi sửa test `scripts/`); trace runtime cập nhật hash. Chưa deploy. |
| v1.16.17 | 2026-11-05 | Claude / owner AlexChu | Live #95, #111 (group PROD): nhờ review PR thành ticket qua R10 vì model đọc là `task`. Owner: “các nội dung về review PR không phải là task và bug hoặc feedback nên không thể log ticket đc” và “Duyệt lọc trước”. Thêm lọc local trước model ở TG-09: `readiness.md` v4 bảng `prefilter` P1–P4 (khóa hash) + `prefilter_words`, `examples.md` v4 bảng `prefilter_cases` PF1–PF23 tự kiểm lúc nạp (gồm chốt chặn fix/làm/test/deploy, chữ dính sau link, link không phải GitHub); review GATE 0b APPROVED, các mục nên sửa đã áp; nhóm chỉ gồm tin khớp ⇒ `CHAT` luật `F1`, không gọi model. Rules fingerprint đổi. Trace runtime `decision_rules.py`, `rules_intake.py`; test `RulesPrefilterTests`, `test_prefilter_*`. Không đổi R1–R13, kênh ops hay reaction. |
| v1.16.16 | 2026-11-05 | Claude / owner AlexChu | Sự cố live 2026-11-05 16:02: một chủ đề `HOLD` đã `ESCALATED` (báo Owner lúc 11:46) để lại tin `pending_review` mà kiểm tra lúc khởi động coi là "legacy pending" ⇒ mọi lần restart đều `RulesHalt`, bot dừng sau deploy. Owner chọn “Sửa code”: kiểm tra khởi động coi tin `pending_review` thuộc chủ đề `ESCALATED` có thông báo escalation đã gửi (Owner đã được báo), chưa gọi GitHub và không có issue là đã xong; trạng thái khác, chủ đề `CLOSED`/`EXPIRED`, escalation chưa gửi thông báo (vd lifecycle HOLD) hoặc đã gọi GitHub vẫn dừng. Q5 ghi rõ. Trace runtime `rules_pending_store.py`; test `test_escalated_hold_source_does_not_halt_restart`, `test_escalated_exemption_is_narrow`. Không đổi quyết định, kênh ops hay reaction. |
| v1.16.15 | 2026-11-05 | Claude / owner AlexChu | Sửa ticket READY của rules mode (live #95–#99): dữ kiện `work`/`observed`/`expected`/`problem`/`proposal` được điền vào đúng mục của template (hết "(chưa có thông tin)" và câu hỏi "Việc cần làm là gì?" sai). Owner 2026-11-05 “Áp cả hai”: tiêu đề/tóm tắt là một câu (task `<work> — <object>`, bug `<object>: <observed>`, feedback `<proposal hoặc problem>[ — <object>]`) thay cho dữ kiện nối bằng `; `; footer ticket theo luật markdown ghi `luật Rnn (rules/readiness.md)` (block mới `_common.md` · `provenance.rules`), lệnh thật vẫn `tầng 1 lệnh`. Trace runtime: `rules_intake.py`, `issue_format.py`, `pipeline.py`, `ticket_templates.py`, `_common.md`; test `RulesReadyTicketBodyTests`. Không đổi quyết định, kênh ops hay reaction. |
| v1.16.13 | 2026-11-05 | Claude / owner AlexChu | Owner yêu cầu tạm tắt reaction ở group nguồn tới khi go-live: thêm config `telegram.source_reactions` (mặc định `true`; `false` = không tạo bộ gửi reaction, mọi đường heart/OK hand bỏ qua). Cập nhật TG-13 và trace runtime (`config.py`, `telegram_io.py`, test `SourceReactionsSwitchTests`). Không đổi quyết định, kênh ops hay dữ liệu. |
| v1.16.12 | 2026-11-04 | Claude / owner AlexChu | Ghi Owner GO cho release `7ba210b` (rules mode, ops supergroup, fingerprint) và kết quả P12 thực tế; thêm câu chỉ dẫn ops ở TG-09/11/12 cho rules mode, giữ nguyên chữ mặc định khi tắt rules. Các dòng v1.16.9–v1.16.11 ghi “chờ kiểm thử”: đã được kiểm (1670 test OK, review APPROVED). Không đổi business rule hay trace runtime. |
| v1.16.11 | 2026-11-04 | Codex / owner AlexChu | Khôi phục xử lý tái diễn chỉ có ảnh sau xác nhận B đã bind trong ops, giữ namespace ID nguồn riêng; chờ controller kiểm thử lại. |
| v1.16.10 | 2026-11-04 | Codex / owner AlexChu | Phân biệt ID tin nguồn và ops, kiểm collision receipt khi khôi phục và giữ guard gửi ops ổn định khi khôi phục sender; chờ controller kiểm thử lại. |
| v1.16.9 | 2026-11-04 | Codex / owner AlexChu | Ghi quyết định ops-only và Reply trong ops; implementation extension và kiểm chứng còn dang dở, chưa có GO. |
| v1.16.8 | 2026-11-03 18:33 | Codex / owner AlexChu | Đồng bộ reviewed extractor v2: thu gọn ví dụ trường tùy chọn, cân đối hướng dẫn trích và phân biệt câu hỏi thông tin với yêu cầu làm việc; giữ rules/nguồn/schema/8KB/2call40s. Model corpus giả 24/24 đạt kết quả; không suy thành chất lượng dữ kiện thô 100%, installed hoặc live GO. |
| v1.16.7 | 2026-11-03 | Codex / owner AlexChu | Ghi nguyên văn duyệt ACTIVE v2 hai extension lifecycle/analysis-status; giữ bảng semantics và roles/preflight DRAFT, chưa cấp live GO. |
| v1.16.6 | 2026-11-03 15:23 | Codex / owner AlexChu | Ghi trạng thái triển khai PM03 và hướng dẫn inventory/reconciliation offline; source review/full integrated còn chờ, không đổi business rule, DRAFT/GO hay phạm vi converter. |
| v1.16.5 | 2026-11-03 14:49 | Codex / owner AlexChu | Đồng bộ trace60runtime đúng PM01 High R5 + PM02 High R2 approved tested-source; PM03/integrated còn tiếp tục, DRAFT không đổi, không cấp release/live GO. |
| v1.16.4 | 2026-11-03 13:32 | Codex / owner AlexChu | Đồng bộ trace/checksum đúng checkpoint PM01 đã được High R5 duyệt về tested-source lifecycle; giữ DRAFT, không xác nhận PM02/PM03, migration hoàn tất hay release/live GO. |
| v1.16.3 | 2026-11-02 | Antigravity / owner AlexChu | Hoàn thiện chuyển đổi rules: bổ sung lifecycle (successive recurrence chain, reused_success), grounded ANALYZE với read_context & digest check, offline legacy reconciliation (preflight/transition/release) và cập nhật inventory 59 runtime files. |
| v1.16.2 | 2026-11-02 | Codex / owner AlexChu | Gộp cơ chế reserve → gửi một lần → ghi kết quả của notice và followup; giữ giới hạn nội dung, edit retry và trạng thái chưa xác nhận. Review Codex chỉ đọc đã duyệt source và diff được cung cấp; không thay thế kiểm thử độc lập toàn hệ thống hoặc GO vận hành. |
| v1.16.1 | 2026-11-02 | Codex / owner AlexChu | Dọn hai hằng formatter không còn được dùng; fallback vẫn lấy từ template TG-33. Giữ đường legacy, recovery và lifecycle vì rules chưa có parity ANALYZE/STATUS và ticket đóng; không xác nhận rollback hay GO. |
| v1.16.0 | 2026-10-30 | Owner AlexChu / executor Codex | Owner duyệt tám mẫu tin và chuyển sáu file quyết định sang ACTIVE; bot vẫn tắt, roles/preflight vẫn DRAFT và chưa có GO. |
| v1.15.1 | 2026-10-30 | Codex / owner AlexChu | Đồng bộ trace và hash các byte implementation worktree đã qua review Codex chỉ đọc; rules intake opt-in vẫn mặc định tắt, DRAFT và giữ các giới hạn bảo thủ. Review không thay Owner duyệt semantics, ACTIVE, installed evidence hay live GO. |
| v1.15.0 | 2026-10-30 16:14 | Codex / owner AlexChu | Ghi nhận rules opt-in, giữ DRAFT và chờ duyệt câu chữ ops; phân biệt hành vi mặc định, ràng buộc Reply và các trường hợp giữ lại bảo thủ. |
| v1.14.0 | 2026-10-30 | Codex / owner AlexChu | Tách ngân sách vision khỏi giới hạn upload theo ticket; áp dụng D7 sáu điều kiện, kiểm metadata trước tải và ghi số ảnh chưa xem được nhận để đính kèm. Ảnh tải lỗi sau quyết định được báo lỗi và ticket vẫn tạo. |
| v1.13.0 | 2026-10-30 | Claude / owner AlexChu | Gộp nhánh Codex đang chạy production (đọc tài liệu, phân tích, STATUS, ingress diagnostics; các dòng v1.7.2–v1.12.0 ngày 19–21/10 bên dưới) với main (TG-33 template, link nguồn, ghi chú ảnh theo nguồn). Hai nhánh đánh số song song từ v1.7.1; số v1.8.x/v1.12.0 trùng tên nhưng là thay đổi khác nhau. |
| v1.8.3 | 2026-10-29 | Codex / owner AlexChu | Giới hạn ghi chú media theo nguồn ticket, log thống kê ảnh bằng ID và sửa link IPv6/IDNA. |
| v1.8.2 | 2026-10-29 | Codex / owner AlexChu | Cho phép link nguồn GitHub và link chứa email/phone theo quyết định Owner; giữ chặn userinfo. |
| v1.8.1 | 2026-10-29 | Codex / owner AlexChu | Trích xuất, kiểm tra và hiển thị link nguồn trong evidence theo TG-31. |
| v1.8.0 | 2026-10-28 11:15 | Codex / owner AlexChu | Thêm TG-33 cho template đóng gói, validate fail-closed và fingerprint; bổ sung ranh giới TG-27/TG-31. |
| v1.7.1 | 2026-10-27 02:01 | Claude / owner AlexChu | Thêm `listener/AGENTS.md` làm điểm vào cho agent tiếp nhận: trỏ về nguồn này và TG-ID, đánh dấu §12.11 assistant-definition lỗi thời. Thêm Overview bàn giao và Rulebook chi tiết hóa TG-01…TG-32; Business DOCS vẫn là nguồn thắng khi lệch, đổi TG phải cập nhật Rulebook cùng lượt. Thêm thư mục `Docs/templates/github-ticket/` (khuôn issue, comment, câu trả lời group) và test chống lệch với renderer. Không đổi quy tắc nghiệp vụ. |
| v1.12.0 | 2026-10-21 10:00 | Codex / owner AlexChu | Sửa đếm wire/private fallback, đọc HTML tĩnh, xử lý tài liệu dài bằng agent với coverage proof/ngân sách chung và truyền tài liệu hiện tại tới followup. Test/model/rollout/Telegram có evidence riêng, không suy PASS từ hash. |
| v1.11.1 | 2026-10-19 19:19 | Codex / owner AlexChu | Sửa đếm text supplement khi có ảnh lịch sử: payload ảnh có ngân sách riêng, không làm mất khả năng đọc MD; giữ giới hạn tổng media và từ chối multipart sai dạng. NEW từ tài liệu dùng đúng6 field, task facts nằm trong analysis.details. |
| v1.11.0 | 2026-10-19 18:49 | Codex / owner AlexChu | Theo yêu cầu user: đọc đầy đủ Markdown/text có giới hạn, phân tích và tự tạo ticket; gộp bản dịch cùng yêu cầu, giữ provenance và chống POST trùng. Supplement host riêng≤48KiB, base8KB/tối đa2call40s không đổi. STATUS chỉ đọc; không thực thi chỉ dẫn trong tệp. |
| v1.10.0 | 2026-10-19 17:55 | Codex / owner AlexChu | Câu hỏi trạng thái ticket có phản hồi STATUS chỉ đọc ledger và đúng Reply/partition; giữ phân biệt POST chưa xác nhận, không tự tạo lại. Ingress mang metadata tài liệu unread thay vì coi file là tin trống; context Reply cũ không cấp quyền ghi. |
| v1.9.0 | 2026-10-19 15:25 | Codex / owner AlexChu | Agent tự định nghĩa task ngắn ba dòng thay mặc định menu giả thuyết; biên provider mới yêu cầu task có cấu trúc, giữ tương thích plan/lựa chọn cũ và quyền ghi hiện hữu. |
| v1.8.0 | 2026-10-19 11:59 | Codex / owner AlexChu | Phân tích trước và đưa giả thuyết để chọn khi chưa rõ; lưu lựa chọn, xác nhận bằng Reply có nguồn chứng minh và giữ thao tác chỉ đọc, thay cho câu hỏi yêu cầu mô tả lại. Evidence model thật được ghi riêng. |
| v1.7.4 | 2026-10-19 11:07 | Codex / owner AlexChu | Sửa trọng tâm phân tích ảnh theo phản hồi người dùng: ưu tiên kiểm tra UI/bố cục, phân biệt mép ảnh với khung ứng dụng và triệu chứng với nguyên nhân; kiểm riêng ca không gợi ý và ca đã làm rõ. Evidence model lưu riêng. |
| v1.7.3 | 2026-10-19 10:56 | Codex / owner AlexChu | Replay model thật xác định ANALYZE trả answer rỗng; làm rõ hợp đồng phân tích ngay, giữ parser nghiêm, đồng bộ schema/prompt và bỏ giới hạn pixel khẳng định vô điều kiện. Kết quả chạy lại được lưu riêng trong evidence. |
| v1.7.2 | 2026-10-19 09:37 | Codex / owner AlexChu | Bổ sung hợp đồng phản hồi phân tích issue từ hội thoại/ảnh, context đọc giới hạn cùng chat và tách quyền ghi ticket; kiểm thử nguồn và rollout được báo riêng. |
| v1.7.1 | 2026-10-16 16:22 | Codex / owner AlexChu | Sửa phân giải Reply vào confirmation đã gửi sau pending→ticket; giữ edge gốc, từ chối alias sai/vòng, bổ sung regression và đồng bộ reviewed runtime hash. |
| v1.7.0 | 2026-10-16 15:23 | Codex / owner AlexChu | Chỉ cập nhật nội dung cũ bằng Reply đã xác minh của chính nhóm; incident nhiều biểu hiện, chống tạo bug từ cảm thán/nhầm ảnh lịch sử, kiểm lại partition rủi ro trước side effect; kiểm thử và rollout phải có bằng chứng riêng. |
| v1.6.0 | 2026-10-16 12:00 | Codex / owner AlexChu | Chat pacing30–60s, context đến muộn, durable chống hỏi lặp và packing ưu tiên đúng nguồn; rollout cần evidence riêng. |
| v1.5.0 | 2026-10-16 11:20 | Codex / owner AlexChu | Autonomous nhiều chủ đề, context batch, current partition, vòng đời closed/recurrence và debug bền vững; rollout có evidence riêng. |
| v1.4.0 | 2026-10-16 10:11 | Codex / owner AlexChu | Contract topic/trace foundation, tách quyền projection khỏi routing; ghi quy tắc closed-ticket user chốt và phạm vi chưa triển khai. |
| v1.3.1 | 2026-10-16 09:57 | Codex / owner AlexChu | Bổ sung vị trí bộ nhớ, bản đồ schema/khóa, truy vấn chỉ đọc, quy trình debug và audit recovery theo TG-19/24/27/32; phân biệt triển khai hiện có với đề xuất. |
| v1.3.0 | 2026-10-16 09:11 | Codex / owner AlexChu | Sửa startup prompt override, đóng gói/redaction provenance và enrichment ảnh reply vào cùng ticket qua canonical renderer/managed snapshot; kiểm preflight và giới hạn race được nêu rõ. |
| v1.2.1 | 2026-10-16 01:08 | Codex / owner AlexChu | Chuẩn hóa xử lý lại ticket bằng renderer đang chạy, preview/source-marker/body-SHA guard và provenance thủ công; kiểm thử sửa TASK #46 không tạo trùng. |
| v1.2.0 | 2026-10-15 23:29 | Codex / owner AlexChu | Compact image/context packing, scoped visual uncertainty/failure và visible pending→fresh intake recovery; real-image proof tách khỏi code tests. |
| v1.1.2 | 2026-10-15 22:26 | Codex / owner AlexChu | Phân biệt essentials ghi nhận bug với debugging extras; thực thi temperature0 classifier trên DeepSeek wire. |
| v1.1.1 | 2026-10-15 22:19 | Codex / owner AlexChu | Thực thi DeepSeek model.think=false ở bounded wire transport; giữ budget, đồng bộ regression/API references. |
| v1.1.0 | 2026-10-15 21:42 | Codex / owner AlexChu | Đồng bộ controller THINKING, budget, journal/CAS, rollback và QA acceptance; rollout cần evidence riêng. |
| v1.0.0 | 2026-10-15 21:12 | Codex / owner AlexChu | Chuẩn hóa 32 quy tắc, truy vết và giới hạn baseline. |

Các bảng debug bổ sung v1.5.0: `autonomous_routes/plans/confirmations` nối ingress với decision turn, plan/repository và source notice; `followup_job_sources` lưu batch membership; `followup_episodes/episode_sources` nối recurrence mới với parent mà không biến thành split sibling; `triage_current_topics/triage_current_topic_events` lưu partition hiện tại cùng version. Trace mặc định chỉ xuất metadata đã whitelist, không dump plan/câu hỏi. Readback issue mới phải khớp trusted target và canonical body/title trước khi đăng ký episode/root; POST đã biết số nhưng readback lỗi vẫn giữ reservation/quota và không tự tạo lại. Khi lỗi tái diễn trong batch, chỉ source xác nhận recurrence thuộc ticket mới; ảnh chứng minh giai đoạn chạy tốt không được upload nhầm vào lần lỗi mới.
