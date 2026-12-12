#pragma once
#include <Arduino.h>
#include <Preferences.h>
#include "config_store.h"
#include "settings.h"

namespace provision {
static ovconfig::Profile active={};
static bool fromNvs=false;
static ovconfig::Reader reader;
static uint32_t setupQuietSince=0;
static bool setupQuietActive=false;

inline bool inSetupQuiet(uint32_t now) {
  if (setupQuietActive && now - setupQuietSince >= 90000) setupQuietActive = false;
  return setupQuietActive;
}

inline void initialize() {
  // settings.h is the old firmware's supported fallback. An invalid stored blob is never partially applied.
  ovconfig::copy(active.ssid,WIFI_SSID); ovconfig::copy(active.password,WIFI_PASSWORD);
  ovconfig::copy(active.url,SERVER_URL); ovconfig::copy(active.token,CAMERA_TOKEN);
  ovconfig::copy(active.camera,CAMERA_ID);
  Preferences nvs;
  if (nvs.begin("ovconfig",true)) {
    auto result=ovconfig::read(nvs,active);
    nvs.end();
    fromNvs=result==ovconfig::Read::Loaded;
    if (result==ovconfig::Read::Invalid) Serial.println("CFG WARN invalid stored profile; using settings.h");
  }
}

inline void info() {
  char unit[16];
  snprintf(unit,sizeof(unit),"%012llx",(unsigned long long)(ESP.getEfuseMac() & 0xffffffffffffULL));
  cJSON *obj=cJSON_CreateObject();
  if (!obj) { Serial.println("CFG ERR memory"); return; }
  cJSON_AddNumberToObject(obj,"protocol",1);
  cJSON_AddStringToObject(obj,"device",unit);
  cJSON_AddStringToObject(obj,"source",fromNvs?"nvs":"settings");
  cJSON_AddStringToObject(obj,"camera_id",active.camera);
  cJSON_AddStringToObject(obj,"ssid",active.ssid);
  cJSON_AddStringToObject(obj,"server_url",ovconfig::httpUrl(active.url)?active.url:"[invalid URL]");
  cJSON_AddStringToObject(obj,"password","***");
  cJSON_AddStringToObject(obj,"token","***");
  char *encoded=cJSON_PrintUnformatted(obj);
  if (encoded) { Serial.printf("CFG INFO %s\n",encoded); cJSON_free(encoded); }
  else Serial.println("CFG ERR memory");
  cJSON_Delete(obj);
}

inline void command(const char *line) {
  if (!strcmp(line,"CFG?")) { setupQuietActive=true; setupQuietSince=millis(); info(); return; }
  bool clear=!strcmp(line,"CFGRESET");
  if (!clear && strncmp(line,"CFG ",4)) { Serial.println("CFG ERR command"); return; }
  Preferences nvs;
  if (!nvs.begin("ovconfig",false)) { Serial.println("CFG ERR storage"); return; }
  auto result=clear ? (ovconfig::reset(nvs)?ovconfig::Save::Ok:ovconfig::Save::Storage)
                    : ovconfig::save(nvs,line+4);
  nvs.end();
  if (result!=ovconfig::Save::Ok) {
    Serial.println(result==ovconfig::Save::Invalid?"CFG ERR fields":"CFG ERR storage");
    return;
  }
  Serial.println(clear?"CFG RESET OK":"CFG OK");
  Serial.flush(); delay(100); ESP.restart();
}

inline void serialInput(bool &capture, bool &test) {
  while (Serial.available()) {
    switch (reader.feed((char)Serial.read())) {
      case ovconfig::Input::Capture: capture=true; break;
      case ovconfig::Input::Test: test=true; break;
      case ovconfig::Input::Line: command(reader.line); break;
      case ovconfig::Input::TooLong: Serial.println("CFG ERR length"); break;
      case ovconfig::Input::None: break;
    }
  }
}
inline String frameUrl() {
  String url(active.url);
  int slash=url.indexOf('/',7);
  if (slash<0) url+="/api/frames";
  else if (slash==int(url.length())-1) url+="api/frames";
  return url;
}
}  // namespace provision
