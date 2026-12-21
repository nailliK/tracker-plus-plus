// SPDX-License-Identifier: GPL-3.0-or-later
// What differs between the machines the engine plays on. Runtime::init() takes one.
#pragma once
#include <stdint.h>

namespace tl {

struct Profile {
    int64_t rateNum, rateDen;  // sample rate
    bool follow;               // the host gives the transport
    bool directTracks;         // dN plays on track N; no borrowing
    int trackNotes;            // samples ringing on one track, 1..VoicePool::kTrackNotes
    bool synthBudget;          // Runtime::setSynthBudget() applies
    bool loadSynths;           // `synth` loads patches
    bool globalFx;             // size, delaytime and delayfeedback are allowed in patterns
    int sampleTracks;          // with directTracks: tracks 0..sampleTracks-1 play samples
};

// The simulator, and what the engine did before there were profiles (the rate is the MK66's).
constexpr Profile kSimProfile{750000, 17, false, false, 3, true, true, true, 16};
// The Tracker+ firmware (mtplus): the project's own tracks and synths, in time with its sequencer.
constexpr Profile kTrackerPlusProfile{44100, 1, true, true, 1, false, false, false, 8};

}  // namespace tl
