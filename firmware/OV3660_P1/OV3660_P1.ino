#include <WiFi.h>
#include <driver/gpio.h>
#include <HTTPClient.h>
#include <esp_camera.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <Preferences.h>
#include <esp_heap_caps.h>
#include <esp_task_wdt.h>
#include "settings.h"
#include "output_lease.h"
#include "provision.h"
#include "server_discovery.h"
#include "live_stream.h"

#if ENABLE_MQTT
#include <PubSubClient.h>
WiFiClient brokerTransport;
PubSubClient broker(brokerTransport);
uint32_t lastMqttAttempt;
bool mqttAttempted = false;
#endif

bool outputsReady = false;
OutputLease lease;
portMUX_TYPE leaseMux = portMUX_INITIALIZER_UNLOCKED;
Preferences prefs;
bool prefsReady = false;
bool rebootedForWifi = false;
char requestedBurst[32] = {};
char lastBurstTicket[32] = {};
bool forcePoll = false;
uint32_t latestPirMs = 0;
bool havePir = false;

void driveOutputs(bool light, bool siren) {
  if (SIREN_PIN >= 0) digitalWrite(SIREN_PIN, siren == SIREN_ACTIVE_HIGH ? HIGH : LOW);
  if (LIGHT_PIN >= 0) digitalWrite(LIGHT_PIN, light == LIGHT_ACTIVE_HIGH ? HIGH : LOW);
}

void guardOutputs(void *) {
  const bool watched = esp_task_wdt_add(nullptr) == ESP_OK;
  Outputs previous = {false,false};
  for (;;) {
    uint32_t now = millis();
    portENTER_CRITICAL(&leaseMux);
    Outputs next = lease.sample(now,SIREN_HOLD_MS,SIREN_ON_LINK_LOSS);
    const bool measured = havePir;
    const uint32_t elapsed = now - latestPirMs;
    portEXIT_CRITICAL(&leaseMux);
    if (next.light != previous.light || next.siren != previous.siren) {
      if (outputsReady) driveOutputs(next.light,next.siren);
      Serial.printf("OUTPUT light=%u siren=%u since_PIR_ms=%lu valid=%u\n",
                    next.light,next.siren,(unsigned long)elapsed,measured);
      previous = next;
    }
    if (watched) esp_task_wdt_reset();
    vTaskDelay(pdMS_TO_TICKS(25));
  }
}

bool readCommand(const String &url, unsigned long &light, unsigned long &siren, char *ticket, ArmMode &mode, unsigned long &revision) {
  if (WiFi.status()!=WL_CONNECTED) return false;
  WiFiClient client;
  HTTPClient http;
  http.setConnectTimeout(1200); http.setTimeout(1500);
  if (!http.begin(client,url)) return false;
  http.addHeader("X-Camera-Token", provision::active.token);
  http.addHeader("X-Camera-Id", provision::active.camera);
  http.addHeader("X-Output-Protocol","2");
  if (*provision::active.receipt) http.addHeader("X-Config-Receipt",provision::active.receipt);
  char body[100]={}, modeName[12]={}, extra=0;
  int status=http.GET(), n=http.getSize();
  bool ok=status==200 && n>0 && n<int(sizeof(body)) &&
          http.getStream().readBytes(body,n)==size_t(n);
  http.end();
  if (!ok || sscanf(body,"%lu,%lu,%31[a-z0-9-],%11[a-z],%lu%c",
              &light,&siren,ticket,modeName,&revision,&extra)!=5 || light>60000 || siren>60000) return false;
  if (!strcmp(modeName,"disarmed")) mode=ArmMode::Disarmed;
  else if (!strcmp(modeName,"home")) mode=ArmMode::Home;
  else if (!strcmp(modeName,"away")) mode=ArmMode::Away;
  else if (!strcmp(modeName,"night")) mode=ArmMode::Night;
  else return false;
  return !strcmp(ticket,"-") || (ticket[0]=='r' && strlen(ticket)==21);
}

