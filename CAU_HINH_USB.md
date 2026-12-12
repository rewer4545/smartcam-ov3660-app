# Cấu hình và thử bo OV3660 v3.2

<a id="nap-lan-dau"></a>
## Nạp firmware lần đầu

Bo S3 N16R8 của dự án dùng bảng chân ESP32S3_EYE, XCLK 10 MHz và OV3660. Quy trình nạp sẽ thay chương trình đang có trên đúng bo được chọn. Người chuẩn bị bo chọn một cách bên dưới. Sau đó người dùng chỉ cần `cai_camera.cmd` để đổi Wi-Fi, PC hoặc token.

**Dùng bản đã biên dịch trên Windows.** Mở Flash Download Tool của Espressif, chọn **ESP32-S3**, chế độ **Develop** và đường nạp USB hoặc UART phù hợp với cổng trên bo. Trong `nap_san/ESP32S3_N16R8/`, chọn thư mục **USB_UART** nếu dùng cổng chuyển USB–UART (CP210x/CH34x/FTDI), hoặc **USB_CDC** nếu dùng cổng USB Serial/JTAG tích hợp của S3. Lấy cả bốn tệp từ cùng thư mục và đánh dấu địa chỉ theo bảng. Bật **DoNotChgBin** nếu giao diện có lựa chọn này. Chọn đúng COM, đóng Serial Monitor và bấm **START**. Dùng bốn tệp riêng và giữ tùy chọn xóa toàn flash ở trạng thái tắt. Khi công cụ báo hoàn tất, cho bo khởi động lại rồi đóng công cụ để trả COM. Các tệp đã được đối chiếu với ảnh build. Chưa nạp thật bằng công cụ Windows. [Hướng dẫn Flash Download Tool của Espressif](https://docs.espressif.com/projects/esp-test-tools/en/latest/esp32s3/production_stage/tools/flash_download_tool.html).

| Tệp | Địa chỉ ghi |
| --- | ---: |
| `bootloader.bin` | `0x0000` |
| `partitions.bin` | `0x8000` |
| `boot_app0.bin` | `0xE000` |
| `OV3660_P1.bin` | `0x10000` |

Bản nạp sẵn dùng cấu hình gốc của dự án với `PIR_PIN`, `SIREN_PIN` và `LIGHT_PIN` bằng `-1`. Bản này dùng để thử USB, Wi-Fi và camera trước khi biết chân đấu thực tế. Để dùng relay/còi/PIR, người lắp phải đối chiếu chân rồi biên dịch firmware với đúng sơ đồ. [SHA-256 bản USB–UART](nap_san/ESP32S3_N16R8/USB_UART/SHA256.txt) · [SHA-256 bản USB Serial/JTAG](nap_san/ESP32S3_N16R8/USB_CDC/SHA256.txt).

**Dùng Arduino IDE.** Cài **esp32 by Espressif Systems 3.0.7** và **PubSubClient 2.8**. Mở `firmware/OV3660_P1/OV3660_P1.ino`. Chọn **ESP32S3 Dev Module**, **Flash Size 16 MB**, **PSRAM OPI**, cổng COM của bo và nạp một lần. Với USB–UART chọn **USB CDC On Boot = Disabled**. Với USB Serial/JTAG tích hợp chọn **USB Mode = Hardware CDC and JTAG** và **USB CDC On Boot = Enabled**. Cổng COM có thể đổi tên sau khi nạp. Có thể để thông tin Wi-Fi/token trong `settings.h` ở giá trị mẫu. [Bảng chân và cách chọn cổng Serial](HUONG_DAN_P1_P2.md).

## Lệnh qua USB

Cổng nối tiếp chạy **115200 baud**. Với `CFG`, chọn kết thúc dòng **Newline** hoặc **Both NL & CR**. Công cụ `cai_camera.cmd` tự đặt thông số này. Lệnh `t` và `c` cũ vẫn dùng được khi chọn *No line ending*.

| Lệnh | Kết quả |
| --- | --- |
| `CFG?` | Trả `CFG INFO` với phiên bản giao thức, mã bo, nguồn cấu hình, SSID, URL, mã camera. Mật khẩu và token hiện `***`. |
| `CFG {json}` | Kiểm tra đầy đủ các trường, ghi một bản cấu hình vào NVS, trả `CFG OK` rồi khởi động lại. Lỗi dữ liệu hoặc lỗi lưu có phản hồi `CFG ERR`. |
| `CFGRESET` | Xóa bản Wi-Fi/HTTP đã lưu rồi khởi động lại, dùng các giá trị mặc định trong `settings.h`. Chế độ canh gác có vùng NVS riêng. |

Ví dụ cấu trúc với dữ liệu minh họa. Khi dùng dữ liệu thật, chạy **cai_camera.cmd** để nhập mật khẩu ẩn.

```text
CFG {"ssid":"Wifi_minh_hoa","password":"mat-khau-vi-du","server_url":"http://192.168.1.25:8000/api/frames","token":"token-minh-hoa-123456","camera_id":"cam01"}
```

- `ssid` từ 1–32 byte UTF-8. Mật khẩu mạng mở có thể để trống. Với WPA, dùng 8–63 byte hoặc PSK gồm 64 chữ số hex.
- `server_url` bắt đầu bằng `http://`. URL thông thường là `http://IPv4-laptop:8000/api/frames`. `camera_id` gồm 1–48 chữ ASCII, số, `_` hoặc `-`. Token dùng đúng quy tắc server v3.1, 16–128 ký tự ASCII từ `!` đến `~`, không có khoảng trắng.
- Công cụ sinh thêm `request_id` ngẫu nhiên cho từng lần cài. Nó chỉ hiển thị **đã online** khi PC đã nhận một lượt hỏi lệnh HTTP hợp lệ mang đúng mã này. Đèn online của lần cài cũ hay một bản phát lại video không đủ để hoàn tất bước này.
- Khi NVS chưa có cấu hình hợp lệ, bo dùng `settings.h`. Cấu hình được lưu trong NVS của bo dưới dạng chưa mã hóa ở bản build này. `CFG?` che hai bí mật khi đọc qua Serial. Chi tiết cách NVS duy trì dữ liệu qua khởi động lại có trong [tài liệu Preferences của Espressif](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/preferences.html).

## Khi laptop đổi IP

Server P5 lắng nghe UDP IPv4 **37020** khi mở trên LAN bằng `CHAY_P1_P5.cmd`. Bo gửi broadcast trên mạng con Wi-Fi khi vừa kết nối và khoảng 15 giây một lần. Mỗi lượt dùng nonce ngẫu nhiên 128 bit. PC trả lời nếu chữ ký yêu cầu hợp lệ. Chữ ký phản hồi là **HMAC-SHA256(token, nonce|camera|ip|port)**, dạng 64 ký tự hex thường. PC ký IPv4 ở giao diện dùng để trả lời và cổng HTTP đang lắng nghe.

Bo so chữ ký bằng hàm so sánh thời gian hằng và đối chiếu nonce đang chờ, mã camera, IP nguồn cùng mạng con, cổng UDP nguồn và cổng HTTP hợp lệ. Địa chỉ đã xác thực được dùng trong RAM cho cả gửi ảnh, ảnh định kỳ và hỏi lệnh. Khi chưa nhận được phản hồi hợp lệ ở mạng mới, bo dùng URL đã cấu hình qua USB hoặc `settings.h`. Mật khẩu và token không có trong gói UDP. HTTP giữa bo và PC vẫn sử dụng mạng riêng như v3.1. Địa chỉ broker MQTT là `MQTT_HOST` riêng. Nếu broker cũng đổi IP, cần cập nhật cấu hình MQTT hoặc giữ IP cố định cho broker.

Lựa chọn UDP của `cai_dat.cmd` chỉ mở `UDP 37020 / Inbound / Private / LocalSubnet` sau khi người cài đồng ý. Với mạng khách hoặc VLAN chặn broadcast, dùng URL lưu sẵn hay cập nhật bằng USB. Server chạy localhost mặc định không mở UDP. Có thể tắt riêng bộ tìm bằng `--discovery-port 0`.

## Thử với bo và người dùng

1. Để người đã từng nạp bo chuẩn bị firmware. Đưa **một người chưa từng dùng** bo và [hướng dẫn một trang](HUONG_DAN_NGUOI_DUNG.md). Ghi giờ bắt đầu, kết thúc cài laptop, lúc camera online và lần phải hỏi. Lặp lại với người thứ hai. [Phiếu ghi thời gian và điểm vướng](nghiem_thu/v3_2/phieu_cai_thu.csv).
2. Thử hai tên mạng Wi-Fi, mỗi lần chạy `cai_camera.cmd`. Thử thêm một lần nhập sai mật khẩu, ghi nhận thông báo và thời gian. Chụp màn hình các bước trên Windows, che khóa/token trong ảnh trước khi đưa vào báo cáo.
3. Khi bo online, chuyển **Disarmed** và chờ bo nhận chế độ nếu buổi demo không cần báo động. Bản bảo vệ mặc định giữ `SIREN_ON_LINK_LOSS=true`. Lưu log từ khi bật nguồn, gửi `t` và `c`, lưu năm JPEG gốc cùng mã sự kiện.
4. Đo người quen ở **1 / 1,5 / 2 m** và thu riêng lượt của **3–4 người lạ** cho đợt đầu. Đánh dấu khoảng cách thật, ánh sáng và buổi quay. Ghi cả lần bỏ sót, lần chưa rõ và lần người lạ bị nhận là quen. Tiếp tục đến ít nhất 5 người lạ, tách buổi đăng ký với buổi kiểm trước khi đối chiếu mục tiêu nhận nhầm ≤5%. [Công cụ hiệu chuẩn và cách ghi lượt thử](THUC_DIA.md).
