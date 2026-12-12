#include "../firmware/OV3660_P1/config_store.h"
#include <cassert>
#include <string>
#include <vector>
#include <iostream>

struct MemoryNvs {
  std::vector<char> blob;
  bool fail=false;
  bool isKey(const char*) const { return !blob.empty(); }
  size_t getBytesLength(const char*) const { return blob.size(); }
  size_t getBytes(const char*,char *dst,size_t n) {
    if (fail || n!=blob.size()) return 0;
    memcpy(dst,blob.data(),n); return n;
  }
  size_t putBytes(const char*,const char *src,size_t n) {
    if (fail) return 0;
    blob.assign(src,src+n); return n;
  }
  bool remove(const char*) { if (fail) return false; blob.clear(); return true; }
};

int main() {
  using namespace ovconfig;
  const std::string j=R"({"ssid":"Mạng nhà","password":"wifi-test-only","token":"test-token-example","server_url":"http://192.168.1.8:8000/api/frames","camera_id":"cam01","request_id":"11111111111111111111111111111111"})";
  MemoryNvs nvs; Profile p={}; copy(p.camera,"fallback");
  assert(read(nvs,p)==Read::Missing && !strcmp(p.camera,"fallback"));
  assert(save(nvs,j.c_str())==Save::Ok);
  assert(read(nvs,p)==Read::Loaded && !strcmp(p.ssid,"Mạng nhà") && !strcmp(p.camera,"cam01"));
  auto original=nvs.blob;
  auto replace=[&](std::string old,std::string value) {
    auto s=j; s.replace(s.find(old),old.size(),value); return s;
  };
  for (auto bad : {replace("test-token-example","short"),replace("test-token-example",std::string(129,'a')),
                   replace("test-token-example","123456789012345 "), replace("http://","https://"),
                   replace("192.168.1.8","user@machine"),replace("8000","65536"),replace("8000","0"),
                   replace("cam01","lPt1"),replace("cam01","bad/id"),replace("cam01","bad\\u0000oops"),
                   replace("wifi-test-only","123"),replace("Mạng nhà",std::string(33,'b')),
                   replace("cam01",std::string(49,'a')),replace("cam01","X\\nY"),
                   replace("\"ssid\"", "\"other\""),j+"{}",j.substr(0,j.size()-1)+",\"ssid\":\"a\"}",
                   replace("\"cam01\"","[{}]")}) {
    assert(save(nvs,bad.c_str())==Save::Invalid && nvs.blob==original);
  }
  for (auto good : {replace("test-token-example",std::string(16,'!')),replace("test-token-example",std::string(128,'~')),
                    replace("wifi-test-only",""),replace("wifi-test-only",std::string(64,'a')),
                    replace("Mạng nhà",R"(b\\ack\"quote)"),replace("cam01",std::string(48,'a'))}) {
    assert(parse(good.c_str(),p));
  }
  nvs.fail=true; assert(save(nvs,replace("cam01","next").c_str())==Save::Storage);
  assert(!reset(nvs) && nvs.blob==original); nvs.fail=false;
  nvs.blob.back()='X'; copy(p.camera,"fallback");
  assert(read(nvs,p)==Read::Invalid && !strcmp(p.camera,"fallback"));
  assert(reset(nvs) && reset(nvs) && !nvs.isKey(recordKey));

  Reader rx;
  auto send=[&](const std::string &s) {
    std::vector<Input> commands;
    for (char c:s) { auto cmd=rx.feed(c); if(cmd!=Input::None) commands.push_back(cmd); }
    return commands;
  };
  assert(send("t")==std::vector<Input>{Input::Test});
  assert(send("c")==std::vector<Input>{Input::Capture});
  assert(send("CF").empty() && send("G?\r\n")==std::vector<Input>{Input::Line} && !strcmp(rx.line,"CFG?"));
  assert(send("CFG "+j+"\n")==std::vector<Input>{Input::Line} && !strcmp(rx.line+4,j.c_str()));
  assert(send("CFG "+std::string(2300,'t')+"cccc\n")==std::vector<Input>{Input::TooLong});
  assert(send("CFGRESET\n")==std::vector<Input>{Input::Line} && !strcmp(rx.line,"CFGRESET"));
  std::cout<<"OK: validation, complete blob, defaults, failed save/reset, corruption and serial framing\n";
}
