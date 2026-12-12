# Dashboard điện thoại và vận hành

Dashboard dùng **Node-RED 4.1.0 + FlowFuse Dashboard 2.0 (gói 1.30.2)**. Một PC có thể chạy server camera, broker Mosquitto và Node-RED. Điện thoại mở dashboard bằng trình duyệt. Bảng PC cổng 8000 vẫn dành cho máy chủ. Ảnh và nhật ký tải qua đường đọc có xác thực.

## Mosquitto trên PC

Cài Mosquitto 2.x và Node.js 22 LTS hoặc dòng Node.js được Node-RED 4.1 hỗ trợ. Lệnh dưới dùng PowerShell tại thư mục dự án và đường cài Mosquitto mặc định. Ba tài khoản có quyền riêng trong `ov3660.acl`. Lệnh đầu tạo **tệp mật khẩu mới**. Khi tệp đã có, dùng lệnh không có `-c` cho từng tài khoản cần cập nhật.

```powershell
Push-Location .\integrations\mosquitto
$mos = "C:\Program Files\mosquitto"
if (!(Test-Path .\passwords)) { & "$mos\mosquitto_passwd.exe" -c .\passwords camera } else { & "$mos\mosquitto_passwd.exe" .\passwords camera }
& "$mos\mosquitto_passwd.exe" .\passwords pc
& "$mos\mosquitto_passwd.exe" .\passwords dashboard
& "$mos\mosquitto.exe" -c .\ov3660.conf -v
```

Giữ cửa sổ này mở khi thử. Nếu cổng 1883 đã do dịch vụ Mosquitto chiếm, áp dụng cấu hình vào dịch vụ hiện có hoặc chọn cổng khác đồng bộ ở cả ba phía. ACL mẫu áp dụng cho `cam01`. Nếu đổi mã camera, sửa tiền tố MQTT trong ACL, `settings.h` và `CAMERA_ID` trên PC. Chỉ cho thiết bị cần thiết trong mạng riêng truy cập broker và cổng nhận ảnh.

Với Mosquitto 2.0.21 và ACL kèm theo, tài khoản dashboard đã nhận trạng thái và sự kiện của cam01 qua hai bộ lọc có dấu `+`. Kết quả thử trên máy kiểm tra nằm trong [báo cáo v3.1](KIEM_THU_CAM_THAT.md).

## Máy chủ và dashboard

1. Tại thư mục dự án, chạy `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows\cau_hinh.ps1`. Giá trị nhập được ẩn, lưu bằng DPAPI của **tài khoản Windows hiện tại**. Nhấn Enter giữ giá trị cũ. Có thể dùng biến môi trường thay tệp cấu hình.
2. Điền `CAMERA_TOKEN` giống firmware, `NODE_RED_KEY` là khóa riêng ít nhất 16 ký tự, `OV_DASH_PASSWORD` ít nhất 12 ký tự. Tài khoản đăng nhập dashboard mặc định là **chu_nha**. Với broker trên cùng PC, điền `MQTT_HOST=127.0.0.1`, `MQTT_PORT=1883`, `MQTT_USER=pc`, `MQTT_PASSWORD` của pc, `DASH_MQTT_USER=dashboard`, `DASH_MQTT_PASSWORD` của dashboard. ESP dùng tài khoản camera và IPv4 LAN của PC.
3. Chạy **CHAY_P1_P5.cmd**, sau đó **CHAY_DIEN_THOAI.cmd**. Lần đầu dashboard cài các gói Node đã khóa phiên bản bằng `npm ci`. Mở **http://127.0.0.1:1880/dashboard/camera** trên PC. Đăng nhập rồi thử đổi chế độ, kiểm tra ảnh mới nhất và sự kiện. Flow chính ở **integrations/node-red-flow.json**. File `node-red-http-cu.json` phục vụ phiên bản tích hợp HTTP cũ.
4. Để mở trên điện thoại, đăng nhập Tailscale trên PC và điện thoại trong cùng tailnet. Trên PC chạy `tailscale serve --bg http://127.0.0.1:1880`. Mở địa chỉ HTTPS do lệnh in ra, thêm `/dashboard/camera`, rồi đăng nhập bằng tài khoản dashboard. Đây là truy cập riêng trong tailnet. Nếu dùng HTTPS trực tiếp trong LAN, đặt `OV_DASH_BIND` thành địa chỉ LAN của PC và cung cấp đường dẫn `OV_TLS_KEY`, `OV_TLS_CERT` trước khi chạy dashboard. Máy điện thoại cần tin cậy chứng chỉ đó.

