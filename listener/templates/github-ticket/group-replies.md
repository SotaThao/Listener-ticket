{{#block notice.issue}}
Em đã ghi nhận nội dung này và tạo ticket: {{issue_link}} rồi nhé
{{/block}}
{{#block notice.needs_human}}
Em đã ghi nhận nội dung này rồi nhé. Nhờ Anh/Chị hoặc Owner bổ sung/xác nhận thông tin ngay trong group để làm rõ yêu cầu.
{{#if issue_link}}
Em đã tạo ticket để tiện theo dõi: {{issue_link}}
{{/if}}
Thông tin cần làm rõ:
• {{@questions}}
{{/block}}
{{#block notice.error}}
Chưa xác nhận được kết quả tạo GitHub issue cho nội dung này. Nhờ Owner kiểm tra repo và hỗ trợ ngay trong group. Issue có thể đã được tạo; kiểm tra repo trước khi thử tạo lại.
{{/block}}
{{#block notice.comment_ambiguous}}
Em chưa xác nhận được kết quả bổ sung ticket. Nhờ Owner kiểm tra ticket trước khi thử lại.
{{/block}}
{{#block notice.attachment_ambiguous}}
Em chưa xác nhận được kết quả tải tệp đính kèm. Nhờ Owner kiểm tra tệp trên GitHub trước khi xử lý tiếp.
{{/block}}
{{#block notice.rate_limited}}
Chưa tạo GitHub issue vì đã đạt giới hạn tạo issue. Nhờ Owner kiểm tra và xác nhận cách xử lý ngay trong group.
{{/block}}
{{#block notice.context_pending}}
Em chưa phân tích được phạm vi tin này lúc này nên chưa gộp vào ticket nào. Anh/Chị trả lời tin gốc này hoặc phản hồi này, nêu đầy đủ yêu cầu cần xử lý (hoặc xác nhận đây chỉ là trao đổi) giúp Em nhé.
{{/block}}
{{#block question.fallback}}
Anh/Chị muốn team xử lý gì, ở màn hình/chức năng nào và kết quả mong muốn là gì?
{{/block}}
{{#block question.recent_ticket}}
Thông tin này thuộc ticket nào ({{ticket_numbers}}), hay là sự cố mới? Nếu bổ sung, Anh/Chị vui lòng Reply tin gốc của ticket trong nhóm nguồn, kèm nội dung hoặc ảnh. Nếu là sự cố mới, vui lòng Reply tại đây và nêu điểm khác biệt.
{{/block}}
{{#block question.legacy_pending}}
Anh/Chị muốn xử lý phần nào trong nội dung này và kết quả mong muốn là gì?
{{/block}}
{{#block question.technical_context}}
Em đã lưu các tin vừa nhận. Lượt phân tích đang lỗi nên chưa tạo được ticket.
{{/block}}
{{#block followup.updated}}
Em đã bổ sung thông tin vào ticket rồi nhé
{{/block}}
{{#block followup.split}}
Em đã tách các yêu cầu thành từng ticket riêng rồi nhé
{{/block}}
{{#block followup.recurrence}}
Em đã tạo ticket cho lần lỗi tái diễn và gắn ticket liên quan rồi nhé
{{/block}}
{{#block ops.header}}
Nhóm nguồn: {{source_chat_name}}
Tin gốc: {{source_link}}
Chủ đề: {{topic_id}}
Người gửi: {{sender_name}}
{{/block}}
{{#block ask.object}}
Anh/Chị đang nói tới màn hình, chức năng hoặc thiết bị nào?
{{/block}}
{{#block ask.observed}}
Hiện tại phần đó đang xảy ra lỗi hoặc hành vi gì?
{{/block}}
{{#block ask.work}}
Anh/Chị muốn team thực hiện thay đổi cụ thể nào?
{{/block}}
{{#block ask.problem}}
Anh/Chị đang gặp vấn đề hoặc nhu cầu cụ thể nào?
{{/block}}
{{#block notice.hold_escalated}}
Chủ đề này chưa được phân tích thành công sau {{retry_count}} lần thử lại. Nhờ Owner kiểm tra; chưa tạo ticket.
{{/block}}
{{#block notice.creation_escalated}}
Mình chưa thể tạo ticket cho nội dung này. Nhờ anh/chị phụ trách kiểm tra tin gốc và xử lý giúp mình.
{{/block}}
{{#block notice.request_too_large}}
Nhóm tin này quá dài để bot tự phân tích (vượt giới hạn {{limit_bytes}} byte mỗi lần gọi model). Nhờ Owner xem thủ công; chưa tạo ticket.
{{/block}}
