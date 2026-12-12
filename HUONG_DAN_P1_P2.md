# Camera OV3660 · P1 và P2

Tài liệu này đi kèm bản P1–P2 cũ để tham khảo sơ đồ chân, chụp thử và cấu hình cơ bản. Khi chạy đủ P1–P5 v3.2, dùng [hướng dẫn hiện hành](README.md) cho firmware, chế độ bảo vệ, MQTT và lệnh khởi chạy.

ESP32 chụp 5 ảnh JPEG khi nhận lệnh Serial hoặc khi PIR phát hiện chuyển động. PC lưu từng ảnh, chạy YOLOX-S để phân biệt người, chó và mèo, rồi tạo trang xem lại từng khung hình. Mô hình nằm sẵn trong thư mục `models`. Sau lần cài thư viện đầu tiên, toàn bộ quá trình chạy được trong mạng LAN.

Firmware P1 cũ đã gửi được 5 ảnh có thể dùng ngay với server P2 ở cùng địa chỉ. Để dùng lệnh kiểm tra camera `t` hoặc bảng chân S3 mới, nạp sketch trong gói này.

## Chạy thử trên Windows

1. Giải nén toàn bộ ZIP vào thư mục trên ổ NTFS. Dùng Windows 64-bit với Python 3.10–3.13. Bấm đúp **CHAY_P1_P2.cmd**. Lần đầu cần Internet để cài NumPy và OpenCV. Khi thấy `Camera token`, nhập một chuỗi riêng gồm 16–128 ký tự ASCII in được, liền nhau. Ký tự được ẩn khi nhập. Nếu đã đặt biến môi trường `CAMERA_TOKEN`, server sẽ dùng giá trị đó.
2. Giữ cửa sổ đang chạy. Mở `http://127.0.0.1:8000/health` trên PC. Với P1 và P2 đang bật, kết quả có `"ok": true` và `"p2": true`. Chạy `ipconfig` để xem **IPv4 của PC trên cùng mạng với ESP32**. Nếu Windows hỏi quyền mạng, chọn mạng riêng.
3. Nếu chọn cấu hình dự phòng thủ công trong P1–P2, mở `firmware/OV3660_P1/OV3660_P1.ino` trong Arduino IDE. Trong tab **settings.h**, điền `WIFI_SSID`, `WIFI_PASSWORD`, `CAMERA_TOKEN` và thay IP mẫu của `SERVER_URL` bằng IPv4 của PC. Giữ cổng `8000` và đường dẫn `/api/frames`.
4. Chọn đúng bo và cổng COM theo bảng bên dưới. Để `PIR_PIN = -1` cho lần thử đầu. Nạp sketch, mở Serial Monitor **115200 baud** và nhấn Reset nếu cần xem log khởi động.
5. Khi thấy `OV3660 ready`, gửi **t**. Dòng `Camera test: JPEG OK` cho biết bo đã lấy được một khung mới có dấu đầu/cuối JPEG, đồng thời in kích thước, số byte và thời gian chụp. Lệnh này chạy được cả khi PC hoặc Wi-Fi chưa sẵn sàng.
6. Khi Serial đã in IP Wi-Fi và server đang chạy, gửi **c**. Kiểm tra dòng **Saved 5/5 frames** và mở thử các ảnh `01.jpg` đến `05.jpg`. Sau khi P2 xử lý, mở **ket_qua.html** trong chính thư mục sự kiện để xem nhãn, độ tin cậy và khung bao trên từng ảnh.

Ví dụ thư mục kết quả trên PC là `server/captures/cam01/<ma_su_kien>/`. Cùng thư mục có `analysis.json` chứa kết quả tổng hợp, chỉ số ảnh thiếu/lỗi và tọa độ từng khung bao theo pixel ảnh gốc. Mỗi mã sau chữ `Event` trên Serial ứng với một thư mục. Dùng Ctrl+C để dừng server.

## Bo mạch và PIR

Đã biên dịch với gói **esp32 by Espressif Systems 3.0.7**. Firmware chọn bảng chân bên dưới theo chip đã chọn trong Arduino IDE. Cả 16 mục ở cột S3 đã khớp với `camera_pins.h` và cấu hình đang bật trong sketch bạn gửi. Các bo cùng dùng ESP32-S3 N16R8 có thể đi dây camera khác nhau.

| Cấu hình | ESP32-S3-CAM N16R8, chân kiểu S3-EYE | ESP32-CAM AI-Thinker |
| --- | --- | --- |
| Board trong Arduino IDE | ESP32S3 Dev Module | AI Thinker ESP32-CAM |
| XCLK mặc định | 10 MHz | 20 MHz |
| Bộ nhớ | Flash Size 16 MB, PSRAM OPI | Theo bo AI-Thinker có PSRAM |
| PWDN / RESET | −1 / −1 | 32 / −1 |
| XCLK / SDA / SCL | 15 / 4 / 5 | 0 / 26 / 27 |
| D0 → D7 | 11, 9, 8, 10, 12, 18, 17, 16 | 5, 18, 19, 21, 36, 39, 34, 35 |
| VSYNC / HREF / PCLK | 6 / 7 / **13** | 25 / 23 / 22 |

