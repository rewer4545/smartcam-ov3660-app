# OV3660 v3.2 · Bàn giao cấu hình USB và tìm server

**22/11/2026.** Nguồn là ZIP v3.1. Trước khi sửa, đã sao lưu toàn bộ `firmware/OV3660_P1` và đối chiếu từng byte với ba tệp trong ZIP nguồn. [Bản sao firmware v3.1](sao_luu/firmware_OV3660_P1_v3_1.zip) · [Mã kiểm tra và đối chiếu phạm vi](nghiem_thu/v3_2/doi_chieu_pham_vi.txt).

## Kết quả từng cấp

Môi trường thử Linux x86-64, Arduino CLI, ESP32 Arduino core 3.0.7, ESP32S3 Dev Module, flash 16 MB, OPI PSRAM, PubSubClient 2.8. Mốc đầu là 57 test Python của v3.1. Mỗi cấp đều chạy lại toàn bộ các test cũ.

| Cấp phần mềm | Python | JS dashboard | C++11 với -Wall -Wextra -pedantic | Biên dịch N16R8 |
| --- | ---: | ---: | --- | --- |
| 1 · Cấu hình NVS, USB và xác nhận online | 62/62 | 4/4 | output_guard, config_store đạt | Bản Serial qua UART dùng 1.014.653 byte chương trình |
| 2 · Thêm UDP và chữ ký | 65/65 | 4/4 | output_guard, config_store, discovery đạt | UART dùng 1.017.841 byte. USB Serial/JTAG tích hợp dùng 1.034.825 byte |

- Cấp 1 kiểm tra trường bắt buộc, giới hạn byte, NVS giả lập, dữ liệu cũ/hỏng, lỗi lưu, lệnh Reset và lệnh Serial bị chia nhỏ. Kiểm tra pySerial bằng một cặp cổng nối tiếp ảo và xác nhận riêng từng lượt cấu hình qua HTTP. [Log test cấp 1](nghiem_thu/v3_2/cap1_tests.txt) · [Log build cấp 1](nghiem_thu/v3_2/cap1_build.txt).
- Cấp 2 thêm kiểm tra HMAC đối chiếu giữa Python và bộ xác minh C++, ràng buộc nonce/camera/IP nguồn/cổng và phản hồi bị sai. Lần liên kết đầu phát hiện khai báo C của `mbedtls_ct_memcmp` thiếu chỉ thị liên kết C++ trong header của bộ công cụ. Bản hiện tại dùng đúng liên kết C và biên dịch thành công. [Log test cấp 2](nghiem_thu/v3_2/cap2_tests.txt) · [Build USB–UART](nghiem_thu/v3_2/cap2_build.txt) · [Build USB Serial/JTAG](nghiem_thu/v3_2/cap2_build_usb_nat.txt).
- Hai lượt chạy công cụ `cai_camera.py` thực, qua cặp cổng ảo và server P5 thật, dùng hai tên Wi-Fi minh họa và hai mã xác nhận khác nhau. PC mỗi lần chỉ chấp nhận đúng lượt hỏi lệnh mới. Trong hai lượt đều không thấy chuỗi mật khẩu hay token thử xuất hiện trên terminal hoặc log server.
- Đã dùng socket thật phát broadcast trong **loopback**. Server trả lời, bộ xác minh C++ chấp nhận đúng cổng HTTP sau khi đổi cổng server. Một phép thử riêng chuyển IP lắng nghe từ `127.0.0.2` sang `127.0.0.3` bằng truy vấn UDP trực tiếp, kiểm tra địa chỉ mới và bác phản hồi cũ. Cần thử lại khi DHCP của router cấp IP mới cho laptop và ESP thật đang nối Wi-Fi. [Log tích hợp](nghiem_thu/v3_2/tich_hop.txt).
- Đã chạy lại Node-RED, Mosquitto và Chromium cảm ứng trên cùng máy với server P5. Đổi chế độ, tắt còi, báo mất camera mô phỏng, vẽ vùng và đường HTTP dự phòng vẫn qua bài kiểm tra. Trình cài PowerShell được kiểm tra cú pháp và thử nhánh chọn/từ chối bằng lệnh Windows mô phỏng. [Log dashboard](nghiem_thu/v3_2/dashboard_hoi_quy.txt) · [Log PowerShell](nghiem_thu/v3_2/powershell.txt).

