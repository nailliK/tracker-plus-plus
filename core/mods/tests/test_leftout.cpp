// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// modsLeftOut.h's sizes are the mods' own (a build without a mod can't ask it). If one fails, a mod's record has
// changed size: put the new size in modsLeftOut.h.

#include "acidfill.h"
#include "arpfill.h"
#include "colorsong.h"
#include "humanize.h"
#include "masterfx.h"
#include "modsLeftOut.h"
#include "pnemqol.h"
#include "resample.h"
#include "slicethru.h"
#include "swing.h"
#include "synthfx/synthfxMod.h"
#include "tracklen.h"
#include "wr2.h"

#include <cstdio>

using namespace mods;

int main()
{
    const struct
    {
        const char* name;
        size_t leftOut;
        size_t mod;
    } sizes[] = {
        { "Acid Fill", leftout::acidfill, acidfill::kRecordSize },
        { "Arp Fill", leftout::arpfill, arpfill::kRecordSize },
        { "Color Song", leftout::colorsong, colorsong::kMaxRecordSize },
        { "Global Swing", leftout::swing, swing::kRecordSize },
        { "Humanize", leftout::humanize, humanize::kRecordSize },
        { "Master FX", leftout::masterfx, sizeof(masterfx::Settings) },
        { "PNEM QoL", leftout::pnemqol, pnemqol::kRecordSize },
        { "Resample", leftout::resample, resample::kRecordSize },
        { "Slice Loop", leftout::slicethru, slicethru::kRecordSize },
        { "Synth FX", leftout::synthfx, synthfx::kRecordSizeV4 },
        { "Track Length", leftout::tracklen, tracklen::kMaxRecordSize },
        { "Weighted Random", leftout::wr2, wr2::kMaxRecordSize },
    };
    int failures = 0;
    for (const auto& s : sizes)
    {
        if (s.leftOut != s.mod)
        {
            printf("FAIL %s: modsLeftOut.h has %zu, the mod %zu\n", s.name, s.leftOut, s.mod);
            failures++;
        }
    }
    printf("%zu checks, %d failures\n", sizeof(sizes) / sizeof(sizes[0]), failures);
    return failures == 0 ? 0 : 1;
}
