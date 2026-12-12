# Smart Cam OV3660 · Hệ thống Camera An Ninh AI Cục Bộ (ESP32-S3 + PC + Android)

> **Tải ứng dụng Android (`v1.1.0`, miễn phí, không cần Tailscale):**
> - [Tải trực tiếp `SmartCamOV3660.apk`](https://github.com/rewer4545/smartcam-ov3660-app/releases/download/v1.1.0/SmartCamOV3660.apk) · [Trang Release](https://github.com/rewer4545/smartcam-ov3660-app/releases/tag/v1.1.0) · [Mã QR tải app](android_app/MA_QR_TAI_APP.png)
> - **Báo cáo đồ án:** [docs/BAO_CAO_DO_AN.md](docs/BAO_CAO_DO_AN.md) · **Kịch bản demo & slide:** [docs/KICH_BAN_DEMO_VA_SLIDE.md](docs/KICH_BAN_DEMO_VA_SLIDE.md)
> - **Hướng dẫn app Android (LAN tự tìm UDP 37020 + 4G HTTPS):** [android_app/README.md](android_app/README.md)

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

## Hệ thống ra quyết định thế nào

Chế độ ban đầu là **away**. PC lưu chế độ theo camera trong SQLite. ESP32 lưu lần thay đổi chế độ đã nhận vào NVS để dùng khi liên lạc bị ngắt. Đổi chế độ hoặc bấm **Tắt còi** cũng hủy các cảnh báo đang chờ cho camera đó.

| Tình huống | Disarmed | Home | Away / Night |
| --- | --- | --- | --- |
| Chó/mèo, hoặc người quen ngoài vùng cấm | Ghi | Ghi | Ghi |
| Bất kỳ người nào trong vùng cấm, kể cả người quen | Ghi | Báo trước 2 giây | Báo trước 2 giây |
| Người lạ đã xác nhận qua nhiều khung | Ghi | Báo trước 5 giây | Away 10 giây, Night 5 giây. Nếu đồng thời ở vùng cấm, ưu tiên 2 giây |
| Đã xác nhận có người, danh tính chưa rõ ngoài vùng | Ghi | Ghi | Xác minh 12 giây. Nếu vẫn chưa rõ, báo trước 10 giây ở Away hoặc 5 giây ở Night rồi còi |

Bảng trên mô tả sự kiện từ PIR. Cảnh báo trước bật đèn và cấp lệnh còi sau thời gian chờ nếu sự kiện còn hiệu lực. Nếu chỉ phát hiện qua ảnh, hệ thống có thể bật đèn và gửi cảnh báo đến chủ nhà. Còi xâm nhập cần có PIR. Video phát lại và Serial chỉ ghi sự kiện.

Nếu PIR kích ở Away/Night mà loạt ảnh đầu chưa đủ xác nhận người hoặc thú, PC xin một loạt mới. Nếu vẫn thiếu bằng chứng, PC gửi tin **PIR có chuyển động, ảnh chưa đủ để phân loại**, tối đa một lần mỗi phút cho từng camera. Trường hợp này không bật còi. Nếu mỗi loạt có một khung thấy người, hai khung phải có nội dung khác nhau và vị trí người khớp nhau mới được chuyển sang xác minh.

Ở Away/Night, khi PIR kích và mô hình chỉ thấy thú, PC cũng xin một loạt kiểm tra. Nếu hai loạt cùng nhận ra một loài, hệ thống chỉ ghi sự kiện. Nếu loạt sau xác nhận có người, hệ thống áp dụng luật người. Nếu hai lượt đưa ra các loài khác nhau hoặc lượt sau vẫn chưa phân loại được, PC phát thông tin **hai lượt phân loại thú nuôi chưa nhất quán** theo giới hạn một tin/phút, còi tắt. Nếu không lấy được ảnh kiểm tra kịp, PC ghi **đã thấy thú, thiếu ảnh chụp lại**. Người bị nhận nhầm cùng một loài thú trong cả hai loạt vẫn có thể bị bỏ sót.

Khi góc nhìn chính không xác nhận được người, P5 có thể xét khung người YOLOX ở tỷ lệ thứ hai. Chỉ bổ sung kết quả khi YuNet đặt được mặt vào đúng khung người và vị trí khớp trên ít nhất hai JPEG khác nhau. Mặt mờ có thể giúp phát hiện có người. Quyết định nhận quen vẫn phải vượt đầy đủ điều kiện chất lượng, điểm so khớp và số khung xác nhận.

Khi đã có bằng chứng người chưa rõ, đèn bật và PC có thể gửi Telegram. Một sự kiện trực tiếp dùng tối đa hai vé chụp bổ sung. Chỉ vé do PC cấp cho đúng camera và sự kiện còn hiệu lực mới được dùng để xác minh. Trong thời gian chờ, kết quả người quen có thể hủy cảnh báo khi chỉ có một người, loạt ảnh đầy đủ và khung bao mới phù hợp vị trí người đang theo dõi. Nhiều người, vị trí mơ hồ hoặc lý do vùng cấm không được tự hủy bằng khuôn mặt. Nút **Tắt còi** có hiệu lực cả trong thời gian báo trước.

Khi hết cửa sổ mà mặt vẫn mờ, nhãn khuôn mặt giữ là **chưa rõ**. Sự kiện có thể báo với lý do **người chưa xác minh**. Danh sách người quen trống cũng có thể dẫn đến nhánh này ở Away/Night. Xem trạng thái thực tế trên bảng điều khiển. Trang HTML cạnh ảnh ghi bằng chứng của riêng loạt ảnh đó.

PC cấp còi **30 giây** cho một cảnh báo. Khi mất Wi-Fi hoặc PC trong lúc còi đang kêu, bo duy trì phần thời gian còn lại. Khi đang canh gác mà có PIR, gửi ảnh lỗi và hai lần hỏi PC liên tiếp không thành công, bo tự nháy đèn khoảng 5 giây kể từ PIR rồi bật còi tối đa 30 giây. Giữa hai lượt báo cục bộ hoàn chỉnh có 60 giây nghỉ. Khi mất mạng, nhánh PIR cục bộ cũng có thể báo do vật nuôi. Nếu chỉ đứt liên lạc với PC, mặc định bo đang ở Home, Away hoặc Night và từng nhận phản hồi hợp lệ trong lần khởi động này cũng tự báo một lượt sau khoảng 30 giây mất liên lạc, nháy đèn 5 giây rồi cấp còi 30 giây. Nếu kết nối trở lại trong 5 giây nháy đèn, bo hủy báo trước. Nếu còi cục bộ đã kêu, bo giữ đến hết thời lượng hoặc khi chủ tắt. Để chỉ cho phép báo cục bộ khi PIR kích, đặt `SIREN_ON_LINK_LOSS=false`. Ở Disarmed, mất liên lạc không kích còi. Cảnh báo trên bo cần GPIO ngõ ra đã được cấu hình và tầng công suất phù hợp. Trong Night, PIR bật đèn hỗ trợ khoảng 300 ms trước ảnh đầu, giữ tối đa 8 giây cho một lần kích.

Firmware dùng watchdog, thử khởi động lại sau 10 giây khi camera khởi tạo lỗi và tối đa một lần trong một đợt mất Wi-Fi kéo dài trên 5 phút. Bo tránh việc chủ động khởi động lại ở giữa một lượt báo. Cấu hình XGA có tên `EXPERIMENT_XGA`, mặc định tắt. Chỉ dùng để so sánh riêng khi có PSRAM.

## Khi PIR đang ổn định và khi góc nhìn thay đổi

Với `ENABLE_SCENE_PROBES=true`, bo gửi một JPEG mỗi khoảng 1 giây khi rảnh và có Wi-Fi. PC so sánh các ảnh liên tiếp. Khi thay đổi qua hai lần lấy mẫu, PC gom một loạt ảnh và chạy mô hình. Trong khoảng 10 giây sau sự kiện PIR, PC tránh tạo thêm sự kiện ảnh trùng. Ảnh xem gần nhất được cung cấp trong tối đa 15 giây. Sự kiện được lưu trên PC.

Nếu ảnh tối hoặc đồng màu kéo dài, hay khung cảnh khác rõ so với cảnh chuẩn ít nhất 8 giây, dashboard hiển thị lý do để chủ kiểm tra. PC gửi Telegram hoặc SMS theo cấu hình. Tắt đèn, đồ vật lớn chắn ống kính và việc xoay camera có thể cho tín hiệu tương tự. Bấm **Đặt lại cảnh chuẩn** sau khi chủ ý đổi góc lắp và đã kiểm tra hình. Tại chế độ Disarmed, PC vẫn cung cấp ảnh gần nhất để cấu hình.

## Nâng cấp từ bản cũ

Dừng hai server trước khi chép `server/captures` và `server/state` từ bản cũ sang thư mục mới. Trình cài trên cùng tài khoản Windows tự dùng lại hồ sơ đã lưu. Dùng `cai_camera.cmd` để chuyển Wi-Fi và HTTP sang NVS. Nếu bo có dây PIR/relay/đèn hoặc cấu hình MQTT riêng, chuyển đúng các giá trị đó vào `settings.h` trước khi nạp. Bản sao nguyên firmware v3.1 nằm trong `sao_luu/firmware_OV3660_P1_v3_1.zip`.

## Các bước tiếp theo trong gói

- [Điều khiển trên điện thoại, Mosquitto, Telegram, SMS và khởi động cùng Windows](DIEN_THOAI.md).
- [Đối chiếu v2/v3 bằng video 360p, số đo trên PC và ca còn bỏ sót](KIEM_THU_VIDEO.md).
- [Bộ nghiệm thu trên bo, hiệu chuẩn ở 1–3 m và ghi log 72 giờ](THUC_DIA.md).

Mô hình tiền huấn luyện và giấy phép đi kèm trong `models`. Phiên bản này giữ ngưỡng kích thước mặt 56 px, độ nét ảnh căn chuẩn 35, ngưỡng nhận quen 0,45 và ngưỡng người lạ 0,25. Một buổi quay màn hình chưa đủ để xác nhận mức thử 44 px / 20 hoặc tỉ lệ người lạ bị nhận nhầm thành quen.
