# Báo cáo Đồ án IoT/Nhúng: Camera Thông Minh Phân Biệt Người – Thú Nuôi & Người Quen – Người Lạ (ESP32-S3 + OV3660)

> **Trạng thái tài liệu:** Bản nháp kỹ thuật (phần mềm v3.2 + B3/B4). Mọi con số dưới đây đều có nguồn từ nhật ký kiểm thử thực tế; các chỉ tiêu phần cứng chưa đo trên bo thật được đánh dấu rõ `[Chưa đo trên bo thật]` để bổ sung sau khi chạy các bước A1–A7.

---

## 1. Mục tiêu và yêu cầu

Hệ thống hướng tới xây dựng một camera an ninh gia đình chi phí thấp dùng vi điều khiển ESP32-S3 kết hợp máy chủ xử lý cục bộ trên laptop:

1. **Phân biệt người với thú nuôi (chó, mèo)** nhằm giảm báo động giả khi vật nuôi di chuyển qua vùng quan sát.
2. **Phân biệt người quen và người lạ:**
   - Người quen đi qua ngoài vùng cấm: chỉ ghi nhận sự kiện, không bật còi.
   - Người lạ hoặc bất kỳ ai đi vào vùng cấm: kích hoạt cảnh báo (đèn, còi, lưu ảnh, gửi thông báo).
3. **Thông báo và điều khiển từ xa:** lưu ảnh bằng chứng trên PC, bật còi/đèn tại chỗ, gửi thông báo qua Telegram/SMS, và điều khiển qua dashboard trên điện thoại dùng MQTT + Node-RED.
4. **An toàn khi mất kết nối:** lệnh bật còi có thời hạn (lease), bo ESP32-S3 tự duy trì còi tối đa 30 giây kể cả khi mất Wi-Fi giữa chừng.

---

## 2. Kiến trúc hệ thống

Hệ thống tách làm hai tầng để tận dụng chi phí thấp của ESP32-S3 và năng lực suy luận AI của laptop:

```text
[PIR] ──► [ESP32-S3 + OV3660] ── HTTP POST /api/frames (5 ảnh SVGA) ──► [Laptop Server P5 (Python)]
                │  ▲                                                          │
                │  └── HTTP GET /api/outputs (300 ms, giao thức 2) ───────────┤
                │      (đèn, còi, vé chụp lại, chế độ, bản sửa đổi)           ├── YOLOX-S + YuNet + SFace
                │                                                             ├── SQLite (guard / actions)
                ├──► [Relay 5 V] ──► [Còi 5 V / Đèn]                          ├── Telegram / SMS
                └──► [Mosquitto MQTT] ◄──► [Node-RED Dashboard (Điện thoại)] ◄┘
```

- **Tầng cảm biến (ESP32-S3 WROOM + OV3660):** khi PIR kích hoạt, bo chụp loạt 5 ảnh SVGA (`800×600`, JPEG chất lượng 10, XCLK 10 MHz) cách nhau 333 ms và gửi HTTP POST lên `/api/frames`. Mỗi 300 ms, bo hỏi `/api/outputs` (giao thức 2) để nhận thời lượng đèn/còi, vé chụp lại, chế độ canh gác và số bản sửa đổi.
- **Đường an toàn của còi là HTTP** (lệnh có hạn dùng 30–60 s, xác thực bằng `X-Camera-Token`). **MQTT** chỉ đóng vai trò lớp giám sát và điều khiển phụ (đánh thức vòng hỏi HTTP).
- **Cấu hình và tự tìm server (v3.2):** người dùng cấu hình Wi-Fi/URL/token qua USB (`cai_camera.cmd`, lưu vào NVS của ESP32-S3). Khi laptop đổi IP trên cùng mạng LAN, bo gửi gói UDP broadcast cổng `37020` có chữ ký HMAC-SHA256 để tự tìm lại địa chỉ HTTP của server.
- **Tầng xử lý (Laptop Windows — Lenovo IdeaPad Slim 3, Core i5-1135G7, RAM 16 GB):** chạy `server.py --p5` (Python 3.13, OpenCV DNN CPU), bảng điều khiển cục bộ tại `http://127.0.0.1:8000/`, cầu nối Node-RED và Mosquitto MQTT.

