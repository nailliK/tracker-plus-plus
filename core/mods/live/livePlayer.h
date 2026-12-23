// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// A Live mode note on a sample track: playerEngine's own note-on, with the pattern's controls held as the
// sequencer holds a step's effects, so CE's code applies them at the note and at every refresh after it. (Its
// mod*() calls alone don't last: update() writes pan, the sends, volume and cutoff again in the same block.)
//
// Before Live's note, modsLiveClear() takes back the controls and the effects that the song's last step left on the
// track, as CE's own note-on ends the effects before it. When the song's note (or a pad's) takes the player from
// Live's, modsLiveTaken() takes back Live's controls and the filter's resonance, and when Live goes off
// modsLiveRestore() does it and ends Live's note, on the tracks where Live's note is still the last: neither colours
// the other.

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
    bool used;         // Live's note is the player's last: no other note has taken it since
    uint16_t controls; // if so: SampleControls bits, the controls that Live's note holds on the player
    int32_t resonance; // and the filter's before Live's first note. CE sets it only for an instrument with its filter on
};

// The track's state while Live's note is its player's last; nullptr while Live is off. Audio interrupt, or with it
// masked.
SampleTrack* sampleTrack(int track);

// A Live note's fraction of a semitone (SampleControls::kFineTune, cents) goes on top of the instrument's own Fine Tune,
// as CE's player takes one fine tune for both: whole semitones past CE's +-100 cents go into the note (0 to 120). Not
// with `carry` false (Beat Slice, whose note picks the slice): there the cents stop at +-100.
struct Pitch
{
    int note;
    int cents;
};
constexpr Pitch addFineTune(int note, int instrumentCents, int liveCents, bool carry = true)
{
    int cents = instrumentCents + liveCents;
    while (cents > 100)
    {
        cents -= 100;
        note += carry ? 1 : 0;
    }
    while (cents < -100)
    {
        cents += 100;
        note -= carry ? 1 : 0;
    }
    if (!carry)
    {
        const int sum = instrumentCents + liveCents;
        cents = sum > 100 ? 100 : sum < -100 ? -100 : sum;
    }
    return { note < 0 ? 0 : note > 120 ? 120 : note, cents };
}

// The note that Host::start() is starting; nullptr for any other note-on (the pads', the song's).
const SampleControls* startingNote();

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE

#endif /* MODS_LIVE_LIVEPLAYER_H_ */
