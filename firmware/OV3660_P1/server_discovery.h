#pragma once
#include <WiFi.h>
#include <esp_system.h>
#include <lwip/sockets.h>
#include <mbedtls/md.h>
// This ESP-IDF 5.1 header declares a C symbol without a C++ linkage guard.
extern "C" {
#include <mbedtls/constant_time.h>
}
#include "discovery_protocol.h"
#include "provision.h"

namespace ovserver {
struct Endpoint { uint32_t address; uint16_t port; };
static Endpoint selected={};
static portMUX_TYPE endpointMux=portMUX_INITIALIZER_UNLOCKED;

inline void use(Endpoint next) {
  portENTER_CRITICAL(&endpointMux);
  selected=next;
  portEXIT_CRITICAL(&endpointMux);
}
inline String url(const char *path) {
  portENTER_CRITICAL(&endpointMux);
  Endpoint endpoint=selected;
  portEXIT_CRITICAL(&endpointMux);
  if (endpoint.address)
    return String("http://")+IPAddress(endpoint.address).toString()+":"+String(endpoint.port)+"/api/"+path;
  String result=provision::frameUrl();
  if (strcmp(path,"frames")) {
    result.remove(result.lastIndexOf('/')+1);
    result+=path;
  }
  return result;
}
inline bool sign(const char *key,const char *msg,uint8_t out[32]) {
  auto md=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  return md && mbedtls_md_hmac(md,(const unsigned char*)key,strlen(key),
                               (const unsigned char*)msg,strlen(msg),out)==0;
}
inline bool equal(const uint8_t *a,const uint8_t *b,size_t n) { return mbedtls_ct_memcmp(a,b,n)==0; }

inline bool findOnce(uint32_t local,uint32_t mask,Endpoint &out) {
  char nonce[33],packet[ovdiscovery::maxPacket+1];
  uint8_t random[16];
  esp_fill_random(random,sizeof(random));
  for (size_t i=0;i<sizeof(random);++i) snprintf(nonce+i*2,3,"%02x",random[i]);
  const auto &cfg=provision::active;
  if (!ovdiscovery::request(cfg.token,nonce,cfg.camera,sign,packet)) return false;
  int fd=socket(AF_INET,SOCK_DGRAM,IPPROTO_UDP);
  if (fd<0) return false;
  int allow=1;
  timeval interval={0,160000};
  sockaddr_in dst={};
  dst.sin_family=AF_INET; dst.sin_port=htons(ovdiscovery::port);
  dst.sin_addr.s_addr=local|~mask;
  bool sent=setsockopt(fd,SOL_SOCKET,SO_BROADCAST,&allow,sizeof(allow))==0 &&
            setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&interval,sizeof(interval))==0 &&
            sendto(fd,packet,strlen(packet),0,(sockaddr*)&dst,sizeof(dst))==(int)strlen(packet);
  bool accepted=false;
  uint32_t started=millis();
  while (sent && millis()-started<1200 && WiFi.status()==WL_CONNECTED) {
    sockaddr_in from={}; socklen_t size=sizeof(from);
    // One extra byte detects an oversized, truncated datagram.
    int n=recvfrom(fd,packet,sizeof(packet),0,(sockaddr*)&from,&size);
    if (n<=0 || from.sin_port!=htons(ovdiscovery::port)) continue;
    uint32_t peer=from.sin_addr.s_addr;
    if ((peer&mask)!=(local&mask) || peer==local || peer==(local|~mask) || peer==(local&mask)) continue;
    char sourceIp[INET_ADDRSTRLEN];
    if (!inet_ntop(AF_INET,&from.sin_addr,sourceIp,sizeof(sourceIp))) continue;
    uint16_t port=0;
    if (ovdiscovery::accept((const uint8_t*)packet,size_t(n),sourceIp,nonce,cfg.camera,cfg.token,sign,equal,port)) {
      out={peer,port}; accepted=true; break;
    }
  }
  close(fd); return accepted;
}
inline bool hasEndpoint() {
  portENTER_CRITICAL(&endpointMux);
  bool ok = selected.address != 0;
  portEXIT_CRITICAL(&endpointMux);
  return ok;
}
inline void task(void*) {
  uint32_t previousIp=0,lastQuery=0;
  bool queried=false;
  for (;;) {
    uint32_t ip=WiFi.status()==WL_CONNECTED ? (uint32_t)WiFi.localIP() : 0;
    if (ip!=previousIp) { use({0,0}); previousIp=ip; queried=false; }
    const uint32_t interval = hasEndpoint() ? 15000 : 3000;
    if (ip && (!queried || millis()-lastQuery>=interval)) {
      lastQuery=millis(); queried=true;
      uint32_t mask=(uint32_t)WiFi.subnetMask();
      Endpoint found={};
      if (mask && findOnce(ip,mask,found) && (uint32_t)WiFi.localIP()==ip) use(found);
    }
    vTaskDelay(pdMS_TO_TICKS(200));
  }
}
inline void start() {
  const char *key=provision::active.token;
  // A public factory placeholder cannot authenticate a server.
  if (strlen(key)<16 || !strcmp(key,"REPLACE_WITH_YOUR_CAMERA_TOKEN")) return;
  if (xTaskCreate(task,"serverDiscovery",6144,nullptr,1,nullptr)!=pdPASS)
    Serial.println("UDP discovery unavailable; using configured server.");
}
}  // namespace ovserver