---

## 3. Phần cứng và sơ đồ đấu nối

### 3.1. Danh mục linh kiện
- Bo mạch: **ESP32-S3 WROOM** (16 MB Flash, 8 MB OPI PSRAM) tích hợp/gắn mô-đun camera **OV3660**.
- Cảm biến chuyển động **PIR** (HC-SR501 hoặc tương đương, thời gian ổn định ban đầu `PIR_WARMUP_MS = 60 s`).
- Mô-đun **Relay 5 V** (tiếp điểm thường hở `NO`) điều khiển **còi chủ động 5 V** (cấp điện là kêu).
- Nguồn **5 V – 2 A** dùng chung (nếu dùng nguồn 12 V phải hạ áp qua mạch buck 5 V 3 A và chỉnh đúng 5,0 V trước khi nối bo; không cắm đồng thời nguồn chân 5 V và cổng USB).

### 3.2. Bảng chân camera (đã đối chiếu khớp 100% giữa `Sketch_32.1_CameraWebServer` và `firmware/OV3660_P1/settings.h`)

| Tín hiệu | GPIO | Tín hiệu | GPIO | Tín hiệu | GPIO |
| --- | ---: | --- | ---: | --- | ---: |
| `XCLK` (10 MHz) | 15 | `D0 (Y2)` | 11 | `D4 (Y6)` | 12 |
| `SIOD (SDA)` | 4 | `D1 (Y3)` | 9 | `D5 (Y7)` | 18 |
| `SIOC (SCL)` | 5 | `D2 (Y4)` | 8 | `D6 (Y8)` | 17 |
| `VSYNC` | 6 | `D3 (Y5)` | 10 | `D7 (Y9)` | 16 |
| `HREF` | 7 | `PCLK` | 13 | `PWDN / RESET` | -1 / -1 |

> **Lưu ý chân ngoại vi:** `GPIO13` đang dùng làm `PCLK` của camera nên không được dùng cho PIR. Cấu hình phần cứng đã chốt trong `firmware/OV3660_P1/settings.h`: `PIR_PIN = 47`, `SIREN_PIN = 21` (Relay 2 kênh 5 V, Kênh 1 `IN1`, kích mức cao `SIREN_ACTIVE_HIGH = true`), `LIGHT_PIN = -1` (không dùng đèn rời, Kênh 2 để trống).

### 3.3. Sơ đồ đấu nối thực tế
- **Cảm biến PIR:** `VCC → +5V`, `GND → GND`, `OUT → GPIO 47` (`PIR_PIN = 47`, ngắt cạnh lên `RISING`, thời gian ổn định 60 s).
- **Module Relay 2 kênh 5 V (kích mức cao) + Còi chủ động 5 V:** `VCC → +5V`, `GND → GND`, `IN1 → GPIO 21` (`SIREN_PIN = 21`), `IN2` để trống; phía tải dùng tiếp điểm thường hở `+5V → COM1`, `NO1 → (+) Còi 5 V`, `(-) Còi 5 V → GND`.
- `[Chờ ảnh chụp mạch đấu thực tế và kết quả kiểm tra W-01..W-10 sau bước A3]`

---

## 4. Thuật toán xử lý ảnh và luật quyết định

### 4.1. Phát hiện người và thú nuôi (P2)
- Sử dụng mô hình **YOLOX-S** (OpenCV Zoo `2022nov`, suy luận CPU trên ONNX) cho 3 lớp: `person`, `cat`, `dog`, ngưỡng tin cậy `0.45`, NMS IoU `0.45`.
- Bỏ phiếu theo khung hình độc lập trong loạt 5 ảnh (`min_hits = 2`):
  - Có `person` ở ≥ 2 khung → `person`.
  - Thiếu khung / khung lỗi / chỉ có 1 khung `person` → `uncertain`.
  - Không có `person`, có `dog` hoặc `cat` ở ≥ 2 khung → `pet_only`.
