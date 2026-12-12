#include "../firmware/OV3660_P1/output_lease.h"
#include <cassert>
int main() {
  OutputLease a;
  a.answer(100,30000,30000,ArmMode::Away,0);
  assert(a.sample(100).siren);
  a.failedPoll(); a.failedPoll();
  assert(a.sample(1000).siren && a.sample(30099).siren);
  assert(!a.sample(30100).siren);
  a.pir(35000); a.failedUpload();
  assert(!a.sample(35000).siren && a.sample(35000).light);
  assert(!a.sample(39999).siren && a.sample(40000).siren);
  assert(a.sample(69999).siren && !a.sample(70000).siren);
  a.pir(72000); a.failedUpload(); assert(!a.sample(78000).siren);
  a.answer(81000,0,0,ArmMode::Disarmed,1); a.failedPoll(); a.failedPoll();
  a.pir(82000); a.failedUpload(); assert(!a.sample(88000).siren);
  a.answer(91000,30000,30000,ArmMode::Home,2); assert(a.sample(91000).siren);
  a.answer(91299,0,0,ArmMode::Home,3); assert(!a.sample(91299).siren);
  a.answer(0xfffffff0,1000,1000,ArmMode::Night,3); assert(a.sample(50).siren);
  assert(!a.sample(1100).siren); a.pir(1200);assert(a.sample(1201).light);assert(!a.sample(9200).light);
  a.answer(10000,60000,60000,ArmMode::Away,4);
  for(uint32_t t=10000;t<70000;t+=1000){ a.answer(t,60000,60000,ArmMode::Away,4);assert(a.sample(t).siren); }
  assert(!a.sample(70000).siren);
  OutputLease loss;
  loss.failedPoll(); loss.failedPoll();
  assert(!loss.sample(40000,30000,true).light); // never had a valid reply
  loss.answer(50000,0,0,ArmMode::Away,1);
  loss.failedPoll(); loss.failedPoll();
  assert(!loss.sample(79999,30000,true).siren);
  assert(loss.sample(80000,30000,true).light);
  assert(loss.sample(85000,30000,true).siren);
  assert(!loss.sample(115000,30000,true).siren);
  assert(!loss.sample(200000,30000,true).light); // same outage, no repeat
  loss.answer(200001,0,0,ArmMode::Home,2);
  loss.failedPoll(); loss.failedPoll();
  assert(loss.sample(230001,30000,true).light);
  assert(loss.sample(235001,30000,true).siren);
  loss.answer(250000,0,0,ArmMode::Night,3);
  loss.failedPoll(); loss.failedPoll();
  assert(loss.sample(280000,30000,true).light);
  loss.answer(280001,0,0,ArmMode::Disarmed,4);
  assert(!loss.sample(285000,30000,true).siren);
  loss.failedPoll(); loss.failedPoll();
  assert(!loss.sample(320000,30000,true).light && !loss.sample(326000,30000,true).siren);
  OutputLease restored;
  restored.answer(1000,0,0,ArmMode::Away,3);
  restored.failedPoll(); restored.failedPoll();
  assert(restored.sample(31000,30000,true).light);
  assert(restored.sample(36000,30000,true).siren);
  restored.answer(37000,0,0,ArmMode::Away,3);
  assert(restored.sample(37500,30000,true).siren);
  restored.answer(64000,0,0,ArmMode::Away,3);
  assert(restored.sample(65999,30000,true).siren);
  assert(!restored.sample(66000,30000,true).siren);
  restored.answer(180000,0,0,ArmMode::Away,3);
  restored.failedPoll(); restored.failedPoll();
  assert(restored.sample(210000,30000,true).light);
  assert(restored.sample(215000,30000,true).siren);
  restored.answer(216000,0,0,ArmMode::Away,4);
  assert(!restored.sample(216001,30000,true).siren);
}
