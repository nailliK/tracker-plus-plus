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
    failed, // until the next power-on: its stack overflowed
};

#if defined(MT_HOST_TEST)
inline void init() {} // the host tests have no engine
inline void update() {}
inline bool wantsUpdate() { return false; }
inline bool setLive(bool) { return false; }
#else
// Boot, before mods.cfg is read (mods::init, from TrackerImpl::init, after main's SEMC_Init): zeroes the mod's DTCM
// state, and port::init() sets up the port's state in SDRAM (thePort, MT_SDRAM). The engine is made later, in the
// main loop, by memory::construct() (liveMemory.h).
void init();

// Main loop, every pass, from mods::update() while wantsUpdate(): the switch is On (Live on or off: the editor is
// answered either way), or has just gone Off and the editor hasn't been told yet (livePort.h). The first pass with
// the switch On makes the engine, once per boot. The engine's work runs on Live mode's own stack; an overflow there
// stops Live mode.
void update();
bool wantsUpdate();

// Main loop. On: the engine starts empty, and the song plays on with it. Off: every live note stops, as `hush`
// does. The transport and the project aren't touched.
// Returns false, and changes nothing, if it can't be turned on: the switch Off, State::failed, a project
// being opened, or an export running.
bool setLive(bool on);

State state();

// -- CE's hooks: the song and the pads beside Live (audio interrupt, or main loop with it masked) --
// A note to a synth part (MidiAdapter, once its channel is the part), Live's own included, with Live on or off. False:
// don't send it, as a note of Live's holds that pitch on the part and the part's one note-off for it is the last
// holder's.
bool synthNote(int part, uint8_t note, bool on);
void synthAllOff(int part); // All Notes Off to the part
// audioEngine::setSynthParam and cleanSynthParam (value nullptr), as they store a part's value from a source.
void synthParam(int param, int part, int source, const float* value);
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE

#endif /* MODS_LIVE_LIVE_H_ */
