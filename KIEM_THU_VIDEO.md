# Kiểm thử P1–P5 v3 trên PC

Phần dưới lưu số liệu v2 và v3. Xem [thử lại bằng video từ camera của bạn trên v3.1](KIEM_THU_CAM_THAT.md).

## So sánh v2 và v3 trên cùng ảnh 360p

Mỗi phiên bản chạy **7 tình huống ở Away và Home, tổng cộng 14 lượt**. Server P5, lưu JPEG, YOLOX-S, YuNet, SFace, yêu cầu chụp lại và đồng hồ chạy thật. Chương trình đóng vai ESP32 gửi HTTP và đọc thời lượng đèn/còi. Khi server xin chụp lại, chương trình gửi 5 khung ở đoạn sau của cùng video. Một đầu nhận trên PC ghi yêu cầu thông báo. Phép thử không đo âm thanh hoặc việc tin đến điện thoại.

| Tình huống tại Away | v2 | v3 |
| --- | --- | --- |
| Người quen (Akiyo) | 5/5 khung có người, ghi sự kiện | 5/5, ghi sự kiện |
| Người đội mũ bảo hộ (Foreman, mặt vẫn rõ) | 5/5, cấp lệnh còi | 5/5, cấp lệnh còi |
| Người ở xa (Coastguard) | 5/5, danh tính chưa rõ, cấp lệnh còi | 5/5, danh tính chưa rõ, cấp lệnh còi |
| Chỉ một khung lộ mặt rõ | 1/5 thấy người, không có cảnh báo | 2/5 thấy người, chỉ 1 khung có mặt rõ. Báo người chưa xác minh rồi cấp lệnh còi |
| Mặt bị làm mờ rất mạnh trong cả loạt | 0/5 thấy người, không có cảnh báo | 0/5 thấy người. Xin chụp lại 1 lần, gửi tin PIR chưa phân loại. Còi tắt |
| Mèo toàn thân | Còi tắt | Còi tắt, mô hình nhận mèo ở 3/5 khung |
| Cận bàn chân mèo | Còi tắt | 0/5 thấy người, kiểm tra lại rồi gửi tin PIR chưa phân loại. Còi tắt |

Ở Home, hai ca làm mờ, người ở xa, người quen ngoài vùng và hai cảnh mèo đều không có lệnh còi. Người đội mũ vẫn lộ mặt rõ được xác nhận là lạ và có lệnh còi. Các clip này dùng vùng cấm trống. Ca người quen đi vào vùng cấm được kiểm tra riêng bằng đầu ra mô hình mô phỏng ở Home, Away, Night và Disarmed.

Hai ca làm mờ dùng cùng video Foreman với vùng mặt được làm mờ thêm. Chọn tỉ lệ phân tích phụ 0,65 khi xem chính các cảnh này. Trong lần đầu áp dụng cho cả ảnh trống, mô hình nhận nhầm cận bàn chân mèo thành người ở 2/5 khung. Bản đóng gói chỉ cho lượt phân tích phụ bổ sung lớp đã thấy trong ít nhất một khung ở kích thước chính. Hai khung khác nhau vẫn là điều kiện tối thiểu. Akiyo được đăng ký bằng hai khung từ cùng video. Toàn bộ phép thử sử dụng trọng số tiền huấn luyện, chưa huấn luyện lại trên ảnh từ bo. Đây là các tình huống kiểm tra phần mềm. Tỉ lệ nhận nhầm và độ nhạy ngoài thực địa cần các buổi quay độc lập.

[CSV v2](nghiem_thu/so_sanh_v2_360p.csv) · [CSV v3](nghiem_thu/so_sanh_v3_360p.csv) · [Chương trình chạy phép so sánh](tests/thu_anh_thap.py).