void outputTask(void *) {
  uint32_t lastPoll=millis()-800;
  for (;;) {
    const uint32_t now=millis();
    portENTER_CRITICAL(&leaseMux);
    const bool wake=forcePoll; forcePoll=false;
    const bool urgent=lease.sounding || lease.local || lease.pendingPir || lease.sirenMs>0;
    portEXIT_CRITICAL(&leaseMux);
    const uint32_t cadence = urgent ? 350 : 750;
    if (wake || now-lastPoll>=cadence) {
      lastPoll=now;
      unsigned long light=0,siren=0,rev=0;
      char ticket[32]={}; ArmMode mode=ArmMode::Away;
      bool answered=readCommand(ovserver::url("outputs"),light,siren,ticket,mode,rev);
      portENTER_CRITICAL(&leaseMux);
      const ArmMode before=lease.mode;
      if (answered) {
        lease.answer(now,light,siren,mode,rev);
        if (strcmp(ticket,"-") && strcmp(ticket,lastBurstTicket)) strlcpy(requestedBurst,ticket,sizeof(requestedBurst));
        else if (!strcmp(ticket,"-")) requestedBurst[0]=0;
      } else lease.failedPoll();
      portEXIT_CRITICAL(&leaseMux);
      if (answered && before!=mode && prefsReady) prefs.putUChar("mode",uint8_t(mode));
    }
    vTaskDelay(pdMS_TO_TICKS(15));
  }
}

void initOutputs() {
  if (SIREN_PIN < 0 && LIGHT_PIN < 0) return;
  if ((SIREN_PIN >= 0 && !GPIO_IS_VALID_OUTPUT_GPIO(SIREN_PIN)) ||
      (LIGHT_PIN >= 0 && !GPIO_IS_VALID_OUTPUT_GPIO(LIGHT_PIN))) {
    Serial.println("Invalid output GPIO; outputs disabled.");
    return;
  }
  if (SIREN_PIN >= 0) {
    gpio_set_level(gpio_num_t(SIREN_PIN), SIREN_ACTIVE_HIGH ? 0 : 1);
    pinMode(SIREN_PIN, OUTPUT);
  }
  if (LIGHT_PIN >= 0) {
    gpio_set_level(gpio_num_t(LIGHT_PIN), LIGHT_ACTIVE_HIGH ? 0 : 1);
    pinMode(LIGHT_PIN, OUTPUT);
  }
  driveOutputs(false,false);
  outputsReady = true;
}

uint32_t lastWifiAttemptMs;
uint32_t pirStartMs;
uint32_t lastPirBurst;
volatile bool pirEdgePending = false;
volatile uint32_t pirEdgeTime = 0;
portMUX_TYPE pirMux = portMUX_INITIALIZER_UNLOCKED;
void IRAM_ATTR onPirRise() {
  portENTER_CRITICAL_ISR(&pirMux);
  if (!pirEdgePending) {
    pirEdgeTime=millis();
    pirEdgePending=true;
  }
  portEXIT_CRITICAL_ISR(&pirMux);
}
bool pirTriggered = false;

