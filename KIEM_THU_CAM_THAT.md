# OV3660 · Kết quả trên video của bo và bản gộp v3.1

**Ngày 22/11/2026.** Đã dùng sketch Freenove, video thử camera, bản vá v2.1 và báo cáo Sonnet do bạn cung cấp. Có thể bắt đầu nạp firmware P1–P5 và lấy JPEG. Việc nghiệm thu chống trộm tại vị trí lắp còn chờ dữ liệu ở cuối trang.

## Cấu hình nào đã chạy

Sketch quay video chọn `CAMERA_MODEL_ESP32S3_EYE`. Bảng chân S3 của dự án khớp 16/16 trường. XCLK 10 MHz, JPEG 10, hai bộ đệm khi có PSRAM, lật dọc, độ sáng +1 và bão hòa 0. Bản gộp chọn mặc định SVGA 800×600 khi có PSRAM theo sketch. Có thể thử VGA bằng `S3_USE_SKETCH_SVGA=false`. Tinh chỉnh tương phản và độ sắc bằng `TUNE_CONTRAST_SHARPNESS` là tùy chọn. Ngõ PIR/còi/đèn ban đầu là `-1` để chủ nhà điền theo dây thực tế. GPIO13 đang làm PCLK.

Firmware gộp đã biên dịch bằng Arduino CLI với core ESP32 3.0.7, ESP32S3 Dev Module, flash 16 MB, OPI PSRAM. Video do sketch Freenove tạo. Hiện còn thiếu log Serial và JPEG gốc từ chính bản gộp.

## Có phát hiện người trong từng loạt 5 ảnh?

OBS ghi màn hình 1280×720, 30 khung/giây, dài 86,87 giây. Hình camera hiển thị chỉ chiếm **480×320** ở tọa độ (374,159). Đã cắt bỏ trang web và che ô nút điều khiển ở góc trên phải. Con trỏ vẫn có thể xuất hiện trong vùng camera. Đã xem và đánh nhãn 30 loạt tách rời, mỗi loạt 5 khung cách nhau khoảng 333 ms, có **20 loạt có người và 10 loạt không có người**. Cùng một người, một buổi và một góc quay. Ba dòng dưới dùng lại đúng các mốc hình này.

| Ảnh đưa vào | v3 thấy người | v3.1 thấy người | Cảnh trống bị gọi là người, v3.1 |
| --- | ---: | ---: | ---: |
| Thấp 320×240, JPEG 36, nhòe ngang 5 px | 9/20 | **16/20** | 0/10 |
| Như hiển thị 480×320, JPEG 72 | 18/20 | **18/20** | 0/10 |
| 360p 640×360, JPEG 50, nhòe ngang 3 px | 18/20 | **18/20** | 0/10 |

Với ảnh thấp, v3.1 yêu cầu khung người của YOLOX ở tỉ lệ phụ khớp vị trí mặt YuNet trên ít nhất hai JPEG khác nhau trước khi bổ sung nhãn người. Các ca cải thiện được dùng trong quá trình sửa nên bảng trên là kiểm thử hồi quy cùng buổi. Phép 360p có nội suy từ vùng 480×320. Việc huấn luyện lại mô hình và đo độ nhạy theo khoảng cách vẫn chờ dữ liệu độc lập.

**Lỗi quan sát được.** Ở 360p giây 82 và 84, người ngược sáng lần lượt bị nhận là chó và mèo. Ở giây 69, quạt trong cảnh trống bị nhận là mèo. Khi phát lại hai lượt ngược sáng liên tiếp bằng giao thức PIR giả lập ở Away, PC xin thêm một lượt, gửi thông tin chưa phân loại tới đầu nhận HTTP thử nghiệm và để còi tắt. Hai lượt cùng nhầm thành một loài vẫn có thể bỏ sót người. Trong một lần chạy nhiều phép suy luận cùng lúc, bài kiểm tra ca có người dừng khi còn ở bước báo trước. Lần chạy lại theo dõi lâu hơn đã thấy cả đèn và lệnh còi. Chưa đo được thời gian từ cạnh PIR thật. Clip này không có chó/mèo thật để đo báo giả do thú.

[Số liệu trước khi sửa](nghiem_thu/doi_chieu_bo_v3.csv) · [Kết quả theo từng loạt](nghiem_thu/video_bo_30_luot.csv) · [Kết quả từng khung](nghiem_thu/video_bo_tung_khung.csv) · [Lượt thử qua HTTP](nghiem_thu/thu_pir_video_bo.csv).

## Nhận lại người quen

