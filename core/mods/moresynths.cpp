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
static_assert(MT_COLD_HEAP == 1, "the descriptions go to the cold heap (coldHeap.h)");
#if MT_SYNTH_PARTS > 3
constexpr int kParts = kSynthParts - kFirstPart;
constexpr uint16_t kSize = kParts * sizeof(SynthPartSettings);
static_assert(sizeof(SynthPartsSettings::extra) == kSize);
#endif

int load(const Store& store, bool neverSaved)
{
    // The parts hold to MY_TOTAL_VOICES from Synth 1 on: Synth::setVoiceCount asserts on more.
    int voices = 0;
    for (int part = 0; part < kFirstPart; part++)
    {
        SynthPartSettings& first = mtProject.values.synthPart[part];
        if (first.voiceCount >= 0 && first.voiceCount <= kSynthMaxPartVoices) // else CE's check inits the part
        {
            first.voiceCount = voicesLeft(first.voiceCount, voices, kSynthMaxVoices, kSynthMaxPartVoices);
            voices += first.voiceCount;
        }
    }
#if MT_SYNTH_PARTS > 3
    uint8_t version = 0;
    uint16_t length = 0;
    const uint8_t* data = store.find(kRecord, &version, &length);
    const int found = data != nullptr && version == kRecordVersion && length == kSize ? kParts : 0;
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
#else
    (void)store;
    (void)neverSaved;
    return kFirstPart;
#endif
}

bool storeIfEdited(Store& store)
{
#if MT_SYNTH_PARTS > 3
    uint8_t version = 0;
    uint16_t length = 0;
    const uint8_t* data = store.find(kRecord, &version, &length);
    if (data != nullptr && version == kRecordVersion && length == kSize &&
        memcmp(data, SynthPartsSettings::extra, kSize) == 0)
    {
        return false;
    }
    return store.put(kRecord, kRecordVersion, SynthPartsSettings::extra, kSize);
#else
    (void)store;
    return false;
#endif
}

} // namespace moresynths
} // namespace mods

#endif