bool startCamera() {
  camera_config_t config = {};
  config.pin_pwdn = CAM_PWDN;
  config.pin_reset = CAM_RESET;
  config.pin_xclk = CAM_XCLK;
  config.pin_sccb_sda = CAM_SDA;
  config.pin_sccb_scl = CAM_SCL;
  config.pin_d7 = CAM_D7;
  config.pin_d6 = CAM_D6;
  config.pin_d5 = CAM_D5;
  config.pin_d4 = CAM_D4;
  config.pin_d3 = CAM_D3;
  config.pin_d2 = CAM_D2;
  config.pin_d1 = CAM_D1;
  config.pin_d0 = CAM_D0;
  config.pin_vsync = CAM_VSYNC;
  config.pin_href = CAM_HREF;
  config.pin_pclk = CAM_PCLK;
  config.xclk_freq_hz = XCLK_HZ;
  config.ledc_timer = LEDC_TIMER_0;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.pixel_format = PIXFORMAT_JPEG;
  const bool hasPsram = psramFound();
  framesize_t psramSize = FRAMESIZE_VGA;
#if CONFIG_IDF_TARGET_ESP32S3
  if (S3_USE_SKETCH_SVGA) psramSize = FRAMESIZE_SVGA;
#endif
  if (EXPERIMENT_XGA) psramSize = FRAMESIZE_XGA;
  config.frame_size = hasPsram ? psramSize : FRAMESIZE_QVGA;
  config.jpeg_quality = hasPsram ? PSRAM_JPEG_QUALITY : 12;
  config.fb_count = hasPsram ? 2 : 1;
  config.fb_location = hasPsram ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  config.grab_mode = hasPsram ? CAMERA_GRAB_LATEST : CAMERA_GRAB_WHEN_EMPTY;

  const esp_err_t result = esp_camera_init(&config);
  if (result != ESP_OK) {
    Serial.printf("Camera init error: 0x%x\n", unsigned(result));
    return false;
  }

  sensor_t *sensor = esp_camera_sensor_get();
  if (!sensor || sensor->id.PID != OV3660_PID) {
    Serial.printf("Expected OV3660. Detected PID: 0x%x\n",
                  sensor ? unsigned(sensor->id.PID) : 0U);
    esp_camera_deinit();
    return false;
  }
  if (sensor->set_vflip(sensor, VERTICAL_FLIP)) Serial.println("Sensor did not accept vflip.");
#if CONFIG_IDF_TARGET_ESP32S3
  if (sensor->set_brightness && sensor->set_brightness(sensor, CAM_BRIGHTNESS))
    Serial.println("Sensor did not accept brightness.");
  if (sensor->set_saturation && sensor->set_saturation(sensor, CAM_SATURATION))
    Serial.println("Sensor did not accept saturation.");
  if (TUNE_CONTRAST_SHARPNESS) {
    if (sensor->set_contrast && sensor->set_contrast(sensor, CAM_CONTRAST))
      Serial.println("Sensor did not accept contrast.");
    if (sensor->set_sharpness && sensor->set_sharpness(sensor, CAM_SHARPNESS))
      Serial.println("Sensor did not accept sharpness.");
  }
#endif
  const auto &size = resolution[config.frame_size];
  // Warm up 2 initial frames so OV3660 auto-exposure/AWB settles faster on boot.
  for (int i = 0; i < 2; ++i) {
    camera_fb_t *warm = esp_camera_fb_get();
    if (warm) esp_camera_fb_return(warm);
  }
  Serial.printf("OV3660 ready. PID: 0x%04x, PSRAM: %s, %ux%u, JPEG Q%d, XCLK %d MHz\n",
                unsigned(sensor->id.PID), hasPsram ? "yes" : "no", unsigned(size.width),
                unsigned(size.height), config.jpeg_quality, XCLK_HZ / 1000000);
  return true;
}

#if ENABLE_MQTT
QueueHandle_t motionQueue;
void mqttTask(void *) {
  if (!MQTT_HOST[0] || !strcmp(MQTT_PASSWORD, "YOUR_MQTT_PASSWORD")) {
    Serial.println("MQTT skipped (unconfigured placeholder password).");
    vTaskDelete(nullptr);
    return;
  }
  String base=String("home/")+provision::active.camera+"/";
  String online=base+"status/online", hint=base+"cmd/refresh";
  broker.setServer(MQTT_HOST,MQTT_PORT); broker.setSocketTimeout(1); broker.setKeepAlive(10);
  broker.setCallback([](char*,uint8_t*,unsigned int){
    // MQTT hints only wake the authenticated HTTP command path.
    portENTER_CRITICAL(&leaseMux); forcePoll=true; portEXIT_CRITICAL(&leaseMux);
  });
  uint32_t lastHealth=0;
  for (;;) {
    uint32_t now=millis();
    if (WiFi.status()==WL_CONNECTED && !broker.connected() &&
        (!mqttAttempted || now-lastMqttAttempt>=10000)) {
      mqttAttempted=true; lastMqttAttempt=now;
      if (broker.connect(provision::active.camera,MQTT_USER,MQTT_PASSWORD,online.c_str(),1,true,"false")) {
        broker.publish(online.c_str(),"true",true); broker.subscribe(hint.c_str(),1);
      }
    }
    if (broker.connected()) {
      broker.loop();
      char motion[32]={};
      if (xQueueReceive(motionQueue,motion,0)==pdTRUE) {
        String msg=String("{\"event_id\":\"")+motion+"\"}";
        broker.publish((base+"event/motion").c_str(),msg.c_str());
      }
      if (now-lastHealth>=5000) {
        lastHealth=now;
        char msg[96]; snprintf(msg,sizeof(msg),"{\"rssi\":%d,\"heap\":%lu,\"uptime_ms\":%lu}",
                  int(WiFi.RSSI()),(unsigned long)ESP.getFreeHeap(),(unsigned long)now);
        broker.publish((base+"status/device").c_str(),msg,true);
      }
    }
    vTaskDelay(pdMS_TO_TICKS(40));
  }
}
#endif

