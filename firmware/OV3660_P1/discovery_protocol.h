#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "config_store.h"

namespace ovdiscovery {
constexpr uint16_t port=37020;
constexpr size_t maxPacket=256;
using Mac = bool (*)(const char *key, const char *message, uint8_t out[32]);
using Equal = bool (*)(const uint8_t *, const uint8_t *, size_t);

inline bool packMac(Mac sign,const char *key,const char *message,char (&hex)[65]) {
  uint8_t raw[32];
  if (!sign(key,message,raw)) return false;
  const char digits[]="0123456789abcdef";
  for (size_t i=0;i<sizeof(raw);++i) {
    hex[2*i]=digits[raw[i]>>4]; hex[2*i+1]=digits[raw[i]&15];
  }
  hex[64]=0; return true;
}
inline bool request(const char *key,const char *nonce,const char *camera,Mac sign,char (&wire)[maxPacket+1]) {
  if (!ovconfig::hexId(nonce) || !ovconfig::cameraId(camera)) return false;
  char msg[96],sig[65];
  snprintf(msg,sizeof(msg),"find|%s|%s",nonce,camera);
  if (!packMac(sign,key,msg,sig)) return false;
  snprintf(wire,sizeof(wire),"OV3660-FIND/1 %s %s %s",nonce,camera,sig);
  return true;
}
inline bool readPort(const char *s,uint16_t &out) {
  if (!*s || *s=='0') return false;
  unsigned n=0;
  for (;*s;++s) {
    if (*s<'0' || *s>'9') return false;
    n=n*10+unsigned(*s-'0');
    if (n>65535) return false;
  }
  out=uint16_t(n); return true;
}
// sourceIp is the dotted IPv4 obtained from recvfrom, not a field supplied by the response.
inline bool accept(const uint8_t *packet,size_t n,const char *sourceIp,const char *nonce,const char *camera,
                   const char *key,Mac sign,Equal equal,uint16_t &acceptedPort) {
  if (!n || n>maxPacket || memchr(packet,0,n) || !ovconfig::hexId(nonce)) return false;
  char buf[maxPacket+1];
  memcpy(buf,packet,n); buf[n]=0;
  char *parts[6]={buf};
  for (size_t i=1;i<6;i++) {
    char *space=strchr(parts[i-1],' ');
    if (!space || space==parts[i-1]) return false;
    *space=0; parts[i]=space+1;
  }
  if (strcmp(parts[0],"OV3660-HERE/1") || strcmp(parts[1],nonce) || strcmp(parts[2],camera) ||
      strcmp(parts[3],sourceIp) || strlen(sourceIp)>15 || strlen(parts[5])!=64) return false;
  uint16_t httpPort=0;
  if (!readPort(parts[4],httpPort)) return false;
  char message[112],expected[65];
  snprintf(message,sizeof(message),"%s|%s|%s|%s",nonce,camera,sourceIp,parts[4]);
  if (!packMac(sign,key,message,expected) ||
      !equal((const uint8_t*)expected,(const uint8_t*)parts[5],64)) return false;
  acceptedPort=httpPort; return true;
}
}  // namespace ovdiscovery
