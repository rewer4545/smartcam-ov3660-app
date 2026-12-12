#pragma once

#include <sdkconfig.h>

// Chọn bo trong Arduino IDE, sau đó đối chiếu các chân với bo thực tế.
#if CONFIG_IDF_TARGET_ESP32S3
constexpr char PIN_PROFILE[] = "ESP32-S3 / CAMERA_MODEL_ESP32S3_EYE";
constexpr int XCLK_HZ = 10000000;  // Measured setup reference: supplied CameraWebServer sketch.
constexpr int PSRAM_JPEG_QUALITY = 10;
constexpr bool S3_USE_SKETCH_SVGA = true;  // 800x600 from CameraWebServer. Set false for 640x480.
constexpr int CAM_BRIGHTNESS = 1, CAM_SATURATION = 0;
// Optional lens experiments. The reference sketch leaves contrast and sharpness at driver defaults.
constexpr bool TUNE_CONTRAST_SHARPNESS = false;
constexpr int CAM_CONTRAST = 0, CAM_SHARPNESS = 0;
constexpr int CAM_PWDN = -1, CAM_RESET = -1, CAM_XCLK = 15;
constexpr int CAM_SDA = 4, CAM_SCL = 5;
constexpr int CAM_D7 = 16, CAM_D6 = 17, CAM_D5 = 18, CAM_D4 = 12;
constexpr int CAM_D3 = 10, CAM_D2 = 8, CAM_D1 = 9, CAM_D0 = 11;
constexpr int CAM_VSYNC = 6, CAM_HREF = 7, CAM_PCLK = 13;
#elif CONFIG_IDF_TARGET_ESP32
constexpr char PIN_PROFILE[] = "ESP32 / AI-Thinker ESP32-CAM pinout";
constexpr int XCLK_HZ = 20000000;
constexpr int PSRAM_JPEG_QUALITY = 12;
constexpr int CAM_PWDN = 32, CAM_RESET = -1, CAM_XCLK = 0;
constexpr int CAM_SDA = 26, CAM_SCL = 27;
constexpr int CAM_D7 = 35, CAM_D6 = 34, CAM_D5 = 39, CAM_D4 = 36;
constexpr int CAM_D3 = 21, CAM_D2 = 19, CAM_D1 = 18, CAM_D0 = 5;
constexpr int CAM_VSYNC = 25, CAM_HREF = 23, CAM_PCLK = 22;

#else
#error "Chon bo ESP32-S3 hoac AI Thinker ESP32-CAM va kiem tra so do chan."
#endif

// GPIO13 là PCLK trên cấu hình S3-EYE; GPIO 47 (PIR) và GPIO 21 (Relay còi, mức cao) đã đối chiếu không trùng camera/PSRAM/USB.
constexpr int PIR_PIN = 47;
// Thay -1 bằng GPIO trống đã đối chiếu theo bo và tầng đệm thực tế.
constexpr int SIREN_PIN = 21;
constexpr int LIGHT_PIN = -1;
constexpr bool SIREN_ACTIVE_HIGH = true;
constexpr bool LIGHT_ACTIVE_HIGH = true;
constexpr uint32_t SIREN_HOLD_MS = 30000;
// Independent outage alarm after a confirmed armed connection. Set false for PIR-only operation.
// B4: đặt false cho buổi demo để tránh còi tự kêu khi laptop ngủ hoặc rớt Wi-Fi.
constexpr bool SIREN_ON_LINK_LOSS = false;
static_assert(SIREN_HOLD_MS >= 30000 && SIREN_HOLD_MS <= 60000, "Coi 30-60 giay.");
// XGA for an opt-in capture experiment with PSRAM; ordinary tests use QVGA/VGA/360p.
constexpr bool EXPERIMENT_XGA = false;
constexpr bool pinIsFree(int chosen) {
  const int cameraPins[] = {CAM_PWDN, CAM_RESET, CAM_XCLK, CAM_SDA, CAM_SCL,
                            CAM_D0, CAM_D1, CAM_D2, CAM_D3, CAM_D4, CAM_D5,
                            CAM_D6, CAM_D7, CAM_VSYNC, CAM_HREF, CAM_PCLK};
  if (chosen < 0) return chosen == -1;
  for (int pin : cameraPins) {
    if (pin == chosen) return false;
  }
  return true;
}
static_assert(pinIsFree(PIR_PIN) && pinIsFree(SIREN_PIN) && pinIsFree(LIGHT_PIN), "GPIO trung camera.");
static_assert((PIR_PIN < 0 || (PIR_PIN != SIREN_PIN && PIR_PIN != LIGHT_PIN)) &&
              (SIREN_PIN < 0 || SIREN_PIN != LIGHT_PIN), "Cac ngo vao/ra phai dung GPIO rieng.");
constexpr uint32_t PIR_WARMUP_MS = 60000;

constexpr char WIFI_SSID[] = "YOUR_WIFI";
constexpr char WIFI_PASSWORD[] = "YOUR_WIFI_PASSWORD";
constexpr char SERVER_URL[] = "http://192.168.1.100:8000/api/frames";
// Nút bấm/Serial và video đánh giá chỉ ghi nhận; chỉ sự kiện PIR cấp lệnh cho đầu ra.
constexpr char CAMERA_TOKEN[] = "REPLACE_WITH_YOUR_CAMERA_TOKEN";
constexpr char CAMERA_ID[] = "cam01";

constexpr unsigned BURST_FRAMES = 5;
constexpr uint32_t FRAME_INTERVAL_MS = 333;
constexpr uint32_t MIN_PIR_INTERVAL_MS = 5000;
// Transfer one idle JPEG to the local PC for warm-up motion, lens condition and zone preview.
constexpr bool ENABLE_SCENE_PROBES = true;
constexpr uint32_t SCENE_INTERVAL_MS = 1000;
constexpr bool VERTICAL_FLIP = true;

// Mặc định bật. Cài PubSubClient trong Library Manager để bật sự kiện MQTT.
#define ENABLE_MQTT 1
constexpr char MQTT_HOST[] = "192.168.1.100";
constexpr uint16_t MQTT_PORT = 1883;
constexpr char MQTT_USER[] = "camera";
constexpr char MQTT_PASSWORD[] = "YOUR_MQTT_PASSWORD";