Hai ảnh tham chiếu tạm ở giây 41 và 47,667. Thử 13 lượt có người về sau trong chính buổi đó, theo luật xác nhận nhiều khung của P5. Xác nhận đúng **2/13** ở 320×240, **2/13** ở ảnh hiển thị và **3/13** ở 360p. Ở 320×240, một lượt của chính người này bị gắn là lạ. Trên ảnh hiển thị, trong 100 khung được đánh nhãn có người, YuNet thấy mặt ở 61 khung. Chỉ 18 khung qua toàn bộ bộ lọc nhận danh tính. Có 20 khung bị loại vì kích thước hoặc cắt mép, 19 vì mờ hoặc tương phản thấp và 4 vì góc mặt. Không lưu mẫu mặt dùng cho phép thử vào gói bàn giao.

Chưa thể đo người lạ bị nhận nhầm là quen với clip một người. Giữ ngưỡng gốc **MIN_FACE 56 px, MIN_DETAIL 35, KNOWN 0,45, UNKNOWN 0,25**. Cần ảnh riêng của người lạ và các buổi ghi độc lập để đối chiếu mục tiêu ≤5%. [Kết quả 13 lượt](nghiem_thu/tu_doi_chieu_cung_buoi.csv).

## Chạy lại phép hiệu chuẩn của Sonnet

Dùng công cụ trong bản vá, đúng lệnh cắt (380,165,470,310), hệ số 1,667, lấy một khung mỗi 0,5 s từ giây 36 đến trước giây 86. Các kết quả dưới tính **từng khung trong đoạn thời gian**, gồm cả lúc người ra ngoài hình. Phép “qua lọc” ở đây chỉ kiểm tra cắt khung, kích thước, độ nét và tương phản trên mặt phát hiện được. P5 còn kiểm tra tư thế và nhiều khung trước khi xác nhận danh tính.

| Trên 100 khung | JSON do Sonnet gửi | Chạy lại bằng mô hình trong gói |
| --- | ---: | ---: |
| YOLOX thấy người | 60 | 64 |
| YuNet thấy mặt | 24 | 24 |
| Qua lọc chất lượng cơ bản | 10 | 9 |
| Bề ngang mặt trung vị sau quy đổi | 229,25 px | 228,87 px |

Trong phép chạy lại, bộ đếm thay đổi hình cho p10/trung vị/p90 bằng **1 / 7 / 10** thay đổi mỗi giây, tối đa 17 trên đoạn đã chọn (Sonnet ghi tối đa 16). Đây là thay đổi vượt ngưỡng giữa hai khung OBS liên tiếp trong vùng hiển thị. Cần JPEG hoặc log từ bo để đo nhịp cảm biến. Khi thu nhỏ ảnh, ở khoảng cách **mô phỏng** 1,6 m có 4/11 khung thử qua lọc, ở 2 m có 1/11. Cột qua lọc trong đường cong này giữ phép tính của v2.1 chỉ gồm kích thước, độ nét và tương phản. Khoảng cách gốc 0,4 m là giả định. Chưa có phép đo ở các vạch 1/1,5/2/3 m. [JSON của Sonnet](nghiem_thu/sonnet_video_2026-11-21.json) · [JSON đo lại](nghiem_thu/do_lai_hieu_chuan.json).

Từ thư mục dự án, thay đường dẫn MP4 bằng tệp của bạn.

```powershell
.\.venv\Scripts\python.exe .\tests\do_video_bo.py "D:\Cam\2026-11-21 21-33-30.mp4" .\ket_qua_bo --doi-chieu
.\.venv\Scripts\python.exe .\server\phan_tich_video.py "D:\Cam\2026-11-21 21-33-30.mp4" --vung 380,165,470,310 --he-so 1.667 --bat-dau 36 --ket-thuc 86 --ra .\hieu_chuan_lai.json
```

## Dashboard, cài đặt và các cổng còn mở

Mosquitto 2.0.21 chạy thật với quyền `dashboard` trong gói. Hai đăng ký `home/+/status/#` và `home/+/event/#` đều trả SUBACK QoS 1. Tài khoản nhận tin của `cam01` ở cả hai nhóm. Một tài khoản thử riêng xác nhận tin đã phát ở `cam02`, dashboard không nhận tin này. Các quyền `dashboard` vẫn giới hạn ở `cam01`. Flow hiện có 42 node, gồm hai đầu vào MQTT và một đầu ra MQTT.

Node-RED, Mosquitto, PC P5 và Chromium cảm ứng 390×844 chạy cùng máy qua loopback. Một lượt đổi chế độ đi đến phản hồi HTTP cho ESP mô phỏng sau **0,089 s**. Lệnh tắt còi về 0 sau **0,032 s**. Dashboard báo mất camera sau **30,053 s** kể từ lúc thiết bị mô phỏng ngừng hỏi lệnh. Đã vẽ/xóa vùng bằng thao tác kéo, thử lệnh dừng khi broker tắt. Trình duyệt PC đã mở ảnh JPEG thử, nhận đúng trạng thái 3 mô hình, broker, và phân biệt ảnh phát lại với bo chưa online. Các số thời gian này chỉ mô tả lần chạy trên cùng máy. [Kết quả kiểm tra và biên dịch](nghiem_thu/kiem_thu_phan_mem.txt).

