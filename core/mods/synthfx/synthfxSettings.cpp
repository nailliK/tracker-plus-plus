// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Synth FX's slot settings (synthfxMod.h): the file and knobs of each part's two slots, and the
// project record, with versions 1 (the built-in effects' ten settings) and 2 (no placement)
// converted, and WAVE's and PHASE's old patch effects. Main loop only. No heap; host tests build
// this file (core/mods/tests/test_synthfx.cpp).

#include "modsBuild.h"
#include "modsSdram.h"

#if MT_HAS_SYNTHFX

#include "synthfxMod.h"

#include <cstring>

#if !defined(MT_HOST_TEST)
#include "config.h"
#include <cr_section_macros.h>
#endif

namespace mods
{
namespace synthfx
{

MT_SDRAM(Slot) slots[kParts][kSlots]; // main loop only; init() clears the slots

namespace
{

bool loadedSince = false;

bool validPart(int part)
{
    return part >= 0 && part < kParts;
}

bool validSlot(int part, int slot)
{
    return validPart(part) && slot >= 0 && slot < kSlots;
}

float noKnob()
{
    uint32_t bits = 0x7FC00000u; // the one NaN a knob ever holds, so records compare by bytes
    float f;
    memcpy(&f, &bits, sizeof f);
    return f;
}

bool finite(float f)
{
    uint32_t bits;
    memcpy(&bits, &f, sizeof bits);
    return (bits & 0x7F800000u) != 0x7F800000u;
}

char lower(char c)
{
    return c >= 'A' && c <= 'Z' ? static_cast<char>(c - 'A' + 'a') : c;
}

bool sameFile(const char* a, const char* b)
{
    for (; *a != 0 && lower(*a) == lower(*b); a++, b++)
    {
    }
    return lower(*a) == lower(*b);
}

// A name in /SynthFX/: printable, no path, ending in .ptsfx, with room for its 0
bool goodFile(const char* file, size_t size)
{
    const void* end = memchr(file, 0, size);
    if (end == nullptr)
    {
        return false;
    }
    const size_t length = static_cast<size_t>(static_cast<const char*>(end) - file);
    static const char kSuffix[] = ".ptsfx";
    const size_t suffix = sizeof(kSuffix) - 1;
    if (length <= suffix || !sameFile(file + length - suffix, kSuffix))
    {
        return false;
    }
    for (size_t i = 0; i < length; i++)
    {
        const unsigned char c = static_cast<unsigned char>(file[i]);
        if (c < 0x20 || c > 0x7E || c == '/' || c == '\\' || c == ':')
        {
            return false;
        }
    }
    return true;
}

void empty(Slot& s)
{
    memset(s.file, 0, sizeof s.file);
    for (float& k : s.knobs)
    {
        k = noKnob();
    }
}

// A stepped setting's item, as the old effects picked it (fxDsp.h's list_pick); NaN gives 0
uint32_t pick(float v, uint32_t count)
{
    const float top = static_cast<float>(count - 1u);
    const float c = v >= 0.0f ? (v <= top ? v : top) : 0.0f;
    return static_cast<uint32_t>(c + 0.5f);
}

// A knob from an old setting: scaled, or the default if it isn't finite
float knobFrom(float v, float scale)
{
    return finite(v) ? v * scale : noKnob();
}

void setFile(Slot& s, const char* file)
{
    empty(s);
    const size_t length = strnlen(file, kFileSize - 1);
    memcpy(s.file, file, length);
}

// ---- version 1: the ten settings' steps, part by part ---------------------------------------

enum V1
{
    V1_EFFECT, V1_RATE, V1_DEPTH, V1_MIX, V1_FEEDBACK, V1_DIST, V1_GAIN, V1_TONE, V1_PLACEMENT, V1_LEVEL, V1_COUNT
};
constexpr uint8_t kV1Count[V1_COUNT] = { 4, 101, 101, 101, 191, 4, 101, 101, 2, 73 };
constexpr uint8_t kV1Init[V1_COUNT] = { 0, 50, 50, 50, 145, 0, 50, 50, 1, 60 };

// The default pack's knobs take the old steps' values exactly (synthfx-sdk/pack/pack.h): a
// percent knob is its step, Feedback its step - 95, Level its step - 60 in 0.5 dB.
void fromV1(const uint8_t* data, Slot (&out)[kParts][kSlots])
{
    for (int part = 0; part < kFileParts; part++)
    {
        uint8_t v[V1_COUNT];
        for (int k = 0; k < V1_COUNT; k++)
        {
            const uint8_t b = data[part * V1_COUNT + k];
            v[k] = b < kV1Count[k] ? b : kV1Init[k];
        }
        Slot& fx1 = out[part][0];
        Slot& fx2 = out[part][1];
        empty(fx1);
        empty(fx2);
        static const char* const kDists[] = { nullptr, kOverdrive, kDistortion, kBitCrusher };
        if (kDists[v[V1_DIST]] != nullptr)
        {
            setFile(fx1, kDists[v[V1_DIST]]);
            fx1.knobs[0] = static_cast<float>(v[V1_GAIN]);
            fx1.knobs[1] = static_cast<float>(v[V1_TONE]);
            fx1.knobs[2] = static_cast<float>(v[V1_LEVEL] - 60) / 2.0f;
        }
        if (v[V1_EFFECT] == 1)
        {
            setFile(fx2, kChorus);
            fx2.knobs[0] = static_cast<float>(v[V1_RATE]);
            fx2.knobs[1] = static_cast<float>(v[V1_DEPTH]);
            fx2.knobs[2] = static_cast<float>(v[V1_MIX]);
        }
        else if (v[V1_EFFECT] == 2 || v[V1_EFFECT] == 3)
        {
            setFile(fx2, v[V1_EFFECT] == 2 ? kFlanger : kPhaser);
            fx2.knobs[0] = static_cast<float>(v[V1_RATE]);
            fx2.knobs[1] = static_cast<float>(v[V1_DEPTH]);
            fx2.knobs[2] = static_cast<float>(static_cast<int>(v[V1_FEEDBACK]) - 95);
            fx2.knobs[3] = static_cast<float>(v[V1_MIX]);
        }
    }
}

// Where a slot is in the record: the first three parts' first, the others past the placements
size_t slotAt(int part, int slot)
{
    return part < kFileParts ? (part * kSlots + slot) * kSlotBytes
                             : kRecordSize + ((part - kFileParts) * kSlots + slot) * kSlotBytes;
}

// Version 2 is version 3 without the placements: every slot Post. parts: how many the record has
void fromV2(const uint8_t* data, Slot (&out)[kParts][kSlots], int parts)
{
    for (int part = 0; part < parts; part++)
    {
        for (int slot = 0; slot < kSlots; slot++)
        {
            const uint8_t* p = data + slotAt(part, slot);
            Slot& s = out[part][slot];
            empty(s);
            const char* file = reinterpret_cast<const char*>(p);
            if (!goodFile(file, kFileSize) || (slot == 1 && sameFile(file, out[part][0].file)))
            {
                continue; // a bad name, or the plugin FX1 has: an empty slot
            }
            setFile(s, file);
            for (size_t k = 0; k < kKnobs; k++)
            {
                float f;
                memcpy(&f, p + kFileSize + 4 * k, sizeof f);
                s.knobs[k] = finite(f) ? f : noKnob();
            }
        }
    }
}

// The record as slots: empty if the project has none or a damaged one
void stored(const Store& store, Slot (&out)[kParts][kSlots])
{
    for (auto& part : out)
    {
        for (Slot& s : part)
        {
            empty(s);
        }
    }
    uint8_t version = 0;
    uint16_t length = 0;
    const uint8_t* data = store.find(kRecord, &version, &length);
    if (data == nullptr)
    {
        return;
    }
    // version 3's placements are past version 2's bytes, and every slot is Post now
    if ((version == kRecordVersion && length == kRecordSize) ||
        (version == kRecordVersionV2 && length == kRecordSizeV2))
    {
        fromV2(data, out, kFileParts);
    }
    else if (kParts > kFileParts && version == kRecordVersionV4 && length > kRecordSize &&
             (length - kRecordSize) % kMorePartBytes == 0)
    {
        // a build with more parts wrote some past this one's (the twelve-synth build's 7 to 12): dropped
        const int held = kFileParts + static_cast<int>((length - kRecordSize) / kMorePartBytes);
        fromV2(data, out, held < kParts ? held : kParts);
    }
    else if (version == kRecordVersionV1 && length == kRecordSizeV1)
    {
        fromV1(data, out);
    }
}

void toBytes(const Slot (&in)[kParts][kSlots], uint8_t* bytes)
{
    for (int part = 0; part < kParts; part++)
    {
        for (int slot = 0; slot < kSlots; slot++)
        {
            uint8_t* p = bytes + slotAt(part, slot);
            const Slot& s = in[part][slot];
            memset(p, 0, kFileSize);
            memcpy(p, s.file, strnlen(s.file, kFileSize - 1));
            for (size_t k = 0; k < kKnobs; k++)
            {
                const float f = finite(s.knobs[k]) ? s.knobs[k] : noKnob();
                memcpy(p + kFileSize + 4 * k, &f, sizeof f);
            }
            if (part < kFileParts)
            {
                bytes[kRecordSizeV2 + part * kSlots + slot] = 0; // Post
            }
        }
    }
}

// Working space (main loop): two sets of slots and two records' bytes, not on the stack
MT_SDRAM(Slot) scratch[kParts][kSlots];
MT_SDRAM(uint8_t) nowBytes[kRecordSizeV4];
MT_SDRAM(uint8_t) beforeBytes[kRecordSizeV4];

} // namespace

void init()
{
    for (auto& part : slots)
    {
        for (Slot& s : part)
        {
            empty(s);
        }
    }
    loadedSince = false;
}

void load(const Store& store)
{
    stored(store, slots);
    loadedSince = true;
}

bool storeIfEdited(Store& store)
{
    toBytes(slots, nowBytes);
    stored(store, scratch);
    toBytes(scratch, beforeBytes);
    if (memcmp(nowBytes, beforeBytes, kRecordSizeV4) == 0)
    {
        return false;
    }
    int last = kFileParts - 1; // the last part with a plugin, or the third
    for (int part = kFileParts; part < kParts; part++)
    {
        for (const Slot& s : slots[part])
        {
            last = s.file[0] != 0 ? part : last;
        }
    }
    const size_t more = static_cast<size_t>(last + 1 - kFileParts) * kMorePartBytes;
    return store.put(kRecord,
                     more != 0 ? kRecordVersionV4 : kRecordVersion,
                     nowBytes,
                     static_cast<uint16_t>(kRecordSize + more));
}

bool takeLoaded()
{
    const bool was = loadedSince;
    loadedSince = false;
    return was;
}

void clearSlot(int part, int slot)
{
    if (validSlot(part, slot))
    {
        empty(slots[part][slot]);
    }
}

void setSlotFile(int part, int slot, const char* file)
{
    if (!validSlot(part, slot))
    {
        return;
    }
    if (file == nullptr || !goodFile(file, strnlen(file, kFileSize - 1) + 1))
    {
        empty(slots[part][slot]);
        return;
    }
    setFile(slots[part][slot], file);
}

bool oldPatchHasEffects(const float* fx)
{
    return fx != nullptr && (pick(fx[kOldEffect], 4) != 0 || pick(fx[kOldDist], 4) != 0);
}

// The old effects' ten settings into the part's slots, as version 1's steps are (fromV1), but
// from the patch's own values: the plugins snap each knob onto their steps when they are made.
void fromOldPatch(int part, const float* fx)
{
    if (!validPart(part) || fx == nullptr)
    {
        return;
    }
    Slot& fx1 = slots[part][0];
    Slot& fx2 = slots[part][1];
    empty(fx1);
    empty(fx2);
    static const char* const kDists[] = { nullptr, kOverdrive, kDistortion, kBitCrusher };
    const uint32_t dist = pick(fx[kOldDist], 4);
    if (kDists[dist] != nullptr)
    {
        setFile(fx1, kDists[dist]);
        fx1.knobs[0] = knobFrom(fx[kOldGain], 100.0f);
        fx1.knobs[1] = knobFrom(fx[kOldTone], 100.0f);
        fx1.knobs[2] = knobFrom(fx[kOldLevel], 1.0f); // its Placement, Pre or Post: on the part
    }
    const uint32_t effect = pick(fx[kOldEffect], 4);
    if (effect == 1)
    {
        setFile(fx2, kChorus);
        fx2.knobs[0] = knobFrom(fx[kOldRate], 100.0f);
        fx2.knobs[1] = knobFrom(fx[kOldDepth], 100.0f);
        fx2.knobs[2] = knobFrom(fx[kOldMix], 100.0f);
    }
    else if (effect == 2 || effect == 3)
    {
        setFile(fx2, effect == 2 ? kFlanger : kPhaser);
        fx2.knobs[0] = knobFrom(fx[kOldRate], 100.0f);
        fx2.knobs[1] = knobFrom(fx[kOldDepth], 100.0f);
        fx2.knobs[2] = knobFrom(fx[kOldFeedback], 100.0f);
        fx2.knobs[3] = knobFrom(fx[kOldMix], 100.0f);
    }
}

bool usedByOtherSlot(int part, int slot, const char* file)
{
    if (!validSlot(part, slot) || file == nullptr || file[0] == 0)
    {
        return false;
    }
    return sameFile(slots[part][1 - slot].file, file);
}

} // namespace synthfx
} // namespace mods

#endif // MT_HAS_SYNTHFX
