// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// PNEM QoL, after P-N-E-M's PNEM CE (see pnemqol.h): the state, the records and the rules, with no
// CE state, so the host tests reach all of it. The hooks in CE's screens are in pnemqolCe.cpp.

#include "pnemqol.h"

#if MT_HAS_PNEMQOL

#include "pnemqolMute.h"

#include <cstdio>
#include <cstring>

#ifdef MT_HOST_TEST
#define MT_PNEMQOL_ISR
#else
#include "config.h"
#define MT_PNEMQOL_ISR AUDIO_CORE_RAM
#endif

namespace mods
{
namespace pnemqol
{

uint8_t items[kItemCount];
int8_t synthSolo = -1;
Settings settings;

namespace mute
{
State state; // DTCM, zero at start-up: every part plays
} // namespace mute

namespace
{

constexpr size_t kSettingsSize = 1;
static_assert(sizeof(Settings) == kSettingsSize);

constexpr int kNoteMax = 127;

} // namespace

// ---- records ------------------------------------------------------------------------------------

void defaultItems(uint8_t* out)
{
    for (size_t i = 0; i < kItemCount; i++)
    {
        out[i] = 0;
    }
    out[kSynthMute] = 1; // acts only when you press a synth's button
}

void readItems(const Store& config, uint8_t* out)
{
    defaultItems(out);
    uint16_t length = 0;
    const uint8_t* data = config.find(kRecord, nullptr, &length);
    if (data == nullptr)
    {
        return;
    }
    // A newer build's record may be longer, an older one's shorter: the items both know.
    const size_t known = length < kItemCount ? length : static_cast<size_t>(kItemCount);
    for (size_t i = 0; i < known; i++)
    {
        if (data[i] <= 1)
        {
            out[i] = data[i];
        }
    }
}

bool writeItems(Store& config, const uint8_t* values)
{
    uint8_t current[kItemCount];
    uint16_t length = 0;
    const uint8_t* data = config.find(kRecord, nullptr, &length);
    if (data != nullptr && length == kItemCount && memcmp(data, values, kItemCount) == 0)
    {
        return true;
    }
    memcpy(current, values, kItemCount);
    return config.put(kRecord, kRecordVersion, current, kItemCount);
}

Settings readSettings(const Store& project)
{
    Settings s;
    uint16_t length = 0;
    const uint8_t* data = project.find(kRecord, nullptr, &length);
    if (data != nullptr && length == kSettingsSize && data[0] <= 1)
    {
        s.transpose = data[0];
    }
    return s;
}

void load(const Store& project)
{
    settings = readSettings(project);
}

bool storeIfEdited(Store& project)
{
    if (readSettings(project).transpose == settings.transpose)
    {
        return false;
    }
    Settings copy = settings;
    return project.put(kRecord, kRecordVersion, &copy, kSettingsSize);
}

// ---- the Pattern screen's rules -----------------------------------------------------------------

int softkeyTrack(uint8_t button, bool midiCursor, uint8_t firstVisible, bool eightView, uint8_t maxTracks, bool align)
{
    if (button >= 8)
    {
        return -1;
    }
    int track = 0;
    if (!align)
    {
        track = midiCursor ? button + 8 : button; // CE
    }
    else
    {
        const int columns = eightView ? 8 : 4;
        const int visible = columns < maxTracks ? columns : maxTracks;
        int first = firstVisible + visible - 8;
        if (first < 0)
        {
            first = 0;
        }
        track = first + button;
    }
    return track < maxTracks ? track : -1;
}

int wrapTrack(uint8_t at, bool right, uint8_t maxTracks)
{
    if (maxTracks < 2)
    {
        return -1;
    }
    if (right && at >= maxTracks - 1)
    {
        return 0;
    }
    if (!right && at == 0)
    {
        return maxTracks - 1;
    }
    return -1;
}

int nextColumn(uint8_t column, bool right, uint8_t visibleMask)
{
    for (int c = right ? column + 1 : column - 1; c >= 0 && c <= 3; c += right ? 1 : -1)
    {
        if (visibleMask & (1u << c))
        {
            return c;
        }
    }
    return -1;
}

int firstColumn(bool right, uint8_t visibleMask)
{
    for (int i = 0; i < 4; i++)
    {
        const int c = right ? i : 3 - i;
        if (visibleMask & (1u << c))
        {
            return c;
        }
    }
    return -1;
}

int16_t scaleStep(int16_t note, int16_t steps, uint16_t pitchClasses)
{
    pitchClasses &= 0x0FFF;
    if (pitchClasses == 0 || steps == 0 || note < 0 || note > kNoteMax)
    {
        return note;
    }
    const int dir = steps > 0 ? 1 : -1;
    int at = note;
    for (int i = 0; i != steps; i += dir)
    {
        int next = at + dir;
        while (next >= 0 && next <= kNoteMax && !(pitchClasses & (1u << (next % 12))))
        {
            next += dir;
        }
        if (next < 0 || next > kNoteMax)
        {
            break; // no further note of the scale: it stays at the last one
        }
        at = next;
    }
    return static_cast<int16_t>(at);
}

// ---- Synth Mute's rules -------------------------------------------------------------------------

void synthMutePressed(int part, bool shift, uint8_t* muted, int8_t* solo)
{
    if (part < 0 || part >= mute::kParts)
    {
        return;
    }
    if (shift)
    {
        const bool unsolo = *solo == part;
        for (int p = 0; p < mute::kParts; p++)
        {
            muted[p] = unsolo ? 0 : (p != part ? 1 : 0);
        }
        *solo = unsolo ? -1 : static_cast<int8_t>(part);
    }
    else
    {
        muted[part] = muted[part] != 0 ? 0 : 1;
        *solo = -1;
    }
}

namespace
{

// "Synth 2 (ACD)" -> "ACD"; anything else as it is.
void modelOf(const char* name, char* out, size_t outSize)
{
    const char* open = strchr(name, '(');
    const char* close = strrchr(name, ')');
    if (open != nullptr && close != nullptr && close > open)
    {
        const size_t n = static_cast<size_t>(close - open - 1);
        snprintf(out, outSize, "%.*s", static_cast<int>(n), open + 1);
    }
    else
    {
        snprintf(out, outSize, "%s", name);
    }
}

} // namespace

void synthHeader(const char* const* names, int part, char* out, size_t outSize)
{
    if (outSize == 0)
    {
        return;
    }
    out[0] = 0;
    if (part < 0 || part >= mute::kParts || names[part] == nullptr)
    {
        return;
    }
    char own[24];
    modelOf(names[part], own, sizeof(own));
    bool shared = false;
    for (int p = 0; p < mute::kParts && strcmp(own, "Off") != 0; p++)
    {
        char other[24];
        if (p != part && names[p] != nullptr)
        {
            modelOf(names[p], other, sizeof(other));
            shared = shared || strcmp(own, other) == 0;
        }
    }
    if (shared)
    {
        const size_t tail = part + 1 < 10 ? 3 : 4; // a space, the number and the 0
        snprintf(out, outSize, "%.*s %d", static_cast<int>(outSize > tail ? outSize - tail : 0), own, part + 1);
    }
    else
    {
        snprintf(out, outSize, "%s", own);
    }
}

// ---- the audio side -----------------------------------------------------------------------------

namespace mute
{

MT_PNEMQOL_ISR void ramp(float* const* buffers, int count, int frames, float from, float to)
{
    if (frames <= 0)
    {
        return;
    }
    const float step = (to - from) / static_cast<float>(frames);
    for (int b = 0; b < count; b++)
    {
        float* buffer = buffers[b];
        float g = from;
        for (int i = 0; i < frames - 1; i++)
        {
            g += step;
            buffer[i] *= g;
        }
        buffer[frames - 1] *= to;
    }
}

} // namespace mute

// ---- the switch ---------------------------------------------------------------------------------

bool on()
{
    return defaults[static_cast<size_t>(Mod::pnemqol)] != 0;
}

bool transposeInScale()
{
    return on() && settings.transpose != 0;
}

void reset()
{
    for (int p = 0; p < mute::kParts; p++)
    {
        mute::state.muted[p] = 0;
    }
    synthSolo = -1;
}

} // namespace pnemqol
} // namespace mods

#endif // MT_HAS_PNEMQOL
