# Smart Cam OV3660 · Hệ thống Camera An Ninh AI Cục Bộ (ESP32-S3 + PC + Android)

> **Tải ứng dụng Android:**
> - [Tải trực tiếp `SmartCamOV3660.apk`](https://github.com/rewer4545/smartcam-ov3660-app/releases/download/v1.1.0/SmartCamOV3660.apk) · [Trang Release](https://github.com/rewer4545/smartcam-ov3660-app/releases/tag/v1.1.0) · [Mã QR tải app](android_app/MA_QR_TAI_APP.png)

## Tổng quan bản P1–P5 v3.2+

ESP32-S3-CAM chụp loạt 5 JPEG (SVGA 800×600) và phát video trực tiếp MJPEG theo yêu cầu. PC lưu ảnh cục bộ, chạy YOLOX-S, YuNet, SFace, áp dụng chế độ canh gác và cung cấp giao diện quản trị 4 thẻ trên PC (`http://127.0.0.1:8000/`), ứng dụng Android gốc (`SmartCamOV3660.apk` + `/mobile` + `/tai-app`) cùng cầu nối Node-RED/MQTT. Bản này gồm firmware, server, ba mô hình ONNX, dự án Android Gradle (`targetSdk 36`), hai video dùng thử và bộ kiểm thử tự động (80/80 Python, 5/5 JS, 3/3 C++).

Đã đối chiếu firmware với sketch CameraWebServer bạn cung cấp và chạy nhận diện trên vùng camera trong video của bạn. [Kết quả kiểm thử OV3660 và các trường hợp bỏ sót](KIEM_THU_CAM_THAT.md).

**Bắt đầu trên Windows** bằng [hướng dẫn một trang](HUONG_DAN_NGUOI_DUNG.md). V3.2 cho phép cài lại Wi-Fi qua USB và tìm HTTP server khi laptop đổi IP. [Kết quả và tệp thay đổi của v3.2](KIEM_THU_V3_2.md).

## Chạy trên PC và bo

1. Giải nén vào một thư mục riêng trên ổ NTFS. Dùng Windows 64-bit và Python 3.10–3.13. Bấm **cai_dat.cmd**, lưu token và mật khẩu được sinh lần đầu. Trả lời riêng từng lựa chọn cho Windows. PC cần Internet để cài thư viện lần đầu. Sau khi server sẵn sàng, trình duyệt mở trang **Kiểm tra hệ thống**. Đăng nhập bằng CAMERA_TOKEN. Chạy **CHAY_P1_P5.cmd** để mở server vào những lần sau.
2. Lắp thử phần mềm trước cũng được. Trong PowerShell tại thư mục dự án, chạy lệnh ở [KIEM_THU_VIDEO.md](KIEM_THU_VIDEO.md) để phát một trong hai video có sẵn ở mức 360p.
3. Trong Arduino IDE cài **esp32 by Espressif Systems 3.0.7** và **PubSubClient 2.8**. Mở `firmware/OV3660_P1/OV3660_P1.ino`. Với N16R8, chọn **ESP32S3 Dev Module**, flash **16 MB**, PSRAM **OPI**. Cấu hình S3 khớp cả 16 mục chân với `CAMERA_MODEL_ESP32S3_EYE` trong sketch bạn gửi. Firmware dùng XCLK 10 MHz, lật dọc, độ sáng +1 và bão hòa 0. Khi có PSRAM, mặc định chụp SVGA 800×600, JPEG 10, giống cấu hình trong sketch thử cam. Đặt `S3_USE_SKETCH_SVGA=false` để thử VGA 640×480. Chế độ XGA thử nghiệm có ưu tiên cao hơn khi bật. GPIO13 là PCLK trên bảng chân này. Xem [bảng chân và cách chọn cổng COM](HUONG_DAN_P1_P2.md).
4. Nạp v3.2 một lần. Có thể dùng [bản BIN đã biên dịch cho N16R8](CAU_HINH_USB.md#nap-lan-dau). Đóng Serial Monitor, cắm USB và bấm **cai_camera.cmd**. Điền mật khẩu Wi-Fi trong ô nhập ẩn, chờ camera online. Khi dùng phần cứng cảnh báo, điền GPIO thực tế cho PIR, đèn và còi vào `settings.h` rồi biên dịch. MQTT dùng tài khoản và địa chỉ broker riêng.
5. Mở lại Serial ở **115200**. Gửi `t` để kiểm tra JPEG, `c` để gửi 5 ảnh. Kiểm tra cùng một thư mục tại `server/captures/<camera>/<sự kiện>/`. Khi thử còi có chủ ý, dùng nút **Thử còi 3 giây**.

## Người quen và vùng cấm

Dùng 2–12 ảnh khác nhau của mỗi người, mỗi ảnh có đúng một mặt đủ rõ. Chạy từ thư mục dự án, thay tên và đường dẫn bên dưới bằng dữ liệu của bạn. Đăng ký lại cùng tên sẽ thay mẫu. PC lưu đặc trưng trong `server/state/nguoi_quen.json` và nạp mẫu mới ở lần phân tích tiếp theo.

```powershell
.\.venv\Scripts\python.exe .\server\faces.py --ten "An" --anh "D:\AnhCam\An1.jpg" "D:\AnhCam\An2.jpg"
```

Trên điện thoại, đăng nhập dashboard, bấm **Vẽ vùng cấm**, kéo từ một góc đến góc đối diện trên ảnh rồi bấm **Lưu vùng**. Trên PC có thể kéo hình chữ nhật hoặc nhập tọa độ. Hai màn hình dùng chung vùng của camera và báo khi có người vừa sửa vùng ở thiết bị khác. Phần mềm kiểm tra điểm giữa cạnh dưới khung bao của từng người. Vùng được xác nhận khi cùng người xuất hiện trong vùng ở ít nhất 2 khung. Ngoài hình chữ nhật là vùng an toàn.

