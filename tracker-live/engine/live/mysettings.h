// SPDX-License-Identifier: GPL-3.0-or-later
// The synths as my-settings.h, at the top of the firmware repo, sets them. The firmware and the
// simulator build with the same file, so both have the same synths and voices. The build puts the
// repo's top folder on the include path.
#pragma once
#include "my-settings.h"

// As many synths as MY_SYNTH_n lines, counted as core/mods/modsBuild.h counts MT_SYNTH_PARTS.
#if defined(MY_SYNTH_12)
#define TL_MY_SYNTHS 12
#elif defined(MY_SYNTH_11)
#define TL_MY_SYNTHS 11
#elif defined(MY_SYNTH_10)
#define TL_MY_SYNTHS 10
#elif defined(MY_SYNTH_9)
#define TL_MY_SYNTHS 9
#elif defined(MY_SYNTH_8)
#define TL_MY_SYNTHS 8
#elif defined(MY_SYNTH_7)
#define TL_MY_SYNTHS 7
#elif defined(MY_SYNTH_6)
#define TL_MY_SYNTHS 6
#elif defined(MY_SYNTH_5)
#define TL_MY_SYNTHS 5
#elif defined(MY_SYNTH_4)
#define TL_MY_SYNTHS 4
#elif defined(MY_SYNTH_3)
#define TL_MY_SYNTHS 3
#elif defined(MY_SYNTH_2)
#define TL_MY_SYNTHS 2
#elif defined(MY_SYNTH_1)
#define TL_MY_SYNTHS 1
#else
#error "my-settings.h has no MY_SYNTH_1"
#endif

namespace tl {

struct MySynth {
    const char* engine;
    int voices;  // 0: off
};

// What a new project's synths start with, in order.
constexpr MySynth kMySynths[] = {
    {MY_SYNTH_1},
#if TL_MY_SYNTHS > 1
    {MY_SYNTH_2},
#endif
#if TL_MY_SYNTHS > 2
    {MY_SYNTH_3},
#endif
#if TL_MY_SYNTHS > 3
    {MY_SYNTH_4},
#endif
#if TL_MY_SYNTHS > 4
    {MY_SYNTH_5},
#endif
#if TL_MY_SYNTHS > 5
    {MY_SYNTH_6},
#endif
#if TL_MY_SYNTHS > 6
    {MY_SYNTH_7},
#endif
#if TL_MY_SYNTHS > 7
    {MY_SYNTH_8},
#endif
#if TL_MY_SYNTHS > 8
    {MY_SYNTH_9},
#endif
#if TL_MY_SYNTHS > 9
    {MY_SYNTH_10},
#endif
#if TL_MY_SYNTHS > 10
    {MY_SYNTH_11},
#endif
#if TL_MY_SYNTHS > 11
    {MY_SYNTH_12},
#endif
};
constexpr int kMySynthCount = TL_MY_SYNTHS;
constexpr int kMyVoicesPerSynth = MY_VOICES_PER_SYNTH;  // the most one synth can have
constexpr int kMyTotalVoices = MY_TOTAL_VOICES;         // over all synths

}  // namespace tl
