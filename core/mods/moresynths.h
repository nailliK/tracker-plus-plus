// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Twelve synth parts in place of CE's three (MT_SYNTH_PARTS, modsBuild.h), and as many voices as
// my-settings.h says in place of 8, at most 8 of them on one part. The project file has room for three parts' settings and no more
// (strMtValues is a fixed 1,792 bytes), so the others' live in SynthPartsSettings::extra (mtStructs.h)
// and go into the project's mods.bin as a record of their own. Their patches are Workspace/3.patch to
// 11.patch, saved and copied by CE's own loops.
//
// A project never saved starts with the engines and voices of my-settings.h. A saved project without
// the record is from a three-synth firmware: all nine start Off, so the project sounds as it did.
//
// USB: the 28 channels have three synth pairs, which the parts share: Synths 1, 4, 7 and 10 in the
// first, 2, 5, 8 and 11 in the second, 3, 6, 9 and 12 in the third (UsbOutput.h).

#ifndef MODS_MORESYNTHS_H_
#define MODS_MORESYNTHS_H_

#include "modsBuild.h"
#include "modsStore.h"

#include "../../my-settings.h"

namespace mods
{
namespace moresynths
{

constexpr uint8_t kRecord = 239; // past the mods' records (id + 1), before project::kImportsRecord
constexpr uint8_t kRecordVersionOne = 1; // the four-synth build's: Synth 4's settings only
constexpr uint8_t kRecordVersion = 2;    // Synth 4's to Synth 12's
constexpr int kFirstPart = 3;

struct Start
{
    const char* engine;
    int voices;
};
constexpr Start kStart[] = {
    { MY_SYNTH_1 }, { MY_SYNTH_2 }, { MY_SYNTH_3 }, { MY_SYNTH_4 },  { MY_SYNTH_5 },  { MY_SYNTH_6 },
    { MY_SYNTH_7 }, { MY_SYNTH_8 }, { MY_SYNTH_9 }, { MY_SYNTH_10 }, { MY_SYNTH_11 }, { MY_SYNTH_12 },
};
constexpr bool startFits()
{
    int total = 0;
    for (const Start& start : kStart)
    {
        if (start.voices < 0 || start.voices > MY_VOICES_PER_SYNTH)
        {
            return false;
        }
        total += start.voices;
    }
    return total <= MY_TOTAL_VOICES;
}
static_assert(startFits(), "my-settings.h: a starting synth has more voices than MY_VOICES_PER_SYNTH, or "
                           "together they have more than MY_TOTAL_VOICES");

// The voices a part may have: what it asks for, within what the parts before it leave of max, and
// at most perPart.
constexpr int voicesLeft(int wanted, int others, int max, int perPart)
{
    const int left = max - others < perPart ? max - others : perPart;
    return wanted < 0 || left <= 0 ? 0 : (wanted < left ? wanted : left);
}

// Workspace loaded, before CE hands the settings to the synth. neverSaved: New Project. Returns the
// first part the project has no settings for: any Workspace patch from there on is another project's.
int load(const Store& store, bool neverSaved);

// The settings into the record, if they differ from it. True if it changed.
bool storeIfEdited(Store& store);

} // namespace moresynths
} // namespace mods

#endif // MODS_MORESYNTHS_H_