Để chạy lại, đặt ba nguồn SD `akiyo.y4m`, `foreman.y4m`, `coastguard.y4m` vào cùng một thư mục. Tại gốc dự án, chạy lệnh dưới đây với đường dẫn đầu vào và tên CSV mới. Hai clip mèo đã nằm trong gói. Dùng `--project` để trỏ đến một bản khác khi so sánh. [Nguồn Xiph](https://media.xiph.org/video/derf/).

```powershell
.\.venv\Scripts\python.exe .\tests\thu_anh_thap.py D:\ClipSD .\ket_qua_360p.csv
```

## Độ trễ v3 trên PC

Gửi 5 JPEG Foreman 640×360 qua HTTP cách nhau 333 ms, rồi hỏi đầu ra mỗi 300 ms. Mỗi lượt dùng mã camera mới. Đã chạy 20 cặp v2/v3 xen kẽ và đo từ lúc bắt đầu gửi ảnh đầu tiên đến lúc PC trả lệnh đèn báo trước.

| 20 lượt mỗi bản | v2 | v3 |
| --- | ---: | ---: |
| Trung vị | 1,95 s | 1,95 s |
| Chậm nhất | 1,96 s | 1,96 s |

Đây là cảnh người nhìn rõ trong mạng nội bộ của máy thử. Cảnh mờ có thể cần thêm suy luận hoặc một loạt ảnh mới. Chưa đo PIR vật lý → đèn hay thông báo tới điện thoại trên bo. [Số đo của 20 cặp](nghiem_thu/do_tre_v2_v3_20_cap.csv).

## Dashboard, firmware và kiểm thử tự động

- 44 kiểm thử Python, 4 kiểm thử Node.js. Mô phỏng C++11 kiểm tra giữ còi khi mất mạng, ngắt mạng khi không có PIR, ngăn báo lặp trong cùng một đợt mất mạng và lệnh dừng. Sơ đồ chân PIR, đèn và còi đang chờ đối chiếu.
- Mosquitto và Node-RED chạy thật. Trình duyệt Chromium trên PC dùng khung 390×844 và thao tác cảm ứng. Kéo vùng cấm, lưu, tải lại trang, xóa vùng đều thành công. Khi ghi bằng bản vùng cũ từ PC hoặc điện thoại, server trả 409 và giữ vùng vừa lưu. Khi tắt broker, máy chủ vẫn cấp lệnh cho sự kiện PIR qua HTTP và nút Tắt còi vẫn dừng được lệnh.
- Bài thử đưa chuỗi JPEG dựng từ ảnh nền và một vật chuyển động qua đúng đường HTTP của bo. Server ghi sự kiện `vision`, còn chương trình ghi mẫu thu được JPEG nguyên byte. Che kín ảnh liên tục tạo đúng một sự kiện cần kiểm tra. Đây là ảnh thử phần mềm.
- Telegram và SMS được kiểm tra bằng phản hồi dịch vụ mô phỏng. Chưa gửi đến điện thoại thật. Chưa thử Windows gốc, bo thật, mất nguồn hoặc sụt áp, ban đêm và chạy 72 giờ. [Cách đo tại vị trí lắp](THUC_DIA.md).

## Số đo lịch sử khi nâng từ v1 lên v2

Đã chạy xen kẽ hai bản trong 20 cặp trên cùng máy. Mỗi lượt dùng cùng 5 ảnh Foreman 640×360, gửi qua HTTP cách nhau 333 ms, mã camera mới và ba mô hình thật. Đồng hồ bắt đầu ngay trước khi gửi ảnh đầu. Điểm cuối là lần hỏi đầu tiên nhận được lệnh đầu ra dương. Ở bản cũ là lệnh còi và đèn chung, ở v2 là đèn báo trước. Chu kỳ hỏi trong phép so sánh là 300 ms ở cả hai bản.

| 20 lượt cho mỗi phiên bản | Bản cũ | V2 |
| --- | ---: | ---: |
| Trung vị | 5,57 s | 1,65 s |
| Chậm nhất | 5,87 s | 1,96 s |

Trung vị giảm **3,92 s**. Các lần chạy chưa bao gồm thời gian PIR đánh thức luồng chụp, truyền qua Wi-Fi thực tế, độ trễ mạng điện thoại hoặc GPIO đổi mức. [CSV của cả 20 cặp](nghiem_thu/do_tre_20_cap.csv).

## Bảy video thấp và trung bình

Đã chạy lại trên v3 **7 video chuyển động × 3 cấu hình × 5 khung = 105 khung** với YOLOX-S, YuNet và SFace. Mỗi loạt lấy khoảng 3 ảnh/giây từ mốc 1,8 s. Nguồn gốc đều từ VGA trở xuống. Các mô hình dùng trọng số đóng gói sẵn.

| Mức | Đầu vào | JPEG | Nhòe ngang |
| --- | --- | ---: | ---: |
| Thấp | 320×240 | 36 | 5 px |
| 360p tham chiếu | 640×360 | 50 | 3 px |
| Trung bình | 640×480 | 64 | 3 px |

Ảnh được giữ tỉ lệ khi đổi kích thước. Ở mức 360p, năm cảnh Xiph được đọc trực tiếp từ video gốc. Hai mức còn lại dùng lại bản SD trung gian đã nén và làm mờ từ lần thử trước rồi xử lý theo cấu hình tương ứng. Hai video mèo dùng bản gốc cho cả ba mức.

| Cảnh | Thấp | 360p | Trung bình |
| --- | --- | --- | --- |
| Akiyo | Người 5/5, quen | Người 5/5, quen | Người 5/5, quen |
| Foreman | Người 5/5, lạ | Người 5/5, lạ | Người 5/5, lạ |
| Coastguard | Người 3/5, chưa rõ | Người 5/5, chưa rõ | Người 5/5, chưa rõ |
| Husky, người và chó ở xa | Người 5/5, chó 0/5 | Người 5/5, chó 0/5 | Người 5/5, chó 1/5 |
| Garden | 0/5 cho cả ba lớp | 0/5 cho cả ba lớp | 0/5 cho cả ba lớp |
| Mèo, cận bàn chân | Mèo 0/5 | Mèo 0/5 | Mèo 0/5 |
| Mèo, thấy toàn thân | Mèo 0/5 | Mèo 3/5 | Mèo 3/5 |

Các số trên đếm khung có phát hiện. Akiyo dùng hai khung đăng ký trước đó trong cùng video. Tập này minh họa được luồng xử lý và một số ca bỏ sót ở 360p. Cần buổi quay riêng của nhiều người để đo tỉ lệ nhận nhầm người lạ thành quen, đặc biệt ngoài trời và thiếu sáng. [CSV v3](nghiem_thu/video_21_luot_v3.csv) · [CSV lịch sử v2](nghiem_thu/video_21_luot.csv) · [Nguồn hai video kèm theo](samples/NGUON.md) · [Kho video Xiph](https://media.xiph.org/video/derf/).

## Thử ngay bằng hai video trong gói

Mở **CHAY_P1_P5.cmd** và giữ cửa sổ server mở. Chạy các lệnh sau trong PowerShell tại thư mục đã giải nén. Nhập cùng token với server nếu có lời nhắc. Mã sự kiện hiện ở cuối mỗi lệnh. Tìm mã đó trên bảng PC để xem ảnh và kết quả từng khung. Để so sánh, đổi mức thành `thap` hoặc `trung-binh`. Nguồn `replay` chỉ ghi kết quả.

```powershell
.\.venv\Scripts\python.exe .\server\thu_video.py .\samples\meo_toan_than.ogv --muc 360p --bat-dau 1.8
.\.venv\Scripts\python.exe .\server\thu_video.py .\samples\ban_chan_meo.webm --muc 360p --bat-dau 1.8
```

## Chạy lại các bài kiểm thử

Các kịch bản A–H của bộ kiểm thử luật dùng đầu ra bộ phát hiện, đặc trưng khuôn mặt và đồng hồ mô phỏng. Các phép đo video phía trên chạy mô hình thật.

Lệnh chạy lại kiểm thử ở thư mục gốc của bản giải nén:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s server -p "test_*.py" -v
node --test tests/dashboard.test.js
```

Nếu máy có trình biên dịch C++, chạy thêm `g++ -std=c++11 tests/output_guard.cpp -o output_guard.exe`, rồi `.\output_guard.exe`. Để thử mạch thật, cấu hình GPIO và nạp firmware theo [README](README.md).
