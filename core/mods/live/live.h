// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode: tracker-live's live-coding engine (engine/, copied by tracker-live's
// scripts/refresh-firmware-engine.sh) played on the Tracker's own voices. The mod is device-wide,
// as Templates: only its Config -> Mods switch counts (mods::liveOn()). Off, nothing of it runs
// and its memory is unused. Plan: LIVE_PLAN.md.

#ifndef MODS_LIVE_LIVE_H_
#define MODS_LIVE_LIVE_H_

#include "mods.h"

#if MT_HAS_LIVE

namespace mods
{
namespace live
{

// Its mods.bin record id, as the registry gives every mod one. Live mode keeps nothing in
// mods.bin (nothing of it is ever saved), so the record is never written.
constexpr uint8_t kRecord = static_cast<uint8_t>(Mod::live) + 1;
constexpr uint8_t kRecordVersion = 0;

// Boot, before mods.cfg is read. Touches no SDRAM: the engine is made later, in the main loop, by
// memory::construct() (liveMemory.h).
// Zeroes the mod's DTCM state only.
// update(): main loop, from mods::update() while the switch is On. For now it runs the engine's
// start-up check once (liveStack.h's selfTest): in the first pass after boot with the switch On, or
// the first after it is turned On.
#if defined(MT_HOST_TEST)
inline void init() {} // the host tests have no engine
inline void update() {}
#else
void init();
void update();
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE

#endif /* MODS_LIVE_LIVE_H_ */