Với S3 và đầu chuyển USB–UART, chọn đúng cổng COM của đầu chuyển và để **USB CDC On Boot = Disabled**. Nếu theo dõi qua USB tích hợp của chip, bật **USB CDC On Boot** và chọn lại cổng hiện ra sau khi nạp. Log khởi động in tên bảng chân, XCLK, PID cảm biến và trạng thái PSRAM. ESP32-S3 mặc định chụp SVGA 800×600 khi có PSRAM. AI Thinker dùng VGA khi có PSRAM. Cả hai dùng QVGA khi chạy bằng RAM trong.

Sau khi lệnh `c` chạy được, mới nối PIR. Tắt nguồn khi đấu dây, cấp nguồn PIR theo thông số của cảm biến, nối chung GND, nối OUT mức logic 3,3 V tới một GPIO đầu vào còn trống. Điền GPIO đó vào `PIR_PIN` và nạp lại. **GPIO13 là PCLK ở bảng S3-EYE**. Với đúng bo AI-Thinker, GPIO13 là lựa chọn cho PIR khi không dùng microSD. Firmware báo lỗi lúc biên dịch nếu khai báo PIR trùng chân camera.

PIR ổn định 60 giây theo mặc định. Đợi OUT về thấp rồi đi ngang qua để tạo cạnh lên. Mỗi lượt hợp lệ cách nhau tối thiểu 5 giây. Khoảng chụp mục tiêu trong một lượt là 333 ms. Gửi ảnh qua mạng chậm sẽ kéo dài khoảng này.

## P2 kết luận một đợt ảnh thế nào?

Mặc định giữ các phát hiện có điểm từ **0,45** và xác nhận mỗi lớp khi thấy ở ít nhất **2 ảnh riêng biệt** trong đợt 5 ảnh. Hai người cùng xuất hiện trên một ảnh chỉ tính một lượt cho lớp người. Hai ảnh xác nhận có thể cách nhau bởi một ảnh mất dấu.

| Kết quả | Điều kiện |
| --- | --- |
| `person` · Có người | Người xuất hiện ở ít nhất 2 ảnh. Vẫn ghi nhận chó/mèo xuất hiện cùng và ghi rõ nếu đợt thiếu ảnh. |
| `pet_only` · Chỉ thấy thú nuôi | Đủ ảnh hợp lệ, ít nhất một lớp chó hoặc mèo đã xác nhận, không có khung nào phát hiện người. |
| `no_target` · Không phát hiện đối tượng mục tiêu | Đủ ảnh hợp lệ, cả đợt không có phát hiện người, chó hoặc mèo vượt ngưỡng. |
| `uncertain` · Chưa đủ bằng chứng | Ví dụ chỉ thấy người ở một ảnh, chỉ thấy mèo ở một ảnh hoặc đợt bị thiếu/lỗi ảnh và chưa xác nhận được người. |

Server trả lời ESP32 ngay sau khi lưu ảnh. P2 chạy riêng trên CPU của PC và phân tích ngay khi đủ số khung. Với loạt thiếu, PC chờ khoảng 3 giây từ khung cuối rồi xử lý phần đã nhận. Ảnh đến muộn sẽ cập nhật báo cáo. Khi khởi động lại, P2 quét cả các đợt cũ trong thư mục lưu. Gửi lại cùng chỉ số và cùng nội dung giữ nguyên một ảnh. Nếu nội dung khác, server trả mã 409.

## Phân tích ảnh P1 đã có

Sau khi đã chạy tệp CMD lần đầu, có thể dừng server và chạy lệnh sau trong PowerShell tại thư mục dự án. Thay đường dẫn trong ngoặc kép bằng thư mục `captures` của bản cũ, bên trong có cấu trúc `cam01/<ma_su_kien>/01.jpg` đến `05.jpg`.

```powershell
.\.venv\Scripts\python.exe .\server\server.py --analyze-only --output "D:\OV3660_P1\server\captures"
```

Lệnh đọc JPEG gốc và ghi báo cáo vào từng thư mục sự kiện. Để chạy thử với ảnh tự chuẩn bị, đặt các JPEG khác nhau của cùng một cảnh theo cấu trúc trên. Khi đổi `BURST_FRAMES` trong firmware, đặt `--frames-per-event` tương ứng trên PC. Có thể điều chỉnh `--confidence` và `--min-hits` ở cả chế độ trực tiếp lẫn chế độ phân tích ảnh cũ. Ví dụ chạy trực tiếp với 3 ảnh xác nhận và ngưỡng 0,50 sau khi dừng server hiện tại.

```powershell
.\.venv\Scripts\python.exe .\server\server.py --p2 --bind 0.0.0.0 --min-hits 3 --confidence 0.50
```

## Nghiệm thu với camera thật

