# Nghiệm thu tại vị trí lắp OV3660

Đã có kết quả từ một buổi quay màn hình OV3660 trong [báo cáo v3.1](KIEM_THU_CAM_THAT.md). Các số đo cũ trên video công khai nằm trong [báo cáo v3](KIEM_THU_VIDEO.md). Các mục dưới cần dùng đúng bo, ống kính, Wi-Fi, còi và điện thoại của hệ thống. Chỉ xác nhận Go sau khi có số liệu thực địa và đã xử lý mọi lỗi nghiêm trọng.

## Bước 0 · Hiệu chuẩn ảnh

1. Đánh dấu các vị trí **1 / 1,5 / 2 / 3 m** trên lối vào. Giữ nguyên hướng camera. Chụp 5 ảnh/lượt với người nhìn thẳng, quay nhẹ và di chuyển. Ghi điều kiện ánh sáng, khoảng cách, độ phân giải thực và buổi quay vào tên thư mục. Giữ ảnh gốc cùng log Serial có `Frame 1`, `Burst_ms` và tín hiệu `OUTPUT`.
2. Chạy lệnh hiệu chuẩn ở dưới. CSV ghi cả trường hợp thiếu mặt, kích thước khuôn mặt, độ nét vùng mặt gốc và ảnh đã căn chuẩn. `MIN_DETAIL` dùng độ nét **sau căn chuẩn**. Tổng hợp theo khoảng cách và buổi, gồm cả số lượt bị loại. Đo thời gian từ PIR đến khung đầu và từ đầu đến cuối từng burst khi tốc độ cảm biến dao động.
3. Để ước tính góc nhìn ngang, đặt thước hoặc tấm bảng chính giữa và song song mặt phẳng cảm biến. Điền khoảng cách vuông góc (m), chiều ngang vật (m), chiều ngang vật trên ảnh (px), chiều ngang toàn ảnh (px), đúng thứ tự. Các số ở lệnh cuối là ví dụ.
4. Giữ bộ ngưỡng 56 px / 35 cho phép đo đầu. Nếu thử 44 px / 20, chọn trên tập hiệu chuẩn và xác nhận lại trên các buổi kiểm độc lập. Giữ giới hạn người lạ bị nhận nhầm ≤5%. Thử XGA ở nhóm đối chứng riêng nếu cần, ghi lại dung lượng JPEG và thời gian burst.

```powershell
.\.venv\Scripts\python.exe .\server\thuc_dia.py tao-mau .\do_that
.\.venv\Scripts\python.exe .\server\thuc_dia.py hieu-chuan .\anh_hieu_chuan .\do_that\mat.csv
.\.venv\Scripts\python.exe .\server\thuc_dia.py goc-nhin 2 0.4 105 640
```

### Ghi JPEG gốc từ OV3660 tại vị trí lắp

Sau khi nạp đúng firmware, cấu hình `NODE_RED_KEY` và chạy server P5, mở PowerShell tại thư mục dự án. Mỗi buổi dùng một tên thư mục mới.

```powershell
. .\windows\profile.ps1
Import-OvProfile
.\.venv\Scripts\python.exe .\server\ghi_mau.py .\do_that\buoi01 --giay 30 --camera cam01
```

Công cụ ghi từng JPEG khác mã khung do bo gửi, giữ nguyên từng byte và ghi giờ nhận vào `nhat_ky.csv`. Ảnh định kỳ lúc bo rảnh chỉ khoảng 1 ảnh/giây. Để đo fps cảm biến hoặc thời gian burst, dùng video gốc hoặc log Serial của bo. Bảng chân camera đã được đối chiếu. Cần ghi riêng ba GPIO thực tế của PIR, còi và đèn nếu đã đấu.

## Tuần 1–3 · Thử các đường báo động