struct SceneProbe { uint8_t *bytes; size_t size; uint32_t seq; };
QueueHandle_t sceneQueue=nullptr;
char probeBoot[17]={};
uint32_t lastProbe=0, probeSequence=0;

void probeTask(void *) {
  for (;;) {
    SceneProbe probe={};
    if (xQueueReceive(sceneQueue,&probe,portMAX_DELAY)!=pdTRUE) continue;
    if (WiFi.status()==WL_CONNECTED) {
      WiFiClient client;
      HTTPClient http;
      http.setConnectTimeout(1200); http.setTimeout(2000);
      if (http.begin(client,ovserver::url("scene"))) {
        http.addHeader("Content-Type","image/jpeg");
        http.addHeader("X-Camera-Id",provision::active.camera);
        http.addHeader("X-Camera-Token",provision::active.token);
        http.addHeader("X-Probe-Boot",probeBoot);
        http.addHeader("X-Probe-Seq",String(probe.seq));
        http.POST(probe.bytes,probe.size);
        http.end();
      }
    }
    heap_caps_free(probe.bytes);
  }
}

void sampleIdleCamera() {
  const uint32_t now=millis();
  if (!sceneQueue || WiFi.status()!=WL_CONNECTED || ovstream::isStreaming()
      || now-lastProbe<SCENE_INTERVAL_MS || !uxQueueSpacesAvailable(sceneQueue)) return;
  lastProbe=now;
  if (!ovstream::lockCamera(150)) return;
  camera_fb_t *frame=esp_camera_fb_get();
  if (!frame) { ovstream::unlockCamera(); return; }
  SceneProbe probe={};
  static int64_t lastCapture=-1;
  const int64_t stamp=int64_t(frame->timestamp.tv_sec)*1000000+frame->timestamp.tv_usec;
  const bool fresh=stamp>lastCapture && esp_timer_get_time()-stamp<=2500000;
  lastCapture=stamp;
  if (fresh && frame->format==PIXFORMAT_JPEG && frame->len>4 && frame->len<=1024*1024) {
    probe.size=frame->len;
    if (psramFound()) probe.bytes=(uint8_t*)heap_caps_malloc(probe.size,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
    else if (ESP.getFreeHeap()>probe.size+50000) probe.bytes=(uint8_t*)heap_caps_malloc(probe.size,MALLOC_CAP_8BIT);
    if (probe.bytes) memcpy(probe.bytes,frame->buf,probe.size);
  }
  esp_camera_fb_return(frame);
  ovstream::unlockCamera();
  if (probe.bytes) {
    probe.seq=++probeSequence;
    if (xQueueSend(sceneQueue,&probe,0)!=pdTRUE) heap_caps_free(probe.bytes);
  }
}

int uploadFrame(camera_fb_t *frame, const char *eventId, unsigned index, const char *source) {
  if (WiFi.status() != WL_CONNECTED) return -1;
  WiFiClient connection;
  HTTPClient request;
  request.setConnectTimeout(1500);
  request.setTimeout(2500);
  if (!request.begin(connection, ovserver::url("frames"))) return -1;
  request.addHeader("Content-Type", "image/jpeg");
  request.addHeader("X-Camera-Token", provision::active.token);
  request.addHeader("X-Camera-Id", provision::active.camera);
  request.addHeader("X-Trigger", source);
  request.addHeader("X-Event-Id", eventId);
  request.addHeader("X-Frame-Index", String(index));
  const int status = request.POST(frame->buf, frame->len);
  request.end();
  return status;
}

camera_fb_t *captureFreshFrame(int64_t earliestTimestamp, int64_t &capturedAt) {
  // Hai bộ đệm có thể chứa ảnh đã bắt đầu chụp trước nhịp hiện tại.
  for (unsigned attempt = 0; attempt < 3; ++attempt) {
    camera_fb_t *frame = esp_camera_fb_get();
    if (!frame) return nullptr;
    capturedAt = int64_t(frame->timestamp.tv_sec) * 1000000 + frame->timestamp.tv_usec;
    if (capturedAt >= earliestTimestamp) return frame;
    esp_camera_fb_return(frame);
  }
  return nullptr;
}

void testCameraFrame() {
  ovstream::BurstGuard priority;
  if (!ovstream::lockCamera(500)) {
    Serial.println("Camera test: camera busy.");
    return;
  }
  const int64_t started = esp_timer_get_time();
  int64_t capturedAt = 0;
  camera_fb_t *frame = captureFreshFrame(started, capturedAt);
  if (!frame) {
    ovstream::unlockCamera();
    Serial.println("Camera test: no fresh frame. Check the camera pin map, ribbon and PSRAM.");
    return;
  }
  const size_t n = frame->len;
  const bool jpeg = frame->format == PIXFORMAT_JPEG && n >= 4 &&
                    frame->buf[0] == 0xff && frame->buf[1] == 0xd8 &&
                    frame->buf[n - 2] == 0xff && frame->buf[n - 1] == 0xd9;
  Serial.printf("Camera test: %s, %ux%u, %u bytes, captured +%lu ms\n",
                jpeg ? "JPEG OK" : "invalid JPEG", unsigned(frame->width),
                unsigned(frame->height), unsigned(n),
                static_cast<unsigned long>((capturedAt - started) / 1000));
  esp_camera_fb_return(frame);
  ovstream::unlockCamera();
}

void captureBurst(const char *source, const char *ticket=nullptr, uint32_t edgeAt=0) {
  ovstream::BurstGuard priority;
  const bool fromPir=!strcmp(source,"pir");
  const uint32_t now=millis();
  const int64_t triggeredAt=esp_timer_get_time()-(fromPir ? int64_t(now-edgeAt)*1000 : 0);
  bool fillLight=false;
  const bool networkUp=WiFi.status()==WL_CONNECTED;
  portENTER_CRITICAL(&leaseMux);
  if (fromPir) {
    latestPirMs=edgeAt; havePir=true; lease.pir(edgeAt);
    fillLight=lease.mode==ArmMode::Night;
    if (!networkUp) lease.failedUpload();
  } else if (ticket && lease.mode==ArmMode::Night) {
    // Verification already has a light lease. Keep the original PIR fill limit.
    fillLight=true;
  }
  portEXIT_CRITICAL(&leaseMux);
  if (WiFi.status()!=WL_CONNECTED) {
    Serial.println("Offline: PIR handled by local guard.");
    return;
  }
  char eventId[32]={};
  if (ticket) strlcpy(eventId,ticket,sizeof(eventId));
  else snprintf(eventId,sizeof(eventId),"%08lx%08lx",(unsigned long)esp_random(),(unsigned long)esp_random());
  Serial.printf("Event %s (%s)\n",eventId,source);
#if ENABLE_MQTT
  if (fromPir && motionQueue) xQueueSend(motionQueue,eventId,0);
#endif
  if (fillLight) delay(300);
  unsigned saved = 0;
  for (unsigned index = 1; index <= BURST_FRAMES; ++index) {
    const uint32_t started = millis();
    const int64_t earliestTimestamp = index == 1 && !fillLight ? triggeredAt : esp_timer_get_time();
    int64_t capturedAt = 0;
    const bool locked = ovstream::lockCamera(500);
    camera_fb_t *frame = locked ? captureFreshFrame(earliestTimestamp, capturedAt) : nullptr;
    if (!frame) {
      if (locked) ovstream::unlockCamera();
      Serial.printf("Frame %u: no fresh frame\n", index);
    } else {
      int status = uploadFrame(frame, eventId, index, source);
      if (fromPir && status!=200 && status!=201) {
        portENTER_CRITICAL(&leaseMux); lease.failedUpload(); portEXIT_CRITICAL(&leaseMux);
      }
      if (WiFi.status() == WL_CONNECTED && (status < 0 || status == 408)) {
        Serial.printf("Frame %u: retry after HTTP %d\n", index, status);
        delay(150);
        status = uploadFrame(frame, eventId, index, source);
      }
      esp_camera_fb_return(frame);
      ovstream::unlockCamera();
      if (status == 200 || status == 201) ++saved;
      Serial.printf("Frame %u captured +%lu ms, HTTP %d\n", index,
                    static_cast<unsigned long>((capturedAt - triggeredAt) / 1000), status);
      if (status != 200 && status != 201) break;
    }
    const uint32_t elapsed = millis() - started;
    if (index < BURST_FRAMES && elapsed < FRAME_INTERVAL_MS) {
      delay(FRAME_INTERVAL_MS - elapsed);
    }
  }
  if (fromPir && !saved) {
    portENTER_CRITICAL(&leaseMux); lease.failedUpload(); portEXIT_CRITICAL(&leaseMux);
  }
  Serial.printf("Burst_ms=%lu\n",(unsigned long)(millis()-now));
  Serial.printf("Saved %u/%u frames\n", saved, BURST_FRAMES);
}

void setup() {
  Serial.setRxBufferSize(4096);
  Serial.begin(115200);
  initOutputs();
  provision::initialize();
  prefsReady=prefs.begin("ovguard",false);
  if (prefsReady) {
    rebootedForWifi=prefs.getBool("wifi-reboot",false);
    uint8_t saved=prefs.getUChar("mode",uint8_t(ArmMode::Away));
    if (saved<=uint8_t(ArmMode::Night)) lease.mode=ArmMode(saved);
  }
  esp_task_wdt_config_t wdt={};
  wdt.timeout_ms=30000; wdt.trigger_panic=true;
  if (esp_task_wdt_reconfigure(&wdt)==ESP_ERR_INVALID_STATE) esp_task_wdt_init(&wdt);
  enableLoopWDT();
  delay(200);
  Serial.printf("Reset reason: %d | Camera pin profile: %s, XCLK: %d MHz\n",
                int(esp_reset_reason()), PIN_PROFILE, XCLK_HZ / 1000000);
  if (!startCamera()) {
    Serial.println("Camera init retry in 400 ms...");
    delay(400);
    if (!startCamera()) {
      Serial.println("Check the board pin map, sensor ribbon and power.");
      delay(3000); ESP.restart(); return;
    }
  }
  if (PIR_PIN >= 0) {
    pinMode(PIR_PIN, INPUT_PULLDOWN);
    pirStartMs = millis();
    attachInterrupt(digitalPinToInterrupt(PIR_PIN),onPirRise,RISING);
  }
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(provision::active.ssid, provision::active.password);
#if CONFIG_IDF_TARGET_ESP32S3
  WiFi.setSleep(false);
#endif
  lastWifiAttemptMs = millis();
  if ((xTaskCreate(guardOutputs, "outputGuard", 3072, nullptr, 2, nullptr) != pdPASS ||
       xTaskCreate(outputTask, "outputs", 6144, nullptr, 1, nullptr) != pdPASS)) {
    Serial.println("Guard task failed; rebooting."); delay(1000); ESP.restart();
  }
#if ENABLE_MQTT
  motionQueue=xQueueCreate(4,32);
  if (motionQueue) xTaskCreate(mqttTask,"mqtt",6144,nullptr,1,nullptr);
#endif
  if (ENABLE_SCENE_PROBES) {
    snprintf(probeBoot,sizeof(probeBoot),"%08lx%08lx",(unsigned long)esp_random(),(unsigned long)esp_random());
    sceneQueue=xQueueCreate(1,sizeof(SceneProbe));
    if (sceneQueue && xTaskCreate(probeTask,"sceneProbe",6144,nullptr,1,nullptr)!=pdPASS) {
      vQueueDelete(sceneQueue); sceneQueue=nullptr;
    }
    if (!sceneQueue) Serial.println("Visual sampling unavailable: insufficient memory.");
  }
  ovserver::start();  // Optional discovery starts after the existing guard and camera tasks.
  ovstream::start();  // On-demand authenticated MJPEG live stream on port 81.
  Serial.println("Serial: t = test camera locally, c = send a burst to PC.");
}

void loop() {
  static bool wasConnected = false;
  static uint32_t lastConnected=millis();
  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected) {
    lastConnected=millis();
    if (rebootedForWifi) {
      if (prefsReady) prefs.putBool("wifi-reboot",false);
      rebootedForWifi=false;
    }
  }
  if (!connected && !rebootedForWifi && millis()-lastConnected>=300000) {
    portENTER_CRITICAL(&leaseMux);
    bool busy=lease.local || lease.sounding || lease.pendingPir;
    portEXIT_CRITICAL(&leaseMux);
    if (!busy) {
      rebootedForWifi=true;
      // Persist across a software restart; rearm only when Wi-Fi returns.
      if (prefsReady && prefs.putBool("wifi-reboot",true)) ESP.restart();
      else Serial.println("WiFi reboot deferred: cannot persist outage state.");
    }
  }
  if (connected != wasConnected) {
    if (connected) {
      Serial.printf("WiFi IP: %s (RSSI %d dBm)\n", WiFi.localIP().toString().c_str(), int(WiFi.RSSI()));
      portENTER_CRITICAL(&leaseMux); forcePoll = true; portEXIT_CRITICAL(&leaseMux);
      lastProbe = millis() - SCENE_INTERVAL_MS;
    } else {
      Serial.println("WiFi disconnected.");
    }
    wasConnected = connected;
  }

  if (!connected && millis() - lastWifiAttemptMs >= 5000) {
    lastWifiAttemptMs = millis();
    Serial.println("Retrying WiFi...");
    WiFi.disconnect(false);
    WiFi.begin(provision::active.ssid, provision::active.password);
  }

  bool manual = false;
  bool testRequested = false;
  provision::serialInput(manual,testRequested);
  if (testRequested) testCameraFrame();

  bool motion=false;
  uint32_t edgeAt=0;
  if (PIR_PIN>=0) {
    const uint32_t now=millis();
    bool pending=false;
    portENTER_CRITICAL(&pirMux);
    if (pirEdgePending && now - pirEdgeTime >= 60) {
      pending=true; edgeAt=pirEdgeTime; pirEdgePending=false;
    }
    portEXIT_CRITICAL(&pirMux);
    static bool pirReady=false;
    if (pending) {
      const bool held = digitalRead(PIR_PIN) == HIGH;
      motion = held && !provision::inSetupQuiet(now) &&
               (pirReady || edgeAt-pirStartMs>=PIR_WARMUP_MS) && now-edgeAt<10000 &&
               (!pirTriggered || edgeAt-lastPirBurst>=MIN_PIR_INTERVAL_MS);
    }
    if (now-pirStartMs>=PIR_WARMUP_MS) pirReady=true;
    if (motion) { lastPirBurst=edgeAt; pirTriggered=true; }
  }
  if (motion || manual) captureBurst(motion ? "pir" : "serial",nullptr,edgeAt);
  else {
    char ticket[32]={};
    portENTER_CRITICAL(&leaseMux);
    if (requestedBurst[0]) {
      strlcpy(ticket,requestedBurst,sizeof(ticket));
      strlcpy(lastBurstTicket,ticket,sizeof(lastBurstTicket)); requestedBurst[0]=0;
    }
    portEXIT_CRITICAL(&leaseMux);
    if (ticket[0]) captureBurst("retry",ticket);
    else sampleIdleCamera();
  }
  delay(10);
}