**P1.** Thử lần lượt bằng `t`, `c` và PIR. Mở được 5 JPEG của từng sự kiện trên PC. Ghi lại giá trị `Frame 1 captured +... ms` trên Serial. Đây là thời gian từ lúc firmware bắt đầu đợt chụp đến thời điểm khung đầu được lấy mẫu. Thử ngắt Wi-Fi, nối lại và kích hoạt **một đợt mới**. Khi mất mạng, bo bỏ qua đợt đó và tiếp tục thử nối lại Wi-Fi.

**P2.** Tạo nhiều đợt riêng với người đi qua, chỉ có chó, chỉ có mèo, cảnh trống và người đi cùng thú nuôi. Thử ở khoảng cách và ánh sáng của vị trí lắp thật. Mở ảnh gốc để gán nhãn theo nội dung nhìn thấy. Hai lệnh sau tạo bảng gán nhãn trống và tính kết quả đối chiếu. Chạy lệnh thứ hai sau khi điền cột `thuc_te` bằng `person`, `dog`, `cat`, `none` hoặc tổ hợp như `person+dog`. Dòng chưa điền được bỏ qua. Nếu ảnh nằm ở nơi khác, thêm cùng tham số `--output "đường dẫn captures"` vào cả hai lệnh.

```powershell
py -3 .\server\danh_gia.py --tao-mau nhan_thuc_te.csv
py -3 .\server\danh_gia.py --nhan nhan_thuc_te.csv
```

Công cụ báo số đợt kết luận đúng, số đợt chưa đủ bằng chứng, số lần nhầm đợt chỉ có thú nuôi thành có người, cùng số lần xác nhận đúng, nhầm và bỏ sót từng lớp. Lệnh tạo mẫu cần tên CSV mới để bảo toàn nhãn đã nhập.

## Kiểm thử và xử lý lỗi

Để chỉ chạy P1 bằng Python chuẩn hoặc chạy lại các bài kiểm thử đã đóng gói, dùng các lệnh tương ứng.

| Mục đích | Lệnh |
| --- | --- |
| Chỉ nhận và lưu ảnh P1 | `py -3 .\server\server.py --bind 0.0.0.0` |
| Tự kiểm tra server P1 | `py -3 .\server\test_server.py` |
| Kiểm tra cả P1 và P2 sau khi cài thư viện | `.\.venv\Scripts\python.exe -m unittest discover -s server -p "test_*.py" -v` |

| Hiện tượng | Điểm kiểm tra |
| --- | --- |
| `Camera init error` hoặc PID khác OV3660 | Kiểm tra bảng chân, cáp camera, nguồn và dòng log tên cấu hình bo. |
| Init thành công nhưng lệnh `t` báo thiếu khung | Kiểm tra D0–D7, PCLK, VSYNC, HREF và cài đặt PSRAM theo bo. Trên bo S3 trong video, XCLK mặc định là 10 MHz. So sánh log khởi tạo và dòng kích thước ảnh với sketch CameraWebServer đã chạy. |
| Có IP, lệnh `c` báo mã HTTP âm | Kiểm tra IP của **PC** trong `SERVER_URL`, cổng 8000, firewall mạng riêng và mạng Wi-Fi chung. |
| HTTP 401 / 400 / 415 / 500 | Lần lượt kiểm tra token / dữ liệu gửi / Content-Type JPEG / quyền ghi và ổ NTFS. |
| Thấy JPEG nhưng chưa thấy báo cáo | Kiểm tra `/health` có `"p2": true`, đợi log P2 theo mã sự kiện. Dùng `--analyze-only` để phân tích lại trên thư mục ảnh đã có. |

Đã biên dịch cho ESP32S3 Dev Module (16 MB, OPI PSRAM) và AI Thinker ESP32-CAM. Đã kiểm thử qua HTTP với YOLOX thật trên PC bằng ba ảnh mẫu công khai có người, chó và mèo, tạo 5 biến thể JPEG cho từng ảnh. Đã kiểm tra ảnh thiếu đến muộn, gửi trùng và khởi động lại server giữa đợt. Việc nạp bo, thử PIR, đo độ trễ và chấm kết quả ở góc lắp thực tế cần thực hiện trên thiết bị của bạn.

## MQTT tùy chọn và nguồn mô hình

Để bật MQTT, cài **PubSubClient 2.8**, điền địa chỉ và tài khoản broker trong `settings.h`, rồi đổi `ENABLE_MQTT` thành `1`. Topic `home/cam01/status/online` lưu trạng thái online và dùng LWT khi mất kết nối. Topic `home/cam01/event/motion` mang mã sự kiện khi PIR kích hoạt. HTTP và P2 hoạt động độc lập với broker. Dùng các dịch vụ này trong mạng LAN tin cậy.

- [Sơ đồ chân ESP32-S3-EYE và AI-Thinker của Espressif](https://github.com/espressif/arduino-esp32/blob/master/libraries/ESP32/examples/Camera/CameraWebServer/camera_pins.h)
- [Mô hình YOLOX-S của OpenCV Zoo, bản 2022nov](https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_yolox). Bản ONNX gốc kèm giấy phép Apache 2.0 tại `models/LICENSE.txt`. SHA-256 của mô hình là `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063`.