| Mã | Cách làm và dấu hiệu đạt |
| --- | --- |
| FS-01 | Ở Away, chờ **còi thật** đã bật, sau đó ngắt Wi-Fi. Đo đến lúc còi tắt. Còi tiếp tục hết phần còn lại của lượt 30 s, có chặn 60 s nếu nhiều lệnh liên tiếp. |
| FS-02 | Đảm bảo bo đã nhận Away. Tắt riêng tiến trình PC, sau đó kích PIR thật. Đèn nháy rồi còi tự bật trong ≤8 s kể từ PIR. Thử cả đợt nghỉ cục bộ 60 s. Kiểm lại Disarmed với cùng thao tác. |
| FS-02b | Sau khi bo đã nhận Home, Away hoặc Night và xác nhận đang liên lạc, ngắt Wi-Fi, giữ PIR yên. Với cấu hình mặc định, chờ khoảng 30 giây, đèn nháy 5 giây rồi còi 30 giây đúng một lượt. Lặp lại cả ba chế độ canh gác, kiểm tra Disarmed không kích còi và kiểm tra log lúc nối lại. |
| FS-03 | Khi đang báo, bấm Tắt còi ở PC. Đo tới cạnh GPIO hoặc âm thanh thật, mục tiêu ≤1,5 s. Bấm trong thời gian báo trước để kiểm tra còi không bật muộn. |
| LT-01 | Tối thiểu 20 lượt người tại cùng vị trí cho mỗi bản. Ghi từ cạnh PIR đến **đèn báo trước** và **thông báo tới điện thoại**, mỗi đầu ra một cột. Trung vị ≤6 s, chậm nhất ≤10 s. So sánh trung vị hai bản, mục tiêu cải thiện ≥2 s. Ở Night, ghi riêng đèn chiếu ảnh ngay khi PIR kích. |
| MD / RT | Thử A người lạ, B người quen, C người quen trong vùng, D che mặt, E mũ/khẩu trang, F chỉ một khung rõ, G thú, H Serial. Đối chiếu bảng chế độ trong README. Thử thêm người quen trở về gần, người quen đi cạnh người chưa rõ, và chủ bấm tắt trong báo trước. |
| UI-01/02 | Từ điện thoại, đổi chế độ và đo tới lúc PC, rồi ESP xác nhận (≤2 s). Bấm Tắt còi, đo tới còi vật lý dừng (≤2 s). Tắt riêng Mosquitto rồi thử PIR và Tắt còi lần nữa. |
| UI-03 | Tắt camera, ghi giờ lên điện thoại của Telegram báo mất camera (≤45 s). Nối lại rồi lặp để kiểm tra mỗi lần mất kết nối chỉ có một tin. Tắt riêng server PC khi Node-RED còn chạy để thử báo mất server. |

Thử thêm trên điện thoại thật việc vẽ vùng, tải lại, xóa và hai máy cùng sửa. Che ống kính khoảng 12 giây, khôi phục rồi xoay camera khỏi hướng chuẩn. Ghi số cảnh báo, thời gian hiện trạng thái và thời gian giao tin. Tắt đèn riêng một lượt để đánh giá báo nhầm. Trong lúc PIR khởi động, thử đi trước ống kính rồi đối chiếu nguồn sự kiện `vision`, đèn, thông báo và còi. Dùng SIM/hộp chat của chủ nhà để kiểm tra giờ nhận thực tế, gồm cả mất Wi-Fi và mất server.

Để tính LT-01, có thể quay cùng khung hình đèn chỉ thị PIR, đèn báo trước và điện thoại có thông báo hoặc dùng hai kênh logic cho hai tín hiệu. Đối chiếu với Serial. Nếu Wi-Fi hoặc thông báo bị mất, ghi lượt đó cùng trạng thái thiếu. Không loại lượt chậm, lỗi hay thiếu mặt ra khỏi mẫu.

## Tuần 4 · Đánh nhãn độc lập

Chỉ dùng nguồn thấp/trung bình, ưu tiên **360p**. Ghi riêng ngày, đêm có đèn và đêm thiếu sáng. Chia theo **nguyên buổi quay** trước khi cắt khung. Dùng buổi đăng ký riêng cho người quen. Giữ toàn bộ danh tính người lạ của tập kiểm tách khỏi dữ liệu đăng ký, train và val. Mục tiêu tối thiểu 200 lượt kiểm, 5 người quen, 10 người lạ, 30 lượt người quen Home. Đưa cả chó/mèo, cảnh trống, người che mặt và người quay lưng vào lịch lấy mẫu.