- **Luật hộp thú lớn (B3 — `server/guard.py`):** ở chế độ `away` và `night`, nếu hộp `dog`/`cat` chiếm **> 20% diện tích khung hình**, hệ thống không kết luận `pet_only` mà chuyển sang chưa rõ (`unclassified_pir`) để gửi thông báo kiểm tra (`unclear_motion`, **không bật còi**). Luật này chỉ xử lý kiểu bỏ sót im lặng *người bị gọi là mèo* (dựa trên bằng chứng mẫu rất nhỏ: 2 cửa sổ trên 1 clip người ngẩng mặt ngược sáng) và **không chặn được** kiểu báo giả *mèo bị gọi là người*.
- **Các lớp chống báo động giả bổ sung (bản vá cuối):**
  - **Lọc trùng hộp thú–người (`server/detector.py`):** khi cùng một vật thể nhỏ/vừa (`≤ 20%` khung hình, giữ nguyên phạm vi B3) có hộp `person` trùng khít (`IoU ≥ 0,65`) với hộp `cat`/`dog` mạnh hơn rõ rệt (`confidence` cao hơn `≥ 0,15`), loại bỏ hộp `person` trùng do neo kề nhau sinh ra.
  - **Lọc nhiễu 1 khung rời rạc (`server/guard.py`):** các khung `person` rời rạc không liên kết được thành track đạt tối thiểu `min_hits` (2) khung sẽ đi qua bước chụp kiểm tra lại (`check`) thay vì bật còi ngay.
  - **Lọc nhiễu điện từ PIR & chống còi khi cấu hình USB (`OV3660_P1.ino`, `provision.h`):** đặt `INPUT_PULLDOWN` cho `GPIO 47` (chống nổi dây 50 Hz), yêu cầu tín hiệu PIR giữ mức cao liên tục `≥ 60 ms` để loại xung nhiễu Wi-Fi/relay, và tự động im lặng PIR `90 s` khi nhận lệnh `CFG?` qua USB.
  - **Lọc nhiễu chuyển động nền (`server/scene.py`):** nâng ngưỡng thay đổi khung ảnh nền (`vision`) từ `3,5%` lên `5,0%`.

### 4.2. Nhận diện người quen và người lạ (P3)
- Phát hiện mặt bằng **YuNet**, trích xuất vector đặc trưng bằng **SFace** (OpenCV Zoo).
- Cổng chất lượng và ngưỡng so khớp giữ cố định (`MIN_FACE = 56 px`, `MIN_DETAIL = 35`, `KNOWN = 0.45`, `UNKNOWN = 0.25`) — chưa thay đổi vì chưa có dữ liệu người lạ độc lập để đo tỷ lệ nhận nhầm (FAR).
- Theo dõi đối tượng qua các khung hình trong cùng loạt ảnh; mỗi track chỉ được gắn nhãn `known` hoặc `unknown` khi đủ phiếu mặt rõ, tránh gộp nhầm hai người khác nhau.

### 4.3. Bảng luật quyết định theo chế độ canh gác (`server/guard.py`)

| Tình huống | Chế độ `away` / `night` | Chế độ `home` | Chế độ `disarmed` |
| --- | --- | --- | --- |
| Người lạ mặt rõ | Đèn sớm, còi sau báo trước (`10 s` away / `5 s` night) | Còi sau báo trước `5 s` | Chỉ ghi |
| Người quen ngoài vùng cấm | Chỉ ghi, không còi | Chỉ ghi, không còi | Chỉ ghi |
| Bất kỳ ai trong vùng cấm (kể cả người quen) | Còi sau `2 s` báo trước (~3,5 s từ khung đầu) | Còi sau `2 s` báo trước | Chỉ ghi |
| Che mặt / khẩu trang / lộ mặt 1 khung | Xác minh `12 s` + báo trước (`10 s` / `5 s`) → còi | Chỉ ghi | Chỉ ghi |
| Chó/mèo (hộp ≤ 20% khung) | Xin chụp lại; trùng thú → bỏ qua, không còi | Chỉ ghi | Chỉ ghi |
| Chó/mèo hộp > 20% khung (B3) | Xin chụp lại → nếu vẫn chưa rõ gửi thông báo, **không còi** | Chỉ ghi | Chỉ ghi |