## Quyết định cho bản demo

Giữ `SIREN_ON_LINK_LOSS=true` như v3.1. Với buổi chỉ trình diễn cài đặt, dùng **Disarmed** và xác nhận bo đã nhận chế độ trong lúc còn online trước khi ngắt Wi-Fi. Khi Home đang bảo vệ, người đã xác nhận vào vùng cấm vẫn kích cảnh báo theo yêu cầu gốc. `settings.h`, `output_lease.h`, luật quyết định, trọng số mô hình và bốn ngưỡng **56 / 35 / 0,45 / 0,25** đã được đối chiếu với v3.1.

## Chưa nghiệm thu thực địa

- Không có bo ESP32-S3 gắn qua cổng vật lý trong môi trường thử. Chưa có log Serial `t`, `c`, năm JPEG gốc, số đo PIR → đèn, thử còi mất Wi-Fi hoặc thử Dialog trên Windows thật.
- Chưa có 1–2 người không chuyên tham gia. Phiếu A và B đang để trống. Thời gian cài, số lần cần trợ giúp, ảnh màn hình thật và tỷ lệ cài thành công đều chưa có số liệu. [Phiếu thử cài](nghiem_thu/v3_2/phieu_cai_thu.csv).
- Chưa có ảnh mới của người quen ở 1/1,5/2 m hay của 3–4 người lạ. V3.2 chỉ sửa cấu hình. Số cũ từ một buổi quay ở 360p là **3/13 lượt xác nhận đúng người quen**. Chưa đo tỷ lệ người lạ bị nhận nhầm là quen, ca ban đêm hoặc chạy liên tục 72 giờ. [Báo cáo ảnh v3.1](KIEM_THU_CAM_THAT.md).
- Chưa chạy Telegram/SMS tới thiết bị thật, điện thoại thật, mất điện toàn PC hay tự khởi động Windows. [Cách ghi nhận ngay tại bo](CAU_HINH_USB.md) · [Tiêu chí thực địa](THUC_DIA.md).

## Tệp thay đổi so với v3.1

**Sửa**

- Thư mục gốc · `HUONG_DAN_NGUOI_DUNG.md`, `HUONG_DAN_P1_P2.md`, `README.md`, `requirements-p5.txt`
- `firmware/OV3660_P1` · `OV3660_P1.ino`
- `server` · `console.py`, `server.py`
- `windows` · `cai_dat.ps1`, `python.ps1`

**Thêm**

- Thư mục gốc · `CAU_HINH_USB.md`, `KIEM_THU_V3_2.md`, `cai_camera.cmd`
- `firmware/OV3660_P1` · `config_store.h`, `discovery_protocol.h`, `provision.h`, `server_discovery.h`
- `nap_san/ESP32S3_N16R8/USB_CDC` · `OV3660_P1.bin`, `SHA256.txt`, `boot_app0.bin`, `bootloader.bin`, `partitions.bin`
- `nap_san/ESP32S3_N16R8/USB_UART` · `OV3660_P1.bin`, `SHA256.txt`, `boot_app0.bin`, `bootloader.bin`, `partitions.bin`
- `nghiem_thu/v3_2` · `cap1_build.txt`, `cap1_tests.txt`, `cap2_build.txt`, `cap2_build_usb_nat.txt`, `cap2_tests.txt`, `dashboard_hoi_quy.txt`, `doi_chieu_pham_vi.txt`, `phieu_cai_thu.csv`, `powershell.txt`, `tich_hop.txt`
- `sao_luu` · `firmware_OV3660_P1_v3_1.zip`
- `server` · `cai_camera.py`, `discovery.py`, `test_discovery.py`, `test_usb_setup.py`, `usb_receipts.py`
- `tests` · `config_store.cpp`, `discovery.cpp`
- `windows` · `cai_camera.ps1`