Dashboard hiển thị camera, PC, kết nối broker, chế độ, trạng thái cảnh báo, ảnh gần nhất và danh sách sự kiện. Chế độ đi qua MQTT và được PC xác nhận. **Tắt còi** gửi cùng mã lệnh qua MQTT và HTTP cục bộ dự phòng. **Thử còi** là thao tác chủ động trong 3 giây. Khi broker ngừng, PC tiếp tục phân tích và ESP vẫn nhận lệnh qua HTTP. Chuyển chế độ và thử còi qua MQTT cần broker hoạt động.

| Luồng | Topic bên dưới `home/cam01/` |
| --- | --- |
| ESP công bố | `status/online` có LWT, `status/device` gồm RSSI/heap/uptime, `event/motion` |
| PC công bố | `status/server` có LWT, `status/health`, `event/detection`, `event/alarm` |
| Dashboard gửi, PC nhận | `cmd/arm_mode`, `cmd/silence`, `cmd/siren_test` |
| PC nhắc ESP hỏi lệnh ngay | `cmd/refresh` |

Lệnh có ID và thời điểm phát. PC bỏ yêu cầu trùng hoặc quá hạn. Chỉ lệnh chế độ được giữ lại trên broker. Lệnh còi dùng một lần. Giao thức HTTP v2 có header `X-Output-Protocol: 2`. Năm trường phản hồi là thời gian đèn còn lại (ms), thời gian còi còn lại (ms), vé chụp hoặc `-`, chế độ và số thứ tự lệnh dừng. Đường HTTP luôn hoạt động khi broker ngắt.

## Vẽ hoặc xóa vùng cấm trên điện thoại

Đăng nhập, chọn **Vẽ vùng cấm** rồi kéo trên ảnh vừa chụp từ cam. Khi chưa có ảnh định kỳ, màn hình dùng ảnh sự kiện gần nhất. Bấm **Lưu vùng**, tải lại trang và mở lại để kiểm tra. Chọn **Xóa vùng** để tắt quy tắc vùng cho camera đó. Nếu PC hoặc điện thoại khác đã sửa vùng trong lúc bạn vẽ, ứng dụng báo xung đột. Mở lại vùng hiện tại trước khi lưu nét vẽ mới. Phần điều khiển này đi qua kết nối riêng giữa dashboard và server PC, vẫn dùng được khi Mosquitto dừng.

Khi hình tối/đồng màu hoặc góc cảnh thay đổi kéo dài, màn hình hiện trạng thái cần kiểm tra. Chỉ dùng **Đặt lại cảnh chuẩn** khi đã kiểm tra ống kính, ánh sáng và xác nhận đây là góc lắp mong muốn.

## Telegram và mất kết nối

Điền `TELEGRAM_BOT_TOKEN` và `TELEGRAM_CHAT_ID` trong cấu hình rồi khởi động lại PC server và dashboard. Chủ tài khoản cần mở bot và nhấn Start trước. PC gửi JPEG cho cảnh báo, ghi nhận phản hồi, xử lý giới hạn tốc độ và đánh dấu `unconfirmed` khi kết quả gửi chưa rõ. Khi ESP ngừng hỏi lệnh trên 30 giây, PC tạo một thông báo mất camera. Node-RED theo dõi PC qua đường riêng và có thể báo mất server sau khoảng 30 giây. Nếu cả PC và Node-RED cùng mất nguồn, phải đặt bộ theo dõi trên thiết bị độc lập có nguồn và kết nối riêng để gửi được thông báo lúc đó. Thử tắt riêng từng tiến trình trước khi nghiệm thu.