---

## 5. Phần mềm, MQTT, Dashboard và thông báo

- **Server P5 (`server/server.py`):** nhận ảnh JPEG xác thực bằng `X-Camera-Token`, kiểm tra tiêu đề JPEG hợp lệ, lưu nguyên bản theo thư mục `captures/<camera>/<event>/`, chạy nền `EventWorker` và `Notifier`.
- **Bảng điều khiển cục bộ (`127.0.0.1:8000`):** chặn truy cập từ Host lạ (`403`), yêu cầu đăng nhập cookie phiên bằng `CAMERA_TOKEN`, thiết kế lại theo 4 thẻ trực quan (**Giám sát**, **Người quen**, **Vùng cấm**, **Hệ thống**), hỗ trợ xem trực tiếp MJPEG tự động nối lại, lọc sự kiện, vẽ vùng cấm trực quan và **đăng ký/xóa khuôn mặt người quen ngay trên giao diện** (tải ảnh từ máy hoặc chụp trực tiếp từ camera OV3660, tự nén ảnh gọn trước khi gửi, có hiệu lực tức thì không cần khởi động lại server).
- **MQTT (Mosquitto 2.0.21 / 2.1.2) & Node-RED (4.1.0 + FlowFuse Dashboard 1.30.2, bật PWA `allowInstall: true`):** phân quyền ACL theo từng camera (`integrations/mosquitto/ov3660.acl`). Ứng dụng di động PWA (`Smart Cam OV3660`) thiết kế lại với thanh điều hướng đáy 4 thẻ (**Trang chủ**, **Người quen**, **Sự kiện**, **Cài đặt**), hỗ trợ thêm ảnh người quen trực tiếp từ thư viện/camera điện thoại hoặc từ OV3660 qua tuyến `/cam-faces*` xác thực Basic Auth + same-origin. Nút **Tắt còi** gửi đồng thời qua MQTT và dự phòng HTTP tới server.
- **Ứng dụng Android độc lập không cần Tailscale (`android_app/SmartCamOV3660.apk`, API `/mobile/*`):** ứng dụng Android gốc (`com.ov3660.smartcam`, Android 7.0–14, ký số APK v2/v3) kết nối trực tiếp tới Server P5 trên laptop bằng `CAMERA_TOKEN` + cookie phiên `HttpOnly`. Ở nhà tự động tìm IP laptop qua **UDP cổng `37020` có chữ ký HMAC-SHA256** (dùng chung giao thức với ESP32-S3, không cần Tailscale hay Node-RED); khi ra ngoài dùng 4G có thể dán link công khai từ `MO_TRUY_CAP_4G.cmd` (Cloudflare Tunnel). Tích hợp đủ 4 thẻ (Trang chủ, Người quen chọn nhiều ảnh/chụp từ camera Android hoặc OV3660, Sự kiện, Cài đặt/Vùng cấm).
- **Tối ưu khởi động nhanh & giữ kết nối ổn định (`OV3660_P1.ino`, `live_stream.h`, `server_discovery.h`, `stream_proxy.py`):** rút thời gian thử lại Wi-Fi từ `15 s → 5 s`, quét tìm server UDP ban đầu `15 s → 3 s`, xả 2 khung làm nóng OV3660 lúc khởi động, giảm tải socket TCP ~60% ở trạng thái nghỉ (`outputTask` 750 ms, vẫn thức sau 15 ms khi có lệnh MQTT hoặc sự cố), tách khóa `cameraMux` khỏi bước gửi TCP trong `live_stream.h`, giới hạn nhịp MJPEG ~11 FPS, tạm ngưng gửi ảnh nền `/api/scene` trong lúc đang xem trực tiếp và tự nối lại MJPEG sau 6 giây trên giao diện PC/Mobile.
- **Thông báo Telegram / SMS:** hàng đợi bền vững trong SQLite (`deliveries`), tự thử lại khi gặp lỗi mạng hoặc giới hạn tần suất (`HTTP 429`), đính kèm ảnh bằng chứng.

