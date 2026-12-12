#pragma once
#include <stdint.h>

enum class ArmMode : uint8_t { Disarmed, Home, Away, Night };
struct Outputs { bool light; bool siren; };

// All durations use elapsed unsigned arithmetic, including across millis() rollover.
struct OutputLease {
  ArmMode mode = ArmMode::Away;
  uint32_t replyAt = 0, lightMs = 0, sirenMs = 0, revision = 0;
  uint32_t pirAt = 0, localStart = 0, lastLocal = 0, litAt = 0, continuousSince = 0;
  bool pendingPir = false, uploadFailed = false, local = false, cooling = false;
  bool nightLight = false, sounding = false, blocked = false, revisionSeen = false;
  bool outageNotified = false;
  uint8_t misses = 0;
  void pir(uint32_t now) {
    if (mode == ArmMode::Disarmed) return;
    pendingPir = true; pirAt = now; uploadFailed = false;
    if (mode == ArmMode::Night) { litAt = now; nightLight = true; }
  }
  void failedUpload() { if (pendingPir) uploadFailed = true; }
  void failedPoll() { if (misses < 2) ++misses; }
  void answer(uint32_t sentAt, uint32_t light, uint32_t siren, ArmMode nextMode, uint32_t rev) {
    if (light > 60000 || siren > 60000) { failedPoll(); return; }
    const bool stop = (revisionSeen && rev != revision) || nextMode == ArmMode::Disarmed;
    if (stop || misses >= 2) pendingPir = false;
    if (stop) { local = false; nightLight = false; }
    // A restored connection may cancel the pre-alarm. An active local siren
    // continues until a stop revision, disarm or its own deadline.
    if (misses >= 2 && local && sentAt-localStart < 5000) local = false;
    if (!siren && !local) { blocked = false; sounding = false; }
    replyAt = sentAt; lightMs = light; sirenMs = siren; misses = 0;
    mode = nextMode; revision = rev; revisionSeen = true; outageNotified=false;
  }
  Outputs sample(uint32_t now, uint32_t holdMs = 30000, bool notifyOnLoss = false) {
    if (pendingPir && now-pirAt >= 15000) pendingPir = false;
    if (cooling && now-lastLocal >= 60000) cooling = false;
    if (nightLight && now-litAt >= 8000) nightLight = false;
    if ((local || sounding) && misses>=2) outageNotified=true;
    if (mode != ArmMode::Disarmed && pendingPir && misses >= 2 && uploadFailed && !cooling && !local) {
      local = true; localStart = pirAt; pendingPir = false; outageNotified=true;
    } else if (notifyOnLoss && !outageNotified && revisionSeen && misses>=2 && !local && !cooling &&
               mode!=ArmMode::Disarmed && now-replyAt>=30000) {
      local=true; localStart=now; outageNotified=true;
    }
    if (local && now-localStart >= 5000 + holdMs) {
      local = false; cooling = true; lastLocal = now;
    }
    const bool localRing = local && now-localStart >= 5000;
    bool siren = localRing || (now-replyAt < sirenMs);
    if (!siren) { sounding = false; blocked = false; }
    if (siren && !sounding && !blocked) { continuousSince = now; sounding = true; }
    if (sounding && now-continuousSince >= 60000) { sounding = false; blocked = true; }
    bool flash = local && !localRing && ((now-localStart)/250)%2 == 0;
    // An expired grant is consumed so a full uptime rollover cannot resurrect it.
    if (now-replyAt >= lightMs) lightMs=0;
    if (now-replyAt >= sirenMs) sirenMs=0;
    return {nightLight || now-replyAt < lightMs || flash || localRing, siren && !blocked};
  }
};
