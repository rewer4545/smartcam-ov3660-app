#include "../firmware/OV3660_P1/discovery_protocol.h"
#include <openssl/hmac.h>
#include <openssl/crypto.h>
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <string>

namespace {
const char key[]="local-fixture-token-OV3660";
const char nonce[]="00112233445566778899aabbccddeeff";
bool sign(const char *k,const char *msg,uint8_t dst[32]) {
  unsigned n=0;
  return HMAC(EVP_sha256(),k,int(strlen(k)),(const unsigned char*)msg,strlen(msg),dst,&n) && n==32;
}
bool equal(const uint8_t *a,const uint8_t *b,size_t n) { return CRYPTO_memcmp(a,b,n)==0; }
bool accepts(const std::string &packet,const char *source,const char *challenge,const char *camera,uint16_t &port) {
  return ovdiscovery::accept((const uint8_t*)packet.data(),packet.size(),source,challenge,camera,key,sign,equal,port);
}
}
int main(int argc,char **argv) {
  char wire[ovdiscovery::maxPacket+1];
  assert(ovdiscovery::request(key,nonce,"cam01",sign,wire));
  assert(std::string(wire)=="OV3660-FIND/1 "+std::string(nonce)+" cam01 088e491c730356c9e6ff8e6942e245c084638e8303239d04d571752c6ee66a9f");
  // Local integration harness pipes a reply from the real Python server back into this same verifier.
  if (argc==2 && std::string(argv[1])=="--fixture-request") { std::cout<<wire; return 0; }
  if (argc==4 && std::string(argv[1])=="--fixture-check") {
    std::string packet; std::getline(std::cin,packet);
    uint16_t port=0;
    return accepts(packet,argv[2],nonce,"cam01",port) && port==std::atoi(argv[3]) ? 0 : 1;
  }
  const std::string prefix="OV3660-HERE/1 "+std::string(nonce)+" cam01 192.168.1.24 ";
  const std::string signature="cfacacc6fa5bf4ef295d691a4eab5331f1e901338f18ef1469d73a08ae9c2c1a";
  const std::string reply=prefix+"8000 "+signature;
  uint16_t port=65535;
  assert(accepts(reply,"192.168.1.24",nonce,"cam01",port) && port==8000);
  port=37;
  for (const auto &bad : {prefix+"8001 "+signature,prefix+"08000 "+signature,prefix+"0 "+signature,
                           prefix+"65536 "+signature,reply+" ",reply.substr(0,reply.size()-1)+"f",
                           reply+std::string(1,'\0'),std::string(300,'a')})
    assert(!accepts(bad,"192.168.1.24",nonce,"cam01",port));
  assert(!accepts(reply,"192.168.1.25",nonce,"cam01",port));
  assert(!accepts(reply,"192.168.1.24","10112233445566778899aabbccddeeff","cam01",port));
  assert(!accepts(reply,"192.168.1.24",nonce,"cam02",port) && port==37);
  assert(!ovdiscovery::request(key,"00","cam01",sign,wire));
  std::cout<<"OK: SHA-256 interop vector, source address, nonce, camera ID, port and tag checks\n";
}