---

## 6. Kiểm thử và số liệu thực tế

### 6.1. Kiểm thử phần mềm tự động, biên dịch và đo thật trên bo ESP32-S3 (Windows 11, cập nhật 28/11/2026)

| Hạng mục | Kết quả | Nguồn / Môi trường |
| --- | --- | --- |
| Bộ test Python (`unittest`, gồm B3, bản vá chống báo giả, `test_faces_api.py`, `test_mobile_api.py` và kiểm chứng giải mã QR `/tai-app`) | **80/80 đạt**, 1 bỏ qua (PTY chỉ cho POSIX) | Windows, Python 3.13.17 (`.venv`), tổng 81 test |
| Ứng dụng Android (`SmartCamOV3660-play.aab` & `SmartCamOV3660.apk`), trang tải `/tai-app` + GitHub Releases (`v1.1.0`) | **Đạt** — AAB `56,3 KB`, APK `48,0 KB` (`minSdk 24` / `targetSdk 36`), đã phát hành công khai tại `github.com/rewer4545/smartcam-ov3660-app` (khớp SHA-256), sinh thẻ mã QR cố định `MA_QR_TAI_APP.png` kiểm chứng giải mã bằng `cv2.QRCodeDetector`, ép HTTPS cho tên miền công khai và khớp chữ ký UDP 37020 | Windows, JDK 17, Gradle `9.1.0`, AGP `9.0.1`, Android SDK `36`, GitHub Releases (29/11/2026) |
| Bộ test C++ (`output_guard`, `config_store`, `discovery`) | **3/3 đạt** (mã thoát 0; hướng dẫn tái lập + `cJSON v1.7.18` MIT tại `tests/README_CPP.md`) | Windows, `g++ 16.2.0` (`-std=c++11 -Wall -Wextra -pedantic`) |
| Ghép nối thực Python–C++ UDP discovery (loopback) | **Đạt** | `server/discovery.py` + `tests/discovery.cpp` |
| Bộ test JS Dashboard (`dashboard.test.js`, gồm kiểm tra xác thực & tuyến `/cam-faces*`, `/cam-stream`) | **5/5 đạt** | Windows, Node.js `v24.17.0` |
| Kiểm chứng thực tế giao diện mới PC & Mobile PWA + E2E proxy `/cam-faces*` & `/cam-stream` | **Đạt** — 4 thẻ PC & 4 thẻ đáy Mobile hiển thị sạch, 0 lỗi console trình duyệt; xác thực `401` khi chưa đăng nhập, `GET/POST /cam-faces*` và `/cam-stream` thông suốt qua Node-RED sang Server P5 | Windows 11, Node.js `v24.17.0`, Node-RED 4.1.0, trình duyệt thật (26–28/11/2026) |
| Kiểm chứng thực tế bo **ESP32-S3 + OV3660 (mốc A1)** | **Đạt** — nạp qua `COM7` (`ESP32-S3 rev v0.2`); `CFG?` che bí mật `***`; `t` → `JPEG OK, 800×600, 11.394 byte, +61 ms`; `c` → **`Saved 5/5 frames` (`1.984 ms`)**; luồng video trực tiếp MJPEG qua proxy `/console/stream` đạt **7,9 FPS** (`32` khung / `4,05 s`, `504 KiB`) | Đo thật trên bo `ESP32-S3` + `OV3660` & laptop Core i5-1135G7 (23/11/2026) |
| Tối ưu suy luận CPU YOLOX-S (`detector.py`, mở toàn bộ `8` luồng + tái dùng bộ đệm ảnh `640×640`) | Giảm từ **513,4 ms/ảnh** (4 luồng) xuống **369,1–385,8 ms/ảnh** (trung bình 5 khung sau bản vá: **385,8 ms/ảnh**, nhanh hơn **~25–28%**, kết quả nhận diện không đổi) | Benchmark trên ảnh JPEG SVGA thật `v867af1c253764af852a0/01.jpg`, Intel Core i5-1135G7 (26/11/2026) |
| Biên dịch firmware ESP32-S3 (bản vá ổn định kết nối + khởi động nhanh + `PIR=47`, `SIREN=21` mức cao, `MJPEG`, lọc nhiễu PIR `60 ms`, `SIREN_ON_LINK_LOSS=false`) | **Đạt** — bản USB-CDC: **1.065.561 byte** flash (33% phân vùng 3 MB), `50.596 byte` (15%) RAM *(cần nạp lại bản mới này lên bo thật; bản `nap_san/` thuộc v3.2 gốc)* | Windows, `arduino-cli 1.6.0`, `esp32:esp32@3.0.7`, `PubSubClient@2.8` (28/11/2026) |
| Tích hợp MQTT + Node-RED + Chromium (bản v3.1) | Đổi chế độ `0,089 s`; tắt còi `0,032 s`; báo mất camera `30,053 s` | `nghiem_thu/kiem_thu_phan_mem.txt` (chạy trên Linux, mô phỏng ESP qua HTTP) |

