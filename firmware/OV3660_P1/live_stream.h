#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <esp_camera.h>
#include <esp_heap_caps.h>
#include <esp_http_server.h>
#include <freertos/semphr.h>
#include "provision.h"
#include "server_discovery.h"

namespace ovstream {
constexpr uint16_t port = 81;
constexpr uint32_t MIN_FRAME_INTERVAL_MS = 85;  // Cap ~11 fps to leave Wi-Fi airtime for outputs/MQTT.
static SemaphoreHandle_t cameraMux = nullptr;
static volatile bool burstPriority = false;
static volatile int activeStreams = 0;
static httpd_handle_t server = nullptr;

inline bool lockCamera(uint32_t waitMs = 150) {
  return !cameraMux || xSemaphoreTake(cameraMux, pdMS_TO_TICKS(waitMs)) == pdTRUE;
}
inline void unlockCamera() {
  if (cameraMux) xSemaphoreGive(cameraMux);
}
inline bool isStreaming() {
  return activeStreams > 0;
}

struct BurstGuard {
  BurstGuard() { burstPriority = true; }
  ~BurstGuard() { burstPriority = false; }
};

struct StreamGuard {
  StreamGuard() { ++activeStreams; }
  ~StreamGuard() { if (activeStreams > 0) --activeStreams; }
};

inline bool authorized(httpd_req_t *req) {
  const char *expected = provision::active.token;
  const size_t expectedLen = strlen(expected);
  if (expectedLen < 16 || !strcmp(expected, "REPLACE_WITH_YOUR_CAMERA_TOKEN")) return false;
  const size_t givenLen = httpd_req_get_hdr_value_len(req, "X-Camera-Token");
  if (givenLen != expectedLen || givenLen >= 130) return false;
  char given[132] = {};
  if (httpd_req_get_hdr_value_str(req, "X-Camera-Token", given, sizeof(given)) != ESP_OK) return false;
  return ovserver::equal((const uint8_t *)expected, (const uint8_t *)given, expectedLen);
}

inline esp_err_t streamHandler(httpd_req_t *req) {
  if (!authorized(req)) {
    httpd_resp_send_err(req, HTTPD_401_UNAUTHORIZED, "unauthorized");
    return ESP_OK;
  }
  StreamGuard streaming;
  static const char *STREAM_CT = "multipart/x-mixed-replace;boundary=123456789000000000000987654321";
  static const char *STREAM_PART = "\r\n--123456789000000000000987654321\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";
  esp_err_t res = httpd_resp_set_type(req, STREAM_CT);
  if (res != ESP_OK) return res;
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  httpd_resp_set_hdr(req, "X-Content-Type-Options", "nosniff");

  // Copy frame out of camera DMA quickly so cameraMux is never held across slow Wi-Fi writes.
  uint8_t *copyBuf = nullptr;
  size_t copyCap = 0;
  char partHdr[96];
  while (res == ESP_OK && WiFi.status() == WL_CONNECTED) {
    if (burstPriority) {
      vTaskDelay(pdMS_TO_TICKS(60));
      continue;
    }
    const uint32_t frameStart = millis();
    if (!lockCamera(150)) {
      vTaskDelay(pdMS_TO_TICKS(25));
      continue;
    }
    camera_fb_t *fb = esp_camera_fb_get();
    size_t jpegLen = 0;
    bool copied = false;
    if (fb && fb->format == PIXFORMAT_JPEG && fb->len > 4 && fb->len <= 512 * 1024) {
      if (fb->len > copyCap) {
        if (copyBuf) heap_caps_free(copyBuf);
        copyCap = fb->len + 4096;
        uint32_t caps = psramFound() ? (MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT) : MALLOC_CAP_8BIT;
        copyBuf = (uint8_t *)heap_caps_malloc(copyCap, caps);
        if (!copyBuf) copyCap = 0;
      }
      if (copyBuf) {
        memcpy(copyBuf, fb->buf, fb->len);
        jpegLen = fb->len;
        copied = true;
      }
    }
    if (fb) esp_camera_fb_return(fb);
    unlockCamera();

    if (!copied) {
      vTaskDelay(pdMS_TO_TICKS(40));
      continue;
    }
    int hlen = snprintf(partHdr, sizeof(partHdr), STREAM_PART, (unsigned)jpegLen);
    if (hlen > 0 && hlen < (int)sizeof(partHdr)) {
      res = httpd_resp_send_chunk(req, partHdr, hlen);
      if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)copyBuf, jpegLen);
    }
    const uint32_t elapsed = millis() - frameStart;
    if (elapsed < MIN_FRAME_INTERVAL_MS) {
      vTaskDelay(pdMS_TO_TICKS(MIN_FRAME_INTERVAL_MS - elapsed));
    } else {
      vTaskDelay(pdMS_TO_TICKS(5));
    }
  }
  if (copyBuf) heap_caps_free(copyBuf);
  return res;
}

inline void start() {
  if (!cameraMux) cameraMux = xSemaphoreCreateMutex();
  if (server) return;
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = port;
  config.ctrl_port = 32769;
  config.stack_size = 6144;
  config.max_open_sockets = 4;
  config.lru_purge_enable = true;
  config.send_wait_timeout = 8;
  config.recv_wait_timeout = 5;
  if (httpd_start(&server, &config) == ESP_OK) {
    httpd_uri_t uri = {"/stream", HTTP_GET, streamHandler, nullptr};
    httpd_register_uri_handler(server, &uri);
    Serial.printf("MJPEG live stream ready on port %u (/stream, token required)\n", unsigned(port));
  } else {
    Serial.println("MJPEG live stream unavailable.");
  }
}
}  // namespace ovstream
