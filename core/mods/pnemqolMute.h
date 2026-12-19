// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// PNEM QoL's Synth Mute, the audio side (after P-N-E-M's PolySynth::applyMute in PNEM CE).
//
// PolySynth::update runs in the audio interrupt. It renders a muted part as usual, so its voices,
// envelopes and LFOs run on, and then this scales the part's output and its two sends to silence
// over one block (no click). Once a part is muted and faded, its blocks go unsent: with
// AUDIO_NULL_IS_SILENCE that is silence, and the mixer, sends and effects downstream skip it. In
// render mode (export) the block is sent zeroed instead, as CE sends zeroed blocks there.
//
// A part CE skips (silent, no voices, loading) takes its new gain at once: otherwise a note that
// starts on a part muted while it was silent would fade out over its first block, about 3 ms of it
// heard.
//
// State: three flags the main loop sets and three gains only the interrupt writes, in DTCM. With
// nothing muted (the item Off, or no button pressed) the gains stay at "playing" and nothing here
// changes a sample.

#ifndef MODS_PNEMQOLMUTE_H_
#define MODS_PNEMQOLMUTE_H_

#include "modsBuild.h"

#if MT_HAS_PNEMQOL

#include "modsBuild.h"
#include <cstdint>

namespace mods
{
namespace pnemqol
{
namespace mute
{

constexpr int kParts = MT_SYNTH_PARTS; // CE's kSynthParts

struct State
{
    volatile uint8_t muted[kParts]; // set by the main loop: 1 the part is muted
    float down[kParts];             // the interrupt's: how far muted the last block ended, 0 or 1
};

// Zero at start-up: every part plays.
extern State state;

// One block: the buffers scaled from gain `from` to `to`, the last sample at `to` (count buffers
// of `frames` floats). In ITCM; called only in the block a mute changes.
void ramp(float* const* buffers, int count, int frames, float from, float to);

// CE skipped the part this block.
inline void skipped(int part)
{
    state.down[part] = state.muted[part] != 0 ? 1.0f : 0.0f;
}

// CE skipped this part and the ones after it (the overload cooldown, the time limit).
inline void skippedFrom(int first)
{
    for (int p = first; p < kParts; p++)
    {
        skipped(p);
    }
}

// After the engine and Synth FX have filled the part's buffers. False: the part is muted and
// faded, so its blocks go unsent (never in render mode, where they are zeroed instead).
inline bool apply(int part, float* const* buffers, int count, int frames, bool renderMode)
{
    const float from = state.down[part];
    const float to = state.muted[part] != 0 ? 1.0f : 0.0f;
    if (from == 0.0f && to == 0.0f)
    {
        return true; // playing: CE's samples, untouched
    }
    if (from == 1.0f && to == 1.0f && !renderMode)
    {
        return false;
    }
    ramp(buffers, count, frames, 1.0f - from, 1.0f - to);
    state.down[part] = to;
    return true;
}

} // namespace mute
} // namespace pnemqol
} // namespace mods

#endif // MT_HAS_PNEMQOL

#endif /* MODS_PNEMQOLMUTE_H_ */