### 6.2. Số liệu hiệu chuẩn từ video luồng camera thật (kể cả số chưa đạt)

#### a) Tốc độ khung hình và nhận diện khuôn mặt

| Chỉ tiêu | Kết quả đo được | Nguồn |
| --- | --- | --- |
| Tốc độ khung hình mới đo từ bản ghi luồng thật | Trung vị **7 fps** (p10 = 1 fps, p90 = 10 fps, tối đa 17 fps) | `nghiem_thu/do_lai_hieu_chuan.json` (100 khung mẫu, giây 36–86) |
| Phát hiện người trong 100 khung mẫu | **64/100** thấy người; **24/100** thấy mặt; **9/100** qua cổng chất lượng | `nghiem_thu/do_lai_hieu_chuan.json` |
| Mô phỏng tầm nhận diện khuôn mặt (thu nhỏ từ ảnh 0,4 m) | 0,4–1,14 m: qua cổng **5/11**; 1,6 m: **4/11**; 2,0 m: **1/11**; 2,67 m: **0/11** (độ tương đồng trung vị vẫn `0,83–0,88`) | `nghiem_thu/do_lai_hieu_chuan.json` |
| Nhận đúng người quen cùng buổi quay (13 lượt/mức nén) | Mức `hien-thi`: **2/13** (15,4%); mức `thap`: **2/13** (15,4%, 1 lượt gắn nhãn lạ); mức `360p`: **3/13** (23,1%, 2 lượt nhận nhầm thành `pet_only`) | `nghiem_thu/tu_doi_chieu_cung_buoi.csv` |

#### b) Số đo phân biệt người và thú nuôi ở chất lượng thấp (≤ 480p) và bằng chứng luật B3

> **Cảnh báo cỡ mẫu:** Các số liệu dưới đây trích từ tài liệu bàn giao kiểm thử video ngày 22/11/2026 — được đo trên **mẫu nhỏ, cùng một người thật, chất lượng thấp mô phỏng (≤ 480p)**, chưa thay thế cho phép đo độc lập trên ảnh JPEG SVGA gốc từ bo thật.