| Cổng | Phần còn phải làm |
| --- | --- |
| 1 · Nạp v3.1 | Log khởi động, lệnh `t`, `c` và 5 JPEG gốc cùng mã sự kiện trên laptop. Chưa có nạp bo thật hoặc Arduino IDE chạy trực tiếp. |
| 2 · Hiệu chuẩn | Chụp các khoảng cách đã đánh dấu, ghi số byte, kích thước, thời gian burst, ánh sáng và góc nhìn thực. |
| 3 · Phần cứng | Chưa đấu và thử PIR/relay/đèn/còi. Cần W-01…10, FS-01…03, độ trễ từ PIR tới đèn và tới điện thoại, mất nguồn/brownout. |
| 4 · Máy chủ và điện thoại | Chưa thử trên Windows thật, người cài mới, khởi động nguội, DPAPI, tường lửa, chế độ ngủ hay Scheduled Task thật. Chưa thử ESP nối MQTT, điện thoại vật lý, HTTPS/Tailscale, Telegram/SMS tới người nhận hoặc thiết bị giám sát độc lập khi cả PC và Node-RED mất nguồn. |
| 5 · Nhận diện | Tối thiểu 5 người lạ, nhiều buổi quay tách riêng. Thử Home/Away, thú nuôi thật và ban đêm có đèn. |
| 6 · Độ ổn định | Chạy đủ 72 giờ tại chỗ sau các cổng trước. Chưa đủ dữ liệu để bàn giao canh gác. |

Trên bản gộp, nhánh JPEG định kỳ đã phát hiện chuyển động khi PIR chờ ổn định và đã ghi cảnh báo che ống kính trong bài thử bằng ảnh tạo trên PC. Thay đổi góc cảnh cũng có bài kiểm tra tự động. Những phép thử này còn cần lặp lại khi có bo tại chỗ. Dọn ảnh cũ mặc định tắt, đặt `CAPTURE_RETENTION=1` mới bật.

Phần cài laptop đã có trong gói A. Gói cấu hình USB B1 chờ qua cổng bo và quyết định sau thử. OTA, NTP trên firmware và chống giả mạo qua ảnh/màn hình còn ở ngoài lần bàn giao này. Khi chưa có hệ thống riêng được cấp nguồn độc lập, cảnh báo điện thoại lúc toàn bộ PC mất nguồn vẫn còn là yêu cầu mở. [Hướng dẫn một trang](HUONG_DAN_NGUOI_DUNG.md) · [Các phép nghiệm thu tại nơi lắp](THUC_DIA.md).

## Các tệp thay đổi so với v3

**Đã sửa**

- Thư mục gốc · `DIEN_THOAI.md`, `HUONG_DAN_P1_P2.md`, `KIEM_THU_VIDEO.md`, `README.md`, `THUC_DIA.md`
- `firmware/OV3660_P1` · `OV3660_P1.ino`, `settings.h`
- `integrations` · `node-red-flow.json`
- `server` · `actions.py`, `console.py`, `guard.py`, `p2.py`, `report.py`, `scene.py`, `server.py`, `test_e2e_rules.py`, `thu_video.py`, `uploads.py`, `watch.py`
- `server/web` · `app.css`, `app.js`, `index.html`
- `tests` · `thu_anh_thap.py`
- `windows` · `cau_hinh.ps1`, `profile.ps1`, `server.ps1`, `tu_khoi_dong.ps1`

**Thêm mới**

- Thư mục gốc · `HUONG_DAN_NGUOI_DUNG.md`, `KIEM_THU_CAM_THAT.md`, `cai_dat.cmd`
- `docs` · `kiem_tra_he_thong.png`
- `nghiem_thu` · `do_lai_hieu_chuan.json`, `doi_chieu_bo_v3.csv`, `kiem_thu_phan_mem.txt`, `sonnet_video_2026-11-21.json`, `thu_pir_video_bo.csv`, `tu_doi_chieu_cung_buoi.csv`, `video_14_luot_v3_1.csv`, `video_21_luot_v3_1.csv`, `video_bo_30_luot.csv`, `video_bo_tung_khung.csv`
- `server` · `diagnostics.py`, `phan_tich_video.py`, `test_diagnostics.py`, `test_presence.py`, `test_video_roi.py`
- `tests` · `do_video_bo.py`
- `windows` · `cai_dat.ps1`, `python.ps1`

