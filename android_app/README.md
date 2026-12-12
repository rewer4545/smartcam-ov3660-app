# Smart Cam OV3660 — Ứng dụng Android (không cần Tailscale)

Ứng dụng Android gốc (`com.ov3660.smartcam`) kết nối trực tiếp tới Server P5 trên laptop:

- **Ở nhà / cùng mạng Wi-Fi (LAN):** bấm **Tự tìm trên Wi-Fi** (dùng giao thức UDP cổng `37020` có chữ ký HMAC-SHA256 giống ESP32-S3) — tự động tìm thấy IP laptop kể cả khi đổi địa chỉ DHCP, **không cần Tailscale, không cần Node-RED, không cần gõ IP**.
- **Ra ngoài / dùng 4G:** chạy `MO_TRUY_CAP_4G.cmd` trên laptop (Cloudflare Tunnel) rồi dán link `https://xxxx.trycloudflare.com` vào mục **Ra ngoài · Dùng 4G** — vẫn **không cần cài Tailscale trên điện thoại**.
- **Đầy đủ 4 thẻ chức năng:** Trang chủ (xem trực tiếp MJPEG tự nối lại, 4 chế độ canh gác, tắt còi / thử còi 3s), **Người quen** (chọn nhiều ảnh từ thư viện hoặc chụp trực tiếp bằng camera điện thoại / OV3660), Sự kiện (lọc & xem ảnh bằng chứng), và Cài đặt (vẽ vùng cấm bằng ngón tay).

## Cài đặt lên điện thoại Android (miễn phí, không cần CH Play hay Tailscale)

1. **Cách 1 — Quét mã QR công khai (tải mọi lúc qua Internet):**
   - Mở ảnh `android_app/MA_QR_TAI_APP.png` và quét bằng camera Android, hoặc mở trực tiếp:
   - https://github.com/rewer4545/smartcam-ov3660-app/releases/download/v1.1.0/SmartCamOV3660.apk
   - Trang phát hành: https://github.com/rewer4545/smartcam-ov3660-app/releases/tag/v1.1.0
2. **Cách 2 — Quét mã QR trực tiếp từ laptop (kể cả khi không có Internet):**
   - Mở `CHAY_P1_P5.cmd` → bấm nút **Tải App Android (QR)** ở góc trên bảng điều khiển PC (hoặc mở `http://<IP_LAPTOP>:8000/tai-app`).
3. **Cách 3 — Copy thủ công:** copy tệp `android_app/SmartCamOV3660.apk` sang điện thoại Android rồi chạm mở để cài đặt (bật *Cho phép nguồn không xác định* 1 lần nếu máy hỏi).
4. Mở ứng dụng **Smart Cam OV3660** trên Android:
   - Nhập `CAMERA_TOKEN` (cùng token trên laptop) → bấm **Tự tìm trên Wi-Fi** → **Vào qua Wi-Fi**.
   - Hoặc bấm **Xem bản dùng thử (Demo ngoại tuyến)** nếu chưa cắm bo ESP32-S3.

## Tự biên dịch lại APK trên Windows

Yêu cầu JDK 17 và Android SDK (`platforms/android-34`, `build-tools/34.0.0`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File android_app\build_apk.ps1
```