| Phép thử / Điều kiện | Kết quả đo được | Ý nghĩa & giới hạn |
| --- | --- | --- |
| Clip mèo thật ở 360p (32 cửa sổ 5 ảnh) | **7/32** `pet_only`, **12/32** chưa rõ (`uncertain`), **11/32** không thấy gì (`no_target`), **2/32** bị gọi nhầm là `person` (tương tự trên ảnh gốc) | Ở chế độ `away`, 2/32 cửa sổ bị nhận nhầm là người sẽ dẫn tới kêu còi sau ~22 s. |
| Tỷ lệ nhận diện mèo theo độ phân giải khung | **36%** (480p), **25%** (360p), **3%** (240p), **0%** (144p); cảnh 2 con chó Husky rõ ràng không có hộp chó nào | Độ phân giải thấp làm suy giảm mạnh khả năng nhận thú của YOLOX-S. |
| Ảnh hưởng độ phân giải tới phát hiện người (cùng đoạn camera thật) | **37/37** cửa sổ có người ở `480×320` giảm xuống **25/37** ở `240p` | Cần giữ độ phân giải SVGA (`800×600`) và chỉnh nét chuẩn ở bước A1. |
| Thử nghiệm siết luật xác nhận người (`≥ 3` khung thay vì `≥ 2`) | Mèo báo giả giảm **2/123 → 0/123**, nhưng người không được xác nhận tăng **20/96 → 29/96** | Đổi ngưỡng chỉ dịch chuyển lỗi qua lại, không giải quyết triệt để. |
| **Bằng chứng luật B3** (hộp thú > 20% khung hình → chuyển thành chưa rõ ở `away`/`night`) | **Mẫu rất nhỏ (2 cửa sổ trên 1 clip):** người ngẩng mặt ngược sáng bị YOLOX gọi là mèo (`0,57–0,67`, lớp `person` ~`0,02`, YuNet không thấy mặt) được chuyển từ bỏ sót im lặng sang thông báo kiểm tra, không thêm báo giả ở cảnh mèo mẫu | **Chỉ chặn kiểu bỏ sót *người bị gọi là mèo***; **không chặn được** kiểu *mèo bị gọi là người*; cần kiểm chứng thêm trên ảnh bo thật. |

### 6.3. Các chỉ tiêu phần cứng và thực địa chưa đo (cần bổ sung sau A2–A7)
- Ảnh JPEG gốc trực tiếp từ ESP32-S3 gửi qua Wi-Fi (`A1`): **ĐÃ ĐẠT** (gửi 5/5 ảnh SVGA trong `1,984 s`, MJPEG `7,9 FPS`); còn phần chụp chuẩn có khuôn mặt ở 1 / 1,5 / 2 m (`A2`): `[Chưa đo]`
- Kiểm tra điện áp, PIR, relay 2 kênh, còi `W-01` đến `W-10` (`A3`): `[Chưa đo trên bo thật]`
- Kiểm tra mất Wi-Fi / mất server / tắt còi `FS-01` đến `FS-03` (`A4`): `[Chưa đo trên bo thật]`
- Tỷ lệ nhận đúng người quen (1 / 1,5 / 2 m) và tỷ lệ nhận nhầm người lạ (FAR, ≥ 4 người) (`A5`): `[Chưa đo]`
- Chạy liên tục qua đêm 8–12 giờ (`A6`) và thử nghiệm người không chuyên cài đặt (`A7`): `[Chưa đo]`

---

## 7. Hạn chế của hệ thống

**Đánh giá thẳng thắn:** *Hệ thống giỏi nhận người rõ, nhưng khi không chắc nó thông báo cho chủ nhà thay vì kêu còi.*

