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

enum class State : uint8_t
{
    off,
    on,
    failed, // until the next power-on: its stack overflowed, or the start-up check failed
};

// The longest a main-loop pass may start new engine work for (tl::Runtime::update's budget).
constexpr uint32_t kUpdateBudgetUs = 2000;

#if defined(MT_HOST_TEST)
inline void init() {} // the host tests have no engine
inline void update() {}
inline bool wantsUpdate() { return false; }
inline void reset() {}
inline bool setLive(bool) { return false; }
#else
// Boot, before mods.cfg is read (mods::init, from TrackerImpl::init, after main's SEMC_Init): zeroes the mod's DTCM
// state, and port::init() sets up the port's state in SDRAM (thePort, MT_SDRAM). The engine is made later, in the
// main loop, by memory::construct() (liveMemory.h).
void init();

// Main loop, every pass, from mods::update() while wantsUpdate(): the switch is On (Live on or off: the editor is
// answered either way), or has just gone Off and the editor hasn't been told yet (livePort.h). The first pass with the switch On runs the engine's start-up check (liveStack.h's selfTest),
// once per boot. The engine's work runs on Live mode's own stack; an overflow there stops Live mode.
void update();
bool wantsUpdate();

// The registry's reset, when a Workspace has loaded: Live is off after every power-on and project load.
// (mods::onProjectLeaving turns it off before the old project's data goes.)
void reset();

// Main loop. On: the song's notes stop and its steps stay silent until Live is off again; the engine starts
// empty. Off: every live note stops, and the song plays again. The transport and the project aren't touched.
// Returns false, and changes nothing, if it can't be turned on: the switch Off, State::failed, a project
// being opened, or an export running.
bool setLive(bool on);

State state();

// The longest update() of the last second or so, in microseconds.
uint32_t lastUpdateUs();

// Read by the song's steps in the audio interrupt (mtSequencer.cpp), set by setLive() only. DTCM.
extern volatile bool gSilenceSong;
inline bool silencesSong()
{
    return gSilenceSong;
}
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE

#endif /* MODS_LIVE_LIVE_H_ */
