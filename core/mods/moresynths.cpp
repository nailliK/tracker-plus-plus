// Modular-Trackular mods. SPDX-License-Identifier: MIT
#include "moresynths.h"

#if MT_HAS_MORESYNTHS && !defined(MT_HOST_TEST)

#include "Synth.h"
#include "coldHeap.h"
#include "fileManager.h"
#include "mtStructs.h"

#include <cstring>

extern strMtProject mtProject;

namespace mods
{
namespace moresynths
{

static_assert(kSynthPartsInFile == kFirstPart && kSynthParts == MT_SYNTH_PARTS);
constexpr int kParts = kSynthParts - kFirstPart;
constexpr uint16_t kSize = kParts * sizeof(SynthPartSettings);
static_assert(sizeof(SynthPartsSettings::extra) == kSize && sizeof(kStart) / sizeof(kStart[0]) == kSynthParts);
static_assert(MT_COLD_HEAP == 1, "twelve parts don't fit the main heap");

int load(const Store& store, bool neverSaved)
{
    uint8_t version = 0;
    uint16_t length = 0;
    const uint8_t* data = store.find(kRecord, &version, &length);
    int found = 0;
    if (data != nullptr && version == kRecordVersion && length == kSize)
    {
        found = kParts;
    }
    else if (data != nullptr && version == kRecordVersionOne && length == sizeof(SynthPartSettings))
    {
        found = 1;
    }

    // A three-synth firmware may have given the first parts more voices since the record was written
    int voices = 0;
    for (int part = 0; part < kFirstPart; part++)
    {
        voices += mtProject.values.synthPart[part].voiceCount;
    }
    for (int i = 0; i < kParts; i++)
    {
        SynthPartSettings& mine = SynthPartsSettings::extra[i];
        if (i < found)
        {
            memcpy(&mine, data + i * sizeof(mine), sizeof(mine));
            mine.patchName[sizeof(mine.patchName) - 1] = 0;
        }
        else
        {
            newFileManager.getSynth()->initSynthPartSettings(kFirstPart + i, mine);
            mine.voiceCount = found == 0 && neverSaved ? kStart[kFirstPart + i].voices : 0;
        }
        mine.voiceCount = voicesLeft(mine.voiceCount, voices, kSynthMaxVoices, kSynthMaxPartVoices);
        voices += mine.voiceCount;
    }
    return kFirstPart + found;
}

bool storeIfEdited(Store& store)
{
    uint8_t version = 0;
    uint16_t length = 0;
    const uint8_t* data = store.find(kRecord, &version, &length);
    if (data != nullptr && version == kRecordVersion && length == kSize &&
        memcmp(data, SynthPartsSettings::extra, kSize) == 0)
    {
        return false;
    }
    return store.put(kRecord, kRecordVersion, SynthPartsSettings::extra, kSize);
}

} // namespace moresynths
} // namespace mods

#endif
