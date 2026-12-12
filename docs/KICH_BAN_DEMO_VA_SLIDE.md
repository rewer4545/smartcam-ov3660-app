# Kịch bản Demo & Dàn ý Slide Bảo vệ Đồ án (Smart Cam ESP32-S3 + OV3660)

> **Cấu hình demo đã áp dụng (B4):** `SIREN_ON_LINK_LOSS = false` trong `firmware/OV3660_P1/settings.h` (tránh còi tự kêu nếu laptop ngủ, cập nhật Windows hoặc rớt Wi-Fi trong lúc thuyết trình).
> **Lưu ý quan trọng:** Thay đổi `SIREN_ON_LINK_LOSS = false` chỉ có hiệu lực sau khi **biên dịch và nạp lại firmware từ `firmware/OV3660_P1/` lên bo ESP32-S3 thật**. Các tệp nhị phân nạp sẵn trong `nap_san/` thuộc bản v3.2 gốc vẫn giữ `SIREN_ON_LINK_LOSS = true`.

---

## Phần 1: Chuẩn bị trước buổi demo (checklist 15 phút trước giờ chấm)

1. **Laptop:** cắm sạc, tắt chế độ ngủ (Sleep = Never), tạm dừng Windows Update, kết nối Wi-Fi 2,4 GHz cố định (hoặc phát hotspot 2,4 GHz riêng từ điện thoại để tránh mạng trường chặn giao tiếp LAN/UDP).
2. **Server:** chạy `CHAY_P1_P5.cmd`, mở bảng điều khiển `http://127.0.0.1:8000/` và kiểm tra `http://<IP laptop>:8000/health` từ điện thoại.
3. **Camera:** kiểm tra bo online trên bảng điều khiển, ống kính đã chỉnh nét ở khoảng **1–1,5 m**, đăng ký sẵn 3–5 ảnh rõ mặt của người quen (chủ nhà) ở đúng ánh sáng phòng demo.
4. **Dự phòng (bắt buộc chuẩn bị trước 1 ngày):** quay sẵn 1 video demo đầy đủ 7 kịch bản (hoặc tối thiểu các kịch bản còi/điện thoại) phòng trường hợp Wi-Fi hội đồng lỗi hoặc bo trục trặc.

---

## Phần 2: Kịch bản Demo 7 tình huống (thời lượng ~6–8 phút)

> Trước mỗi kịch bản: đứng ở khoảng **1–1,5 m**, đủ sáng mặt. Nếu cần minh họa nhanh và ổn định khi nhận người quen, đặt chế độ `home` ở kịch bản 1 hoặc ghi nhận thẳng hạn chế nhận diện xa.

| # | Kịch bản | Thao tác thực hiện | Kết quả kỳ vọng | Lưu ý & phương án dự phòng |
| --- | --- | --- | --- | --- |
| **1** | **Người quen đi vào** | Đặt chế độ `away` (hoặc `home`), người đã đăng ký mặt đứng thẳng trước camera ở ~1–1,5 m, kích PIR (hoặc bấm nút thay PIR). | Bảng điều khiển ghi nhận `known`, **còi im**, không báo động. | Nếu ánh sáng ngược làm trượt nhận mặt: nhắc lại hạn chế cổng chất lượng, đứng gần 1 m và thử lại 1 lần. |
| **2** | **Người lạ đi vào** | Đặt chế độ `away` (hoặc `home` cho nhanh — báo trước 5 s). Người chưa đăng ký đứng trước camera, kích PIR. | Đèn bật sớm, **Telegram nhận ảnh**, sau thời gian báo trước (`5 s` ở home / `10 s` ở away) **còi kêu**. | Để còi kêu 2–3 giây rồi chuyển sang kịch bản 6 (tắt còi) hoặc bấm tắt trên PC. |
| **3** | **Người lạ che mặt** | Chế độ `away`, đeo khẩu trang/che mặt trước camera, kích PIR. | Hệ thống vào trạng thái xác minh (`verify` 12 s) + báo trước 10 s → **vẫn kích còi** (~23,6 s tổng). | Trong lúc chờ 12 s, giải thích cho hội đồng vì sao cần thời gian xác minh để tránh báo nhầm. |
| **4** | **Chó hoặc mèo** | Chế độ `away` (hoặc `home`), phát clip/ảnh chó hoặc mèo đúng cỡ trung bình trước camera, kích PIR. **Bắt buộc diễn tập đúng clip/mẫu này ít nhất 10 lần trước buổi bảo vệ.** | Kết quả hợp lệ gồm **bỏ qua im lặng (`pet_only`)** hoặc **gửi thông báo kiểm tra (`unclear_motion`, không bật còi)**. **Không cam kết im lặng 100% ở `away`**: đo trên 32 cửa sổ 5 ảnh clip mèo 360p chỉ có 7 ra `pet_only`, 12 ra chưa rõ, 11 không thấy gì, và **2/32 bị nhận nhầm thành `person` (kêu còi sau ~22 s ở `away`)**. | Giải thích thẳng với hội đồng: luật B3 (>20% khung hình) chỉ chặn kiểu bỏ sót *người bị gọi là mèo*, **không chặn được** kiểu báo giả *mèo bị gọi là người* ở ảnh chất lượng thấp. |
| **5** | **Vào vùng cấm** | Vẽ vùng cấm trên bảng điều khiển (PC hoặc điện thoại), đặt chế độ `home` hoặc `away`. Người quen bước vào vùng cấm. | **Báo động ngay** (báo trước 2 s, còi kêu sau ~3,5 s), kể cả người quen ở chế độ `home`. | Xóa vùng cấm ngay sau kịch bản này để không ảnh hưởng bước sau. |
| **6** | **Tắt còi từ điện thoại** | Khi còi đang kêu (từ kịch bản 2 hoặc 5), bấm nút **Tắt còi** trên App PWA điện thoại (hoặc bảng điều khiển PC nếu MQTT chưa chạy). | Còi dừng gần như tức thì (≤ 1,5 s). | Dự phòng: nếu MQTT/Node-RED gặp sự cố mạng, dùng nút tắt còi trên bảng điều khiển PC + cho xem ảnh Telegram. |
| **7** | **Rút Wi-Fi lúc còi đang kêu** | Kích còi kêu (trên bo đã nạp lại firmware B4), ngay lập tức tắt Wi-Fi / ngắt nguồn router (hoặc rút mạng khỏi laptop). | Bo ESP32-S3 **vẫn giữ còi kêu hết thời gian giữ 30 s** nhờ cơ chế `OutputLease` cục bộ. | Sau 30 s còi tự tắt an toàn. Do đã đặt `SIREN_ON_LINK_LOSS = false` (B4), lúc bình thường rút router sẽ **không tự kêu còi**; cần đảm bảo đã nạp lại firmware mới thay vì dùng bản cũ trong `nap_san/`. |