Các hạn chế kỹ thuật chính:
1. **Tầm nhận diện khuôn mặt ngắn (~1–1,6 m):** cổng chất lượng (`MIN_FACE = 56`, `MIN_DETAIL = 35`) loại bỏ phần lớn khung hình ở khoảng cách ≥ 2 m dù điểm tương đồng SFace còn cao.
2. **Tỷ lệ nhận đúng người quen còn thấp (15–23% trong thử nghiệm cùng buổi trên video nén):** chưa đạt mục tiêu ≥ 70%, cần đo lại trên ảnh JPEG gốc SVGA từ bo thật.
3. **Chất lượng ảnh luồng thử nghiệm thấp (~360p) và không phân biệt tin cậy người với mèo ở ≤ 480p:** trên clip mèo 360p có `2/32` cửa sổ bị gọi là người (thành còi sau ~22 s ở `away`), còn người ngẩng mặt ngược sáng từng bị gọi là mèo (`0,57–0,67`). Luật B3 chỉ giảm bỏ sót ở chiều *người bị gọi là mèo* (mẫu thử rất nhỏ: 2 cửa sổ trên 1 clip), không chặn được chiều *mèo bị gọi là người*.
4. **Chưa đo tỷ lệ nhận nhầm người lạ (FAR), ban đêm và độ ổn định dài hạn:** chưa có dữ liệu thực địa cho người lạ, ánh sáng yếu và chạy liên tục 8–12 giờ.
5. **Phụ thuộc một laptop làm máy chủ:** nếu laptop ngủ hoặc tắt nguồn thì hệ thống mất khả năng phân tích AI. Do bản demo đặt `SIREN_ON_LINK_LOSS = false` trong `settings.h` (cần biên dịch và nạp lại lên bo thật mới có hiệu lực), khi mất mạng hoặc rút router ở trạng thái bình thường bo sẽ không tự kêu còi (chỉ giữ còi nếu còi đang kêu trước khi rớt mạng).
6. **Chưa có cơ chế chống giả mạo khuôn mặt (anti-spoofing):** chưa phân biệt được người thật với ảnh in hoặc màn hình điện thoại đưa trước ống kính.
7. **Bảo mật lưu trữ cục bộ:** cấu hình Wi-Fi và token lưu trong NVS của ESP32-S3 ở dạng chưa mã hóa trong bản build hiện tại (dù lệnh `CFG?` đã che thành `***`).

---

## 8. Hướng phát triển

1. **Nâng cấp mô hình AI và phần cứng biên:** thay YOLOX-S bằng mô hình phát hiện người/thú chính xác hơn trên ảnh độ phân giải thấp, hoặc chuyển sang bo có NPU tích hợp (xử lý tại chỗ, không cần laptop chạy 24/7).
2. **Chống giả mạo khuôn mặt (liveness detection):** kết hợp kiểm tra chuyển động đầu, chớp mắt hoặc độ sâu ảnh.
3. **Lộ trình thương mại hóa ứng dụng người dùng:** giai đoạn đồ án dùng Web/PWA trên Node-RED + Tailscale để kiểm chứng nhanh; giai đoạn sản phẩm tách backend API (REST/WebSocket/WebRTC) và chuyển sang **ứng dụng di động đa nền tảng (Flutter / React Native)** có thông báo đẩy (FCM/APNs), cài Wi-Fi qua **Bluetooth (BLE) / mã QR** và cập nhật firmware từ xa (OTA).
4. **Mở rộng lưu trữ và truy cập từ xa:** đồng bộ sự kiện lên đám mây có mã hóa đầu cuối, hỗ trợ nhiều camera cùng lúc và nhật ký kiểm toán.

---

## 9. So sánh ngắn với camera thương mại

| Tiêu chí | Hệ thống đồ án (ESP32-S3 + Laptop) | Camera cloud thương mại (EZVIZ, Imou…) | Đầu ghi NVR tại chỗ + Camera IP | Camera có NPU trên chip |
| --- | --- | --- | --- | --- |
| Chi phí phần cứng | Rất thấp (~vài trăm nghìn cho bo + cảm biến) | Trung bình + phí gói cloud hàng tháng | Cao | Trung bình – cao |
| Quyền riêng tư dữ liệu | Lưu 100% cục bộ trên laptop | Ảnh/video gửi lên máy chủ hãng | Lưu cục bộ tại nhà | Xử lý tại chỗ |
| Độ chính xác AI & ban đêm | Hạn chế ở 360p–SVGA, chưa có hồng ngoại/anti-spoof | Cao, tối ưu tốt ban đêm | Tốt (tùy dòng) | Tốt, độ trễ thấp |
| Độ ổn định & tiện dụng | Phụ thuộc laptop bật liên tục, cài đặt thủ công | Rất cao, cắm là chạy qua app | Rất cao (24/7) | Cao, không cần PC |
