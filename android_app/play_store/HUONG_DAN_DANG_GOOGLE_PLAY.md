# Hướng dẫn xuất bản Smart Cam OV3660 lên Google Play Console

Toàn bộ gói phát hành chuẩn Google Play (Android 16 / `targetSdk 36`) đã được tạo sẵn trong `android_app/`:

| Tài nguyên | Đường dẫn | Mục đích |
| --- | --- | --- |
| **Gói ứng dụng Google Play (`.aab`)** | `android_app/SmartCamOV3660-play.aab` | Tải trực tiếp lên Play Console (Production / Internal Testing) |
| **Gói cài trực tiếp (`.apk`)** | `android_app/SmartCamOV3660.apk` | Cài thử trên máy Android không qua CH Play |
| **Icon độ phân giải cao (512×512)** | `android_app/play_store/icon_512.png` | Upload vào mục *App icon* trên Play Console |
| **Ảnh bìa nổi bật (1024×500)** | `android_app/play_store/feature_graphic_1024x500.png` | Upload vào mục *Feature graphic* trên Play Console |
| **Chính sách quyền riêng tư** | `android_app/play_store/privacy_policy.html` | Đẩy lên GitHub Pages (miễn phí) lấy link dán vào Play Console |
| **Khóa ký Upload Keystore (QUAN TRỌNG!)** | `android_app/smartcam_upload.jks` & `signing.properties` | **Sao lưu riêng ra USB/Drive cá nhân** — mất khóa này sẽ không thể cập nhật bản mới lên cùng ứng dụng! *(Tự động loại khỏi ZIP nộp đồ án & Git để tránh lộ mật khẩu).* |

---

## Bước 1: Tạo tài khoản Google Play Developer

1. Truy cập https://play.google.com/console/signup bằng Gmail của bạn.
2. Đóng phí đăng ký **\$25** (1 lần duy nhất, thẻ Visa/Mastercard) và xác minh danh tính bằng CCCD/hộ chiếu.

## Bước 2: Đưa `privacy_policy.html` lên mạng (miễn phí 1 phút)

1. Tạo 1 repository công khai trên GitHub (ví dụ `smartcam-ov3660-privacy`), tải tệp `privacy_policy.html` lên làm `index.html`.
2. Vào **Settings → Pages → Deploy from branch (`main`)** để lấy link công khai dạng `https://<username>.github.io/smartcam-ov3660-privacy/`.

## Bước 3: Tạo ứng dụng trên Play Console

1. Bấm **Create app**:
   - **App name:** `Smart Cam OV3660`
   - **Default language:** `Vietnamese (vi-VN)` (hoặc `English`)
   - **App or game:** `App` · **Free or paid:** `Free`
2. Lưu ý về **Package Name (`applicationId`)**: hiện là `com.ov3660.smartcam`. Nếu Play Console báo đã có người dùng tên gói này, chỉ cần đổi 1 dòng `applicationId` trong `android_app/app/build.gradle.kts` (ví dụ `com.nguyenduyan.smartcam.ov3660`) rồi chạy lại `build_play_release.ps1`.

## Bước 4: Điền sẵn nội dung Store Listing & Biểu mẫu bắt buộc

### a) Mô tả cửa hàng (Store Listing)
- **Short description (≤ 80 ký tự):**
  `Giám sát camera ESP32-S3 OV3660, nhận diện người quen & thú nuôi trực tiếp.`
- **Full description:**
  > Smart Cam OV3660 là ứng dụng điều khiển hệ thống camera an ninh thông minh dùng ESP32-S3 + OV3660 và máy chủ xử lý AI cục bộ trên PC (100% lưu trữ tại nhà, không cần dịch vụ đám mây hay VPN bên thứ ba).
  >
  > Tính năng chính:
  > • Tự động tìm máy chủ PC trong cùng mạng Wi-Fi (UDP 37020 có chữ ký HMAC-SHA256) và hỗ trợ kết nối từ xa qua HTTPS.
  > • Xem video trực tiếp (MJPEG tự động nối lại), đổi nhanh 4 chế độ canh gác (Tắt, Ở nhà, Vắng nhà, Ban đêm), tắt còi khẩn cấp và thử còi.
  > • Thêm và quản lý khuôn mặt người quen ngay trên điện thoại (chọn ảnh từ thư viện, chụp bằng camera điện thoại hoặc chụp trực tiếp từ OV3660).
  > • Khoanh vùng cấm bằng cảm ứng trực tiếp trên ảnh và lọc lịch sử sự kiện (người quen, người lạ, thú nuôi).
  > • Có sẵn Chế độ dùng thử (Demo ngoại tuyến) để trải nghiệm đầy đủ giao diện mà không cần phần cứng.
- Upload `icon_512.png`, `feature_graphic_1024x500.png` và tối thiểu 2 ảnh chụp màn hình điện thoại (chụp ngay từ Chế độ Demo trên điện thoại Android của bạn).

### b) Biểu mẫu App Content (bắt buộc để được duyệt)
- **Privacy Policy:** dán link GitHub Pages ở Bước 2.
- **Ads:** chọn *No, my app does not contain ads*.
- **App Access (rất quan trọng để không bị từ chối!):**
  - Chọn *All or some functionality is restricted* → bấm **Add instructions**:
    - Name: `Offline Demo Mode (No Hardware Required)`
    - Instructions: `Open the app and tap "Xem bản dùng thử (Demo ngoại tuyến)" on the setup screen. This launches the full 4-tab interactive preview (Live Monitor, Familiar People management, Events filter, and Restricted Zone editor) without requiring an ESP32-S3 camera or local PC server.`
- **Data Safety:**
  - *Does your app collect or share any of the required user data types?* → **No** *(ứng dụng chỉ kết nối trực tiếp tới máy chủ PC cá nhân do người dùng tự vận hành, không gửi dữ liệu về máy chủ nhà phát triển hay bên thứ ba).*
- **Target Audience:** `18 and over` (ứng dụng quản trị thiết bị an ninh gia đình).

## Bước 5: Tải file `.aab` và phát hành

- **Cách nhanh nhất cho bản thân, gia đình & giảng viên (có link CH Play trong ~15 phút, KHÔNG cần chờ 14 ngày):**
  1. Vào **Test and release → Testing → Internal testing → Create new release**.
  2. Bật **Play App Signing** (mặc định của Google Play).
  3. Tải tệp `android_app/SmartCamOV3660-play.aab` lên → đặt tên phiên bản `1.1.0` → **Save → Rollout**.
  4. Vào thẻ **Testers**, thêm danh sách Gmail của bạn, người nhà hoặc giảng viên → copy link **Copy link** gửi cho họ mở trên Android để tải thẳng từ ứng dụng Google Play!
- **Nếu muốn phát hành công khai cho mọi người (Production):**
  1. Vào **Closed testing**, mời tối thiểu **12 tester** cài thử liên tục **14 ngày** (quy định của Google với tài khoản cá nhân mới).
  2. Sau 14 ngày, bấm **Apply for Production** và chọn cùng bản phát hành `1.1.0`.

## Cập nhật phiên bản sau này

Mỗi lần phát hành bản mới, tăng `versionCode` (+1) và `versionName` trong `android_app/app/build.gradle.kts`, rồi chạy:
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File android_app\build_play_release.ps1
```
