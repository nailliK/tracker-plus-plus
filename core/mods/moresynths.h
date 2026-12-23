// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// As many synth parts as my-settings.h has MY_SYNTH_n lines (MT_SYNTH_PARTS, modsBuild.h), and as many
// voices as it says. The project file has room for three parts' settings and no more (strMtValues is a
// fixed 1,792 bytes), so those from Synth 4 on live in SynthPartsSettings::extra (mtStructs.h) and go into
// the project's mods.bin as a record of their own. Their patches are Workspace/3.patch on, saved and copied
// by CE's own loops.
//
// A project never saved starts with the engines and voices of my-settings.h. A saved project without
// the record starts the parts past the third Off, as a three-synth firmware played it.
//
// USB: CE's three synth pairs carry Synths 1 to 3. The others are in the master mix only.

#ifndef MODS_MORESYNTHS_H_
#define MODS_MORESYNTHS_H_

#include "modsBuild.h"
#include "modsStore.h"

#include "../../my-settings.h"

#include <array>
#include <utility>

namespace mods
{
namespace moresynths
{

constexpr uint8_t kRecord = 239; // past the mods' records (id + 1), before project::kImportsRecord
constexpr uint8_t kRecordVersion = 2; // the settings of the parts from Synth 4 on
constexpr int kFirstPart = 3;

// A MY_SYNTH_n line: its engine by place in the Model list (1 = the first), as CE's defaults pick theirs, or by the
// name the Tracker shows; then its voices.
struct Start
{
    constexpr Start(int modelPlace, int voiceCount) : engine(nullptr), place(modelPlace), voices(voiceCount) {}
    constexpr Start(const char* name, int voiceCount) : engine(name), place(0), voices(voiceCount) {}
    const char* engine; // nullptr: by place
    int place;
    int voices;
};
constexpr Start kStart[MT_SYNTH_PARTS] = {
#include "mySynthsList.inc"
};
constexpr bool startFits()
{
    int total = 0;
    for (const Start& start : kStart)
    {
        if (start.voices < 0 || start.voices > MY_VOICES_PER_SYNTH || (start.engine == nullptr && start.place < 1))
        {
            return false;
        }
        total += start.voices;
    }
    return total <= MY_TOTAL_VOICES;
}
static_assert(startFits(), "my-settings.h: a starting synth's place in the Model list is below 1, or it has more voices "
                           "than MY_VOICES_PER_SYNTH, or together they have more than MY_TOTAL_VOICES");

// "Synth 1" on, as CE's Sidechain list names its three
struct Name
{
    char text[sizeof("Synth 99")];
};
constexpr Name name(int part)
{
    Name out{};
    int at = 0;
    for (const char c : "Synth ")
    {
        if (c != 0)
        {
            out.text[at++] = c;
        }
    }
    const int number = part + 1; // 1 to 99 (mySynthsCount.h)
    if (number >= 10)
    {
        out.text[at++] = static_cast<char>('0' + number / 10);
    }
    out.text[at] = static_cast<char>('0' + number % 10);
    return out;
}
template<int... part>
constexpr std::array<Name, sizeof...(part)> names(std::integer_sequence<int, part...>)
{
    return { name(part)... };
}
inline constexpr auto kNames = names(std::make_integer_sequence<int, MT_SYNTH_PARTS>{});

// The voices a part may have: what it asks for, within what the parts before it leave of max, and
// at most perPart.
constexpr int voicesLeft(int wanted, int others, int max, int perPart)
{
    const int left = max - others < perPart ? max - others : perPart;
    return wanted < 0 || left <= 0 ? 0 : (wanted < left ? wanted : left);
}

// Workspace loaded, before CE hands the settings to the synth. neverSaved: New Project.
void load(const Store& store, bool neverSaved);

// The settings into the record, if they differ from it. True if it changed.
bool storeIfEdited(Store& store);

} // namespace moresynths
} // namespace mods

#endif // MODS_MORESYNTHS_H_
