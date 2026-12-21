// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// A Live mode note on a sample track: playerEngine's own note-on, with the pattern's controls held as the
// sequencer holds a step's effects, so CE's code applies them at the note and at every refresh after it. (Its
// mod*() calls alone don't last: update() writes pan, the sends, volume and cutoff again in the same block.)
//
// Before a note, and when Live goes off, modsLiveClear() takes back the controls and the effects that the song's
// last step left on the track, modsLiveRestore() the filter's resonance too: neither colours the other.

#ifndef MODS_LIVE_LIVEPLAYER_H_
#define MODS_LIVE_LIVEPLAYER_H_

#include "modsBuild.h"

#if MT_HAS_LIVE

#include <cstdint>

namespace mods
{
namespace live
{

struct SampleControls
{
    enum Control : uint8_t
    {
        kSlice,      // index
        kFineTune,   // cents, signed
        kFilter,     // cutoff 0..65535, of filterType
        kResonance,  // 0..65535 of the instrument's range
        kPan,        // 0..100
        kBegin,      // 0..65535 of the sample
        kEnd,
        kReverse,
        kAttack,     // ms
        kRelease,    // ms
        kOverdrive,  // 0..100
        kBitDepth,   // 4..16
        kReverbSend, // 0..100
        kDelaySend,

        kCount
    };

    uint16_t set;            // bits: Control
    uint8_t filterType;      // strInstrument::filterType
    uint16_t value[kCount];

    void put(Control c, uint16_t v)
    {
        set |= 1u << c;
        value[c] = v;
    }
    bool has(Control c) const { return (set >> c & 1) != 0; }
};

// What Live keeps of a sample track's player.
struct SampleTrack
{
    bool used;         // a note of Live's played here
    int32_t resonance; // if so: the filter's before it. CE sets it only for an instrument with its filter on
};

// The note that Host::start() is starting; nullptr for any other note-on (the pads', the song's).
const SampleControls* startingNote();

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE

#endif /* MODS_LIVE_LIVEPLAYER_H_ */
