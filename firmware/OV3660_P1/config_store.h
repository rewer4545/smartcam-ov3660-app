#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "cJSON.h"

namespace ovconfig {
constexpr size_t maxLine = 2048;
constexpr const char *recordKey = "profile1";

struct Profile {
  char ssid[33], password[65], url[257], token[129], camera[49], receipt[33];
};

template<size_t N>
inline bool copy(char (&dst)[N], const char *src) {
  if (!src || strlen(src) >= N) return false;
  memcpy(dst, src, strlen(src) + 1);
  return true;
}
inline bool alphaNum(char c) {
  return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
inline bool lowerHex(char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); }
inline bool hexId(const char *s) {
  if (strlen(s) != 32) return false;
  for (; *s; ++s) if (!lowerHex(*s)) return false;
  return true;
}
inline bool cameraId(const char *s) {
  size_t n = strlen(s);
  if (!n || n > 48) return false;
  for (size_t i=0; i<n; ++i) if (!alphaNum(s[i]) && s[i]!='_' && s[i]!='-') return false;
  if (n != 3 && n != 4) return true;
  char upper[5] = {};
  for (size_t i=0; i<n; ++i) upper[i] = (s[i]>='a' && s[i]<='z') ? s[i]-'a'+'A' : s[i];
  if (n==3) return strcmp(upper,"CON") && strcmp(upper,"AUX") && strcmp(upper,"NUL") && strcmp(upper,"PRN");
  return !((!strncmp(upper,"COM",3) || !strncmp(upper,"LPT",3)) && upper[3]>='1' && upper[3]<='9');
}
inline bool httpUrl(const char *url) {
  if (strncmp(url,"http://",7)) return false;
  const char *p=url+7;
  if (!alphaNum(*p)) return false;
  for (; *p && *p!='/' && *p!=':'; ++p) {
    if (!alphaNum(*p) && *p!='.' && *p!='-') return false;
    if (*p=='.' && (!alphaNum(p[-1]) || !alphaNum(p[1]))) return false;
  }
  if (!alphaNum(p[-1])) return false;
  if (*p==':') {
    unsigned port=0;
    for (++p; *p>='0' && *p<='9'; ++p) {
      port=port*10+unsigned(*p-'0');
      if (port>65535) return false;
    }
    if (!port) return false;
  }
  if (*p && *p!='/') return false;
  for (; *p; ++p) if (*p!='/' && *p!='_' && *p!='-' && *p!='.' && !alphaNum(*p)) return false;
  return true;
}
inline bool wifiText(const char *s) {
  for (; *s; ++s) if ((unsigned char)*s < 32 || (unsigned char)*s == 127) return false;
  return true;
}
inline bool valid(const Profile &p) {
  if (!*p.ssid || !wifiText(p.ssid) || !wifiText(p.password) || !httpUrl(p.url) || !cameraId(p.camera)) return false;
  size_t n=strlen(p.password);
  if (n && n<8) return false;
  if (n==64) for (const char *c=p.password; *c; ++c)
    if (!lowerHex(*c) && !(*c>='A' && *c<='F')) return false;
  if (strlen(p.token)<16) return false;
  for (const char *c=p.token; *c; ++c) if ((unsigned char)*c<33 || (unsigned char)*c>126) return false;
  return !*p.receipt || hexId(p.receipt);
}
// Accept one flat object. Reject escaped NUL before cJSON converts values to C strings.
inline bool flatInput(const char *s) {
  if (!s || strlen(s)>maxLine) return false;
  bool quoted=false, seenObject=false;
  for (size_t i=0; s[i]; ++i) {
    char c=s[i];
    if (quoted && c=='\\') {
      if (!s[++i] || !strncmp(s+i,"u0000",5)) return false;
    } else if (c=='"') quoted=!quoted;
    else if (!quoted && (c=='[' || c==']')) return false;
    else if (!quoted && c=='{') {
      if (seenObject) return false;
      seenObject=true;
    } else if (quoted && (unsigned char)c<32) return false;
  }
  return seenObject && !quoted;
}
inline bool parse(const char *json, Profile &out) {
  if (!flatInput(json)) return false;
  cJSON *root=cJSON_ParseWithOpts(json,nullptr,1);
  Profile next={};
  unsigned fields=0;
  bool ok=cJSON_IsObject(root);
  for (const cJSON *f=ok ? root->child : nullptr; f && ok; f=f->next) {
    if (!cJSON_IsString(f) || !f->valuestring) { ok=false; break; }
    const char *s=f->valuestring;
    unsigned bit=0;
    if (!strcmp(f->string,"ssid"))           { bit=1; ok=copy(next.ssid,s); }
    else if (!strcmp(f->string,"password"))  { bit=2; ok=copy(next.password,s); }
    else if (!strcmp(f->string,"server_url")){ bit=4; ok=copy(next.url,s); }
    else if (!strcmp(f->string,"token"))     { bit=8; ok=copy(next.token,s); }
    else if (!strcmp(f->string,"camera_id")) { bit=16; ok=copy(next.camera,s); }
    else if (!strcmp(f->string,"request_id")){ bit=32; ok=copy(next.receipt,s) && hexId(s); }
    else ok=false;
    if (fields & bit) ok=false;
    fields |= bit;
  }
  cJSON_Delete(root);
  if (!ok || (fields & 31)!=31 || !valid(next)) return false;
  out=next;
  return true;
}

enum class Read { Missing, Loaded, Invalid };
enum class Save { Ok, Invalid, Storage };
// One versioned NVS blob is committed by putBytes. Invalid or interrupted updates never combine fields.
template<class Nvs>
Read read(Nvs &store, Profile &out) {
  if (!store.isKey(recordKey)) return Read::Missing;
  size_t n=store.getBytesLength(recordKey);
  if (n<3 || n>maxLine+1) return Read::Invalid;
  char buf[maxLine+1];
  if (store.getBytes(recordKey,buf,n)!=n || buf[n-1]!='\0' || memchr(buf,0,n-1)) return Read::Invalid;
  return parse(buf,out) ? Read::Loaded : Read::Invalid;
}
template<class Nvs>
Save save(Nvs &store, const char *json) {
  Profile checked={};
  if (!parse(json,checked)) return Save::Invalid;
  size_t n=strlen(json)+1;
  return store.putBytes(recordKey,json,n)==n ? Save::Ok : Save::Storage;
}
template<class Nvs>
bool reset(Nvs &store) { return !store.isKey(recordKey) || store.remove(recordKey); }

enum class Input { None, Capture, Test, Line, TooLong };
class Reader {
  size_t used=0;
  bool reading=false, discard=false;
public:
  char line[maxLine+1]={};
  Input feed(char c) {
    if (!reading) {
      if (c=='c') return Input::Capture;
      if (c=='t') return Input::Test;
      if (c!='C') return Input::None;
      reading=true;
    }
    if (c=='\n' || c=='\r') {
      line[used]=0; used=0; reading=false;
      bool wasDiscard=discard; discard=false;
      return wasDiscard ? Input::TooLong : Input::Line;
    }
    if (c=='\0' || used==maxLine) discard=true;
    if (!discard) line[used++]=c;
    return Input::None;
  }
};
}  // namespace ovconfig
