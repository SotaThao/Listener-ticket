# Chia sẻ quyền duyệt ticket trong Listener Admin

Chủ dùng mật khẩu Admin đang có trên máy chủ và để trống ô tên. Mỗi người khác cần **cả quyền vào cổng Admin qua Tailscale và tài khoản riêng**. Không chia sẻ mật khẩu của Chủ. Xem [quyền xử lý ticket và phản hồi Telegram, TG-17 và TG-35](../01-product/telegram-triage-noissue_business_261015_v1.0.0.md).

## Cấp quyền vào đúng cổng

1. Nhờ người quản trị mạng đối chiếu `[admin].bind` trong `/etc/tg-triage/listener.toml` với địa chỉ Tailscale của máy chạy Admin. Nếu chỉ lắng nghe trên `127.0.0.1`, cấp quyền mạng chưa đủ. Nhờ người vận hành cấu hình địa chỉ Tailscale được duyệt. Không mở cổng ra Internet.
2. Trong **Access controls** của tailnet, thêm một mục vào `grants` hiện có. Ví dụ dưới đây dùng địa chỉ, tài khoản và cổng minh họa. Thay cả ba bằng giá trị thực. Giữ nguyên các quy tắc khác cần cho hệ thống.

```json
{
  "src": ["lan@example.com"],
  "dst": ["100.100.10.20"],
  "ip": ["tcp:8787"]
}
```

3. Rà soát cả nhóm, ACL và grant đang cho phép rộng hơn. Một grant hẹp không thu hồi quyền cũ. Dùng [kiểm thử chính sách Tailscale](https://tailscale.com/docs/reference/syntax/policy-file#tests) với nguồn là người này, chấp nhận đúng cổng Admin và từ chối SSH cùng các cổng dịch vụ khác. Kiểm tra lại từ thiết bị của họ. Xem [cú pháp grants](https://tailscale.com/docs/reference/syntax/grants).

## Mời một người

1. Chủ mở **Tài nguyên & Cài đặt → Người dùng → Mời người dùng**. Nhập tên đăng nhập, chọn dự án và **Người xem** hoặc **Người duyệt**. Quyền merge mặc định tắt. Nếu cần, bật riêng cho từng dự án. Với Nexora chỉ được merge vào `staging`.
2. Nhập mật khẩu Admin và chọn **Tạo liên kết**. Sao chép ngay và gửi riêng tên cùng liên kết qua kênh tin cậy. Không có email tự động. Liên kết chỉ hiện một lần, dùng được một lần trong 48 giờ. Nếu gửi nhầm, chọn **⋯ → Thu hồi liên kết**.
3. Người nhận mở liên kết, đặt mật khẩu ít nhất 12 ký tự rồi đăng nhập bằng tên đã cấp. Bấm tên ở đầu trang để đổi mật khẩu bằng mật khẩu hiện tại. Quên mật khẩu thì nhờ Chủ chọn **Tạo liên kết mới**. Lúc đó mật khẩu, liên kết và các phiên cũ hết hiệu lực.
4. **Tất cả dự án** chỉ gồm các dự án được giao. Người duyệt có thể trả lời GĐ2, xử lý từng ticket và tự sửa, gửi phản hồi. Tự gửi theo công tắc của dự án và bằng chứng triển khai, kể cả khi đổi người duyệt. Thu hồi quyền merge sẽ chặn lượt merge chưa phát đi.

## Thu hồi

Dùng **Sửa quyền** để đổi dự án, vai trò hoặc quyền merge. Chọn **⋯ → Khóa tài khoản** để kết thúc các phiên ngay, hoặc **Xóa tài khoản** nếu không cấp lại. Muốn mở lại tài khoản đã khóa, tạo liên kết mới. Lịch sử vẫn hiện tên người đã xử lý. Gỡ grant và mọi quyền mạng khác dành riêng cho người này, rồi kiểm tra họ không còn vào được cổng Admin. Nếu họ rời tổ chức, nhờ quản trị mạng thu hồi cả quyền vào tailnet.

## Ghi chú vận hành

- Trước khi mời, triển khai đồng bộ Admin, `tg-triage-secretd`, worker GĐ3 của từng dự án và tiến trình gửi của Listener từ cùng một bản đã kiểm tra. Giữ bản sao riêng của cấu hình và dữ liệu trước khi đổi. Trong [quy trình triển khai](../../deploy/README.md), cài thêm drop-in từ thư mục nguồn đã duyệt, rồi khởi động lại các dịch vụ theo quy trình đó.

```sh
sudo install -D -m 0644 "$SRC/systemd/tg-triage-admin.service.d/people.conf" /etc/systemd/system/tg-triage-admin.service.d/people.conf
sudo systemctl daemon-reload
sudo systemctl restart tg-triage-admin.service
```

- `StateDirectory` tạo `/var/lib/tg-triage-people` riêng cho `tglistener` với quyền `0700`. Sau lời mời đầu tiên, kiểm tra `accounts.json` và `accounts.lock` đều `0600`. Chỉ sao lưu riêng tệp dữ liệu, gồm quyền, dấu băm, lịch sử đổi tài khoản và tên cũ. Mất hoặc hỏng tệp thì chỉ Chủ vào được. Khôi phục bản đúng, rà soát quyền và thu hồi mọi liên kết cũ trước khi mở lại mạng.
- Giữ drop-in giao hàng hiện có. Với dự án đang bật, kiểm tra `revoke/people.sock` là socket `0660` của `tglistener` và nhóm worker trong thư mục giao hàng. Khi không kiểm được quyền, PR phải đợi người có quyền merge. Các lần duyệt từ phiên cũ cần duyệt merge lại.
- Phiên mặc định 12 giờ. Năm lần sai khóa nguồn trong 10 phút. Cùng một địa chỉ có hai bộ đếm riêng cho tên cá nhân và ô tên trống của Chủ. Đăng nhập và xác nhận lại dùng chung bộ đếm tương ứng. Từ 50 lần sai trên toàn hệ thống trong 10 phút, các lần sai tiếp tục nhận thời gian chờ. Mật khẩu đúng từ nguồn chưa khóa vẫn vào được. Giữ kết nối trực tiếp qua Tailscale để mỗi thiết bị có địa chỉ riêng.
- Khi quay về bản cũ, thu hồi quyền mạng đã chia sẻ và dừng nhận thao tác trước. Khôi phục đồng bộ dịch vụ và drop-in đã lưu. Giữ tệp tài khoản riêng để tra lịch sử. Không ghi mật khẩu hoặc liên kết mời vào nhật ký.