## SMS qua Twilio

Trong cửa sổ cấu hình Windows, nhập `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `SMS_TO` theo dạng quốc tế (ví dụ số Việt Nam bắt đầu bằng +84), cùng **một** trong hai giá trị `TWILIO_FROM` hoặc `TWILIO_MESSAGING_SERVICE_SID`. Lưu và khởi động lại server PC. Giữ thông tin xác thực trên máy của bạn. Muốn dùng Telegram riêng, để trống toàn bộ trường SMS khi thiết lập.

SMS gửi văn bản khi có báo động, PIR không phân loại được sau lượt kiểm tra, mất camera, hoặc ống kính/khung cảnh có dấu hiệu bất thường. Telegram có thể gửi ảnh sự kiện. Khi chỉ tiến trình PC dừng và Node-RED vẫn còn hoạt động, nhánh giám sát mất server của Node-RED dùng Telegram. Bản này chưa có Zalo.

Kết quả `accepted` nghĩa là dịch vụ SMS đã nhận yêu cầu. Màn hình chỉ ghi `delivered` nếu phản hồi đã mang trạng thái phát thành công. Bản này chưa đồng bộ biên nhận đến muộn. Với `unconfirmed`, kiểm tra nhật ký nhà cung cấp và máy nhận trước khi gửi lại. Với số Việt Nam, Twilio yêu cầu đăng ký Sender ID và mẫu nội dung. Cần thử giao tin thật bằng cấu hình được duyệt của chủ nhà. [Trạng thái của Twilio](https://www.twilio.com/docs/messaging/api/message-resource) · [Quy định gửi SMS tại Việt Nam](https://www.twilio.com/en-us/guidelines/vn/sms).

## Tự chạy và dọn ảnh

Sau khi lưu cấu hình và chạy thành công một lần, có thể chạy `windows/tu_khoi_dong.ps1` trong PowerShell có quyền tạo Scheduled Task. Script hỏi tài khoản Windows dùng để chạy khi khởi động, tạo tác vụ **OV3660-PC** và cấu hình tự mở lại server nếu tiến trình lỗi. Nhật ký vào `server/state/server-boot*.log`. Nếu Windows chặn tập lệnh tải từ mạng, kiểm tra gói và bỏ chặn ZIP trước khi giải nén. Mosquitto và Node-RED có vòng đời riêng. Để triển khai không người trực, cấu hình chúng khởi động cùng Windows, bảo đảm PC không ngủ và kiểm tra một lần bằng khởi động nguội.

Để cho phép dọn các thư mục sự kiện cũ của ứng dụng, đặt `CAPTURE_RETENTION=1` cho tiến trình PC. Giới hạn mặc định là 30 ngày và 10 GiB, có thể đổi bằng `CAPTURE_KEEP_DAYS` và `CAPTURE_MAX_GB`. Tiến trình kiểm tra định kỳ mỗi giờ, bỏ qua sự kiện mới, đang gửi thông báo hoặc chứa tệp lạ. Bật tùy chọn này sẽ xóa dữ liệu đủ điều kiện. Để trống trong giai đoạn lấy mẫu cần lưu lâu dài.

Tài liệu tham khảo: [Node-RED và xác thực](https://nodered.org/docs/user-guide/runtime/securing-node-red), [FlowFuse Dashboard](https://dashboard.flowfuse.com/nodes/widgets.html), [Mosquitto ACL](https://mosquitto.org/man/mosquitto-conf-5.html), [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve).