- `luot.csv` có một dòng cho từng lượt có nhãn, kể cả lượt PIR bỏ sót. Ghi cùng mã `session` cho một buổi và `event` riêng cho mỗi lượt. Dùng mã quan sát tự đặt nếu không có sự kiện trên PC. Một lượt có một người mục tiêu khi chấm tỉ lệ danh tính. Ghi riêng các ca nhiều người trong nhật ký kịch bản.
- Ghi `split` là enroll/train/val/test, `subject` là mã người đã ẩn danh. Các dòng enroll ghi đúng mã đăng ký, không dùng cùng buổi với test. `truth` dùng known/stranger/dog/cat/empty; `lighting` dùng day/night_lit/night_dark. Điền `distance_m` và `mode`.
- `detected_person`, `pre_started`, `cancelled_known`, `siren` nhận 0 hoặc 1. `identified_as` ghi **chính xác mã được hệ thống xác nhận**, hoặc unknown/uncertain/none. Với người không được phát hiện ghi none. Người coi kết quả đối chiếu với danh sách hiện diện thực.
- Chọn trước các lượt LT-01 bằng `latency_trial=1`, các lượt khác ghi 0. Điền `pir_light_s` và `pir_notice_s` (giây, dấu chấm thập phân). Để trống đầu ra dự kiến mà không nhận được, ghi lý do ở `note`. Công cụ in số đầu ra thiếu và chưa cho đạt khi có lượt thiếu.
- `ngay.csv` ghi mỗi ngày một dòng với ngày, số giờ quan sát thực và **số lượt còi nhầm do chó/mèo**. Chỉ dùng đủ 24 giờ để chấm mục tiêu theo ngày.

```powershell
.\.venv\Scripts\python.exe .\server\thuc_dia.py cham .\do_that\luot.csv .\do_that\ngay.csv
```

| Chỉ tiêu | Mục tiêu thực địa |
| --- | --- |
| Phát hiện người ban ngày trong ≤6 m | ≥85% |
| Phát hiện người ban đêm có đèn | ≥65%, báo riêng |
| Nhận đúng người quen ban ngày trong ≤2 m | ≥70% |
| Người lạ bị nhận nhầm thành bất kỳ người quen nào | ≤5% |
| Còi nhầm do chó/mèo | ≤3 lần / ngày đủ 24 h |
| Người quen ở Home bị còi nhầm | ≤3/30 lượt |
| Người quen ở Away, ≤2 m ban ngày, có báo trước | ≥70% tự nhận đúng và hủy kịp, ghi cả số lượt vào thẳng trạng thái quen |
| PIR → đèn / thông báo | ≤6 s trung vị và ≤10 s chậm nhất cho từng đường |

Ghi cả tử số và mẫu số khi báo cáo, đặc biệt các ca người lạ nhận nhầm. Ví dụ, 0 lỗi trong vài lượt riêng lẻ còn quá ít để suy ra mức sai của hệ thống ngoài thực tế.

## Tuần 5 · Theo dõi 72 giờ

Dùng PowerShell tại gốc dự án sau khi lưu cấu hình điện thoại. Giữ nguyên chế độ điện nguồn và Wi-Fi dự kiến sử dụng. Tệp đích phải là tên mới để tránh ghi đè nhật ký.

```powershell
. .\windows\profile.ps1
Import-OvProfile
.\.venv\Scripts\python.exe .\server\thu_72h.py .\do_that\chay_72h.csv --gio 72 --camera cam01
```

Công cụ lấy mẫu khoảng 10 s/lần, ghi UTC, thời gian thực trôi, khoảng cách hai mẫu, PC và tín hiệu hỏi lệnh từ ESP32. Đối chiếu mốc ≥72 giờ, khoảng trống, reset ngoài dự kiến, log Serial/brownout và trạng thái Telegram. Quyết định bàn giao cần đồng thời vượt FS, LT, MD, RT, UI và có 0 lỗi nghiêm trọng mở. Phần mềm theo dõi thay đổi hình ảnh, chưa kiểm chứng trên bo việc phát hiện che hoặc xoay camera. Nhận mặt ban đêm và chống giả bằng ảnh hoặc màn hình nằm ngoài phạm vi nghiệm thu hiện tại.
