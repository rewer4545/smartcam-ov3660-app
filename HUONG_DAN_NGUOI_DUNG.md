# Cài camera OV3660 v3.2 trên Windows

**Chuẩn bị** laptop Windows 64-bit, Python 3.10–3.13 64-bit, mạng Wi-Fi 2,4 GHz và cáp USB truyền dữ liệu. Laptop cần Internet lần đầu để cài thư viện. Có thể thử ảnh trước khi đấu PIR hay còi.

1. **Cài trên laptop.** Đóng cửa sổ server của bản cũ. Giải nén ZIP vào thư mục riêng trên ổ NTFS, bấm đúp **cai_dat.cmd**. Lưu `CAMERA_TOKEN` và mật khẩu hiện ở lần đầu. Trình cài hỏi riêng bốn việc. Gõ **c** rồi Enter để đồng ý, hoặc Enter để bỏ qua. **TCP 8000** cho camera gửi ảnh và hỏi lệnh. **UDP 37020** cho camera tự tìm lại laptop khi IP đổi. Hai lựa chọn còn lại là giữ laptop thức khi cắm điện và tự chạy server khi Windows khởi động.
2. **Mở bảng kiểm tra.** Trình duyệt mở trên laptop. Đăng nhập bằng `CAMERA_TOKEN`, mở **Kiểm tra hệ thống** và nhìn dòng **Mô hình**. Khi hiện **Đã nạp 3/3**, giữ cửa sổ server mở. Nếu laptop chỉ dùng PIN, có thể bỏ qua tự khởi động và mở **CHAY_P1_P5.cmd** vào lần sau.
3. **Cắm bo bằng USB.** Bo đã nạp **v3.2** có thể dùng ngay ở bước 4. Bo mới, bo đang chạy Freenove hoặc v3.1 cần [nạp firmware một lần](CAU_HINH_USB.md#nap-lan-dau). Chọn bộ BIN USB–UART hoặc USB Serial/JTAG đúng cổng của bo ESP32-S3 N16R8.
4. **Bấm đúp cai_camera.cmd.** Đóng Arduino Serial Monitor nếu đang mở. Công cụ tự dò COM, hỏi lại tên Wi-Fi và cho nhập mật khẩu ẩn. Khi có nhiều COM hoặc nhiều IPv4, chọn cổng của bo và IPv4 của laptop cùng mạng với camera. Giữ cáp cho tới khi hiện **Camera cam01 đã online**. Có thể chạy lại bước này để đổi Wi-Fi.
5. **Lấy 5 ảnh đầu tiên.** Sau khi cửa sổ cài đã đóng cổng COM, mở Serial Monitor ở **115200**, gửi `t` rồi `c`. Kiểm tra `Camera test: JPEG OK` và `Saved 5/5 frames`. Ảnh `01.jpg`–`05.jpg` nằm trong thư mục sự kiện vừa tạo tại `server/captures/cam01/`.

![Ví dụ trang kiểm tra trên PC dùng ảnh thử, camera vật lý chưa kết nối](docs/kiem_tra_he_thong.png)

| Khi gặp | Cách xử lý |
| --- | --- |
| Chưa thấy COM hoặc bo chưa trả lời `CFG?` | Dùng cáp có truyền dữ liệu, chọn đúng COM và đóng Serial Monitor. Kiểm tra đã nạp **v3.2**. |
| Nhập mật khẩu xong vẫn chưa online | Chạy lại **cai_camera.cmd**. Kiểm tra tên và mật khẩu Wi-Fi 2,4 GHz. Nếu laptop dùng Ethernet, nhập tên Wi-Fi của bo. |
| PC thấy mô hình, bo có IP nhưng không gửi được ảnh | Kiểm tra hai thiết bị cùng LAN, Windows ở mạng **Private**, quyền TCP 8000 đã mở và server vẫn chạy. |
| IP laptop vừa đổi | Kiểm tra UDP 37020 trên mạng riêng và chờ vòng tìm kế tiếp (khoảng 15 giây). Nếu router chặn broadcast, cắm USB và chạy lại **cai_camera.cmd** để lưu IP mới. |
| Trang PC báo sai token | Đăng nhập bằng **CAMERA_TOKEN** đã lưu. Mật khẩu dashboard điện thoại thuộc tài khoản **chu_nha**. |

Trang kiểm tra trên laptop ở **http://127.0.0.1:8000/#kiem-tra**. [Hướng dẫn mở dashboard trên điện thoại](DIEN_THOAI.md).