---

## Phần 3: Dàn ý Slide thuyết trình (10 slide, 10–12 phút)

1. **Slide 1 — Trang bìa:** Tên đồ án, nhóm thực hiện, giảng viên hướng dẫn, ngày bảo vệ.
2. **Slide 2 — Bài toán & Mục tiêu:** Nỗi đau của camera PIR thường (báo giả do chó/mèo, không biết người quen hay lạ) → 4 yêu cầu cốt lõi của đồ án.
3. **Slide 3 — Kiến trúc tổng thể:** Sơ đồ 2 tầng (ESP32-S3 làm cảm biến + Laptop xử lý AI), tách biệt đường an toàn còi (HTTP lease) và đường giám sát (MQTT + Node-RED).
4. **Slide 4 — Phần cứng & Đấu nối:** ESP32-S3 WROOM + OV3660 (bảng chân S3-EYE, XCLK 10 MHz, SVGA), PIR, Relay 5 V (NO), còi chủ động 5 V, nguồn 5 V 2 A + ảnh mạch thật.
5. **Slide 5 — Đường ống AI (P2 & P3):** YOLOX-S (người/chó/mèo) → bỏ phiếu 5 ảnh → luật hộp thú > 20% (B3) → YuNet + SFace + theo dõi track.
6. **Slide 6 — Bảng luật canh gác & Cơ chế an toàn:** Tóm tắt 4 chế độ (`away`, `night`, `home`, `disarmed`), vùng cấm, giữ còi 30 s khi mất Wi-Fi (`OutputLease`).
7. **Slide 7 — Cấu hình USB & App PWA điện thoại (v3.2):** Cấu hình qua USB (`cai_camera.cmd`, NVS, che bí mật `CFG?`), tự tìm server qua UDP HMAC-SHA256, ảnh chụp App PWA trên điện thoại (`Smart Cam OV3660`) + bảng điều khiển PC + Telegram.
8. **Slide 8 — Kết quả kiểm thử (trung thực):**
   - Phần mềm: 68/68 test Python, 3/3 test C++, 4/4 test JS, chạy thật Node-RED PWA + Mosquitto trên Windows (đổi chế độ MQTT `36 ms`), biên dịch firmware 77% flash.
   - Thực nghiệm video thật (mẫu nhỏ, ≤480p): 7 fps trung vị, nhận mặt hiệu quả ở ~1–1,6 m, nêu thẳng nhận người quen còn thấp (`2–3/13`), clip mèo 360p (`7/32` pet_only, `2/32` nhầm người) và bảng số đo thật trên bo (bổ sung sau A1–A6).
9. **Slide 9 — Hạn chế & Hướng phát triển thương mại:**
   - Thông điệp chính: *"Hệ thống giỏi nhận người rõ, khi không chắc sẽ thông báo chủ nhà thay vì kêu còi."*
   - Hạn chế (tầm xa, ảnh 360p–SVGA, chưa chặn được mèo bị gọi là người ở ≤480p, chưa có dữ liệu bo thật/người lạ, chưa anti-spoof, phụ thuộc laptop).
   - Hướng phát triển: Giai đoạn đồ án dùng PWA + Node-RED; giai đoạn thương mại tách API + App Flutter/React Native + BLE/QR + Push Notification + NPU biên, kèm bảng so sánh ngắn với camera thương mại.
10. **Slide 10 — Demo trực tiếp & Hỏi đáp:** Danh sách 7 kịch bản demo ngắn gọn.
