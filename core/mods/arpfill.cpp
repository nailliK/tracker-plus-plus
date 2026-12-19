// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Arp Fill's rules (arpfill.h): plain numbers, host-tested. Main loop only. No double, no heap.

#include "arpfill.h"

#if MT_HAS_ARPFILL

#include <cstdio>
#include <cstring>
#include <new>

// CE's tables: header-only constants, no CE types
#include "../source/mtChordDefs.h"
#include "../source/scales.h"

namespace mods
{
namespace arpfill
{

SettingsStore settingsStore;

namespace
{

constexpr uint8_t kMicro = 48; // microsteps a step

// Chord types stacked in the scale: offsets in the scale from the chord's degree
constexpr uint8_t kStack[kScaleTypes][kMaxNotes] = {
    { 0, 2, 4 },       // Triad
    { 0, 2, 4, 6 },    // 7th
    { 0, 2, 4, 6, 8 }, // 9th
    { 0, 2, 4, 5 },    // 6th
    {},                // was Sus2
    {},                // was Sus4
    { 0, 4 },          // Power
};
constexpr uint8_t kStackCount[kScaleTypes] = { 3, 4, 5, 4, 0, 0, 2 };
constexpr uint8_t kOldSus2 = 4;
constexpr uint8_t kOldSus4 = 5;
// The shapes' names, as CE's help gives them for the MIDI Chord FX's values (chordDefName has the numbers).
// 47A and 47B are by their usual names: CE's help calls them Maj7 and MajMaj7.
const char* const kTypeNames[kTypes] = {
    "Triad",   "7th",      "9th",  "6th",  "Sus2",   "Sus4",  "Power",                 // the scale's
    "Sus2",    "Sus2#5",   "Dim",  "Min",  "Maj",    "Aug",   "Sus4",     "Stack 4",   // 27 28 36 37 47 48 57 5A
    "Open4",   "Sus#4",    "Open5", "OpenSus2", "6sus2", "Sus2b7", "Sus2maj7", "Dim7", // 5C 67 7C 7E 279 27A 27B 369
    "m7b5",    "m(b6)",    "Min6", "Min7", "mMaj7",  "Maj6",  "Dom7",     "Maj7",      // 36A 378 379 37A 37B 479 47A 47B
    "Aug add6", "Aug7",    "AugMaj7", "7sus4", "Sus4maj7",                              // 489 48A 48B 57A 57B
    "Custom"
};

const char* const kOrderNames[kOrders + 1] = { "Same",     "Up",      "Down",     "Up-Down", "Down-Up",
                                               "Converge", "Diverge", "Random",   "Up-Dn-Up", "Dn-Up-Dn",
                                               "Skip",     "Lo pedal", "Hi pedal" };
// The Order list's rows: Up-Dn-Up and Dn-Up-Dn by the two they come from, Random last
constexpr uint8_t kOrderAtRow[kOrders] = { orderUp,       orderDown,     orderUpDown,   orderDownUp,
                                           orderUpDnUp,   orderDnUpDn,   orderConverge, orderDiverge,
                                           orderSkip,     orderLoPedal,  orderHiPedal,  orderRandom };

// Note lengths as a fraction of a whole note (16 steps): a / b
constexpr uint8_t kDivA[kDivisions] = { 1, 1, 3, 1, 1, 3, 1, 5, 1, 3, 1, 3, 1 };
constexpr uint8_t kDivB[kDivisions] = { 16, 12, 32, 8, 6, 16, 4, 16, 3, 8, 2, 4, 1 };
const char* const kDivNames[kDivisions] = { "1/16", "1/12", "3/32", "1/8", "1/6", "3/16", "1/4",
                                            "5/16", "1/3",  "3/8",  "1/2", "3/4", "1/1" };
const char* const kDivNoteNames[kDivisions] = { "1/16", "1/8T", "1/16D", "1/8", "1/4T", "1/8D", "1/4",
                                                "5/16", "1/2T", "1/4D",  "1/2", "1/2D", "1/1" };
const char* const kPerBarNames[kPerBar] = { "1/bar",  "2/bar",  "3/bar",  "4/bar",  "5/bar",  "6/bar",
                                            "7/bar",  "8/bar",  "9/bar",  "10/bar", "11/bar", "12/bar",
                                            "13/bar", "14/bar", "15/bar", "16/bar" };

// The ready-made progressions: degree, type, length in half bars
struct PresetChord
{
    uint8_t degree;
    uint8_t type;
    uint8_t halfBars;
};
struct Preset
{
    const char* name;
    uint8_t count;
    PresetChord chord[kMaxChords];
};
constexpr uint8_t kT = 0, k7 = 1, kMaj = 11, kDom7 = 29; // the scale's Triad and 7th; CE's Maj and Dom7, the same in any scale
// Degrees of whatever Scale is set. First those best known in a major key, then in a minor one; the last
// group is mostly from electronic music. Where each is from: docs/mt/ARPFILL_PLAN.md 5.5.
const Preset kPresets[kProgressions] = {
    { "1", 1, { { 1, kT, 2 } } },
    { "1-5-6-4", 4, { { 1, kT, 2 }, { 5, kT, 2 }, { 6, kT, 2 }, { 4, kT, 2 } } },
    { "1-6-4-5", 4, { { 1, kT, 2 }, { 6, kT, 2 }, { 4, kT, 2 }, { 5, kT, 2 } } },
    { "6-4-1-5", 4, { { 6, kT, 2 }, { 4, kT, 2 }, { 1, kT, 2 }, { 5, kT, 2 } } },
    { "1-4-5-4", 4, { { 1, kT, 2 }, { 4, kT, 2 }, { 5, kT, 2 }, { 4, kT, 2 } } },
    { "1-4-6-5", 4, { { 1, kT, 2 }, { 4, kT, 2 }, { 6, kT, 2 }, { 5, kT, 2 } } },
    { "1-4-5-1", 4, { { 1, kT, 2 }, { 4, kT, 2 }, { 5, kT, 2 }, { 1, kT, 2 } } },
    { "1-6-2-5", 4, { { 1, kT, 2 }, { 6, kT, 2 }, { 2, kT, 2 }, { 5, kT, 2 } } },
    { "2-5-1", 3, { { 2, k7, 2 }, { 5, k7, 2 }, { 1, k7, 4 } } },
    { "Canon",
      8,
      { { 1, kT, 1 }, { 5, kT, 1 }, { 6, kT, 1 }, { 3, kT, 1 }, { 4, kT, 1 }, { 1, kT, 1 }, { 4, kT, 1 },
        { 5, kT, 1 } } },
    { "Blues 12",
      7,
      { { 1, kDom7, 8 }, { 4, kDom7, 4 }, { 1, kDom7, 4 }, { 5, kDom7, 2 }, { 4, kDom7, 2 }, { 1, kDom7, 2 }, { 5, kDom7, 2 } } },
    { "1-6-3-7", 4, { { 1, kT, 2 }, { 6, kT, 2 }, { 3, kT, 2 }, { 7, kT, 2 } } },
    { "1-7-6-7", 4, { { 1, kT, 2 }, { 7, kT, 2 }, { 6, kT, 2 }, { 7, kT, 2 } } },
    { "1-7-6-5", 4, { { 1, kT, 2 }, { 7, kT, 2 }, { 6, kT, 2 }, { 5, kMaj, 2 } } },
    { "1-5-6-7", 4, { { 1, kT, 2 }, { 5, kT, 2 }, { 6, kT, 2 }, { 7, kT, 2 } } },
    { "1-5-4-7", 4, { { 1, kT, 2 }, { 5, kT, 2 }, { 4, kT, 2 }, { 7, kT, 2 } } },
    { "1-3-7-6", 4, { { 1, kT, 2 }, { 3, kT, 2 }, { 7, kT, 2 }, { 6, kT, 2 } } },
    { "6-7-1", 3, { { 6, kT, 2 }, { 7, kT, 2 }, { 1, kT, 4 } } },
    { "1-6-4", 3, { { 1, kT, 2 }, { 6, kT, 2 }, { 4, kT, 4 } } },
    { "6-1-7-5", 4, { { 6, kT, 2 }, { 1, k7, 2 }, { 7, kT, 2 }, { 5, kT, 2 } } },
    { "1-3-5-4", 4, { { 1, k7, 2 }, { 3, kT, 2 }, { 5, k7, 2 }, { 4, kMaj, 2 } } },
    { "1-5-4", 3, { { 1, k7, 2 }, { 5, k7, 2 }, { 4, k7, 4 } } },
    { "4-6-1", 3, { { 4, k7, 2 }, { 6, k7, 2 }, { 1, k7, 4 } } },
    { "6-5", 2, { { 6, k7, 4 }, { 5, k7, 4 } } },
};

// The ready-made rhythms: levels as text, x = 100, - = rest, _ = tie, digits 1-9 = 10-90 %
struct RhythmPreset
{
    const char* name;
    const char* steps;
};
const RhythmPreset kRhythmPresets[kRhythms] = {
    { "Straight", "x" },
    { "Accent 4", "x666" },
    { "Offbeat", "-x" },
    { "Gallop", "xx-x" },
    { "Skip", "x-xx" },
    { "Dotted", "x_x" },
    { "Tresillo", "x--x--x-" },
    { "Clave 3-2", "x--x--x---x-x---" },
    { "Clave 2-3", "--x-x---x--x--x-" },
    { "Pulse 3", "x--" },
    { "Euclid 5", "x-xx-xx-" },
    { "Euclid 7", "x--x-x-x--x-x-x-" },
};

uint16_t gcd(uint16_t a, uint16_t b)
{
    while (b != 0)
    {
        uint16_t t = a % b;
        a = b;
        b = t;
    }
    return a;
}

int8_t inRange(int16_t n)
{
    while (n > 127)
    {
        n -= 12;
    }
    while (n < 0)
    {
        n += 12;
    }
    return static_cast<int8_t>(n);
}

// xorshift32, as the model's
uint32_t nextRandom(uint32_t& x)
{
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    return x;
}

void sortUp(int16_t* v, uint8_t n)
{
    for (uint8_t i = 1; i < n; i++)
    {
        int16_t x = v[i];
        uint8_t j = i;
        while (j > 0 && v[j - 1] > x)
        {
            v[j] = v[j - 1];
            j--;
        }
        v[j] = x;
    }
}

// Low to high, none twice. Returns how many are left.
uint8_t tidy(int16_t* v, uint8_t n)
{
    sortUp(v, n);
    uint8_t kept = 0;
    for (uint8_t i = 0; i < n; i++)
    {
        if (kept == 0 || v[i] != v[kept - 1])
        {
            v[kept++] = v[i];
        }
    }
    return kept;
}

// The note a chord's degree stands on
int16_t degreeNote(uint8_t root, uint8_t scale, uint8_t degree)
{
    uint8_t steps[12];
    const uint8_t n = scaleSteps(scaleDef[scale <= MAX_SCALE ? scale : 0], steps);
    const uint8_t d = degree >= 1 ? degree - 1 : 0;
    return static_cast<int16_t>(root + steps[d % n] + 12 * (d / n));
}

uint8_t chordOrder(const Settings& s, const Chord& c)
{
    return c.order == 0 ? s.order : static_cast<uint8_t>(c.order - 1);
}

} // namespace

// ---- the rules ---------------------------------------------------------------------------------

uint8_t scaleSteps(uint16_t mask, uint8_t* out)
{
    if (mask == 0x0FFF)
    {
        mask = scaleDef[2]; // Chromatic stacks as Major
    }
    uint8_t n = 0;
    for (uint8_t i = 0; i < 12; i++)
    {
        if (mask >> i & 1)
        {
            out[n++] = i;
        }
    }
    if (n == 0)
    {
        out[n++] = 0;
    }
    return n;
}

uint8_t chordTones(uint8_t root, uint8_t scale, const Chord& chord, int16_t* out)
{
    uint8_t steps[12];
    uint8_t n = scaleSteps(scaleDef[scale <= MAX_SCALE ? scale : 0], steps);
    uint8_t count = 0;
    uint8_t degree = chord.degree >= 1 ? chord.degree - 1 : 0;
    if (chord.type < kScaleTypes)
    {
        for (uint8_t i = 0; i < kStackCount[chord.type]; i++)
        {
            uint8_t j = degree + kStack[chord.type][i];
            out[count++] = static_cast<int16_t>(root + steps[j % n] + 12 * (j / n));
        }
    }
    else if (chord.type >= kOwnType)
    {
        const int16_t base = degreeNote(root, scale, chord.degree);
        for (uint8_t i = 0; i < kMaxNotes && chord.own[i] != kNoOwn; i++)
        {
            out[count++] = static_cast<int16_t>(base + chord.own[i]);
        }
    }
    else
    {
        const int16_t base = degreeNote(root, scale, chord.degree);
        uint16_t shape = chordDef[chord.type - kScaleTypes + 1];
        for (uint8_t i = 0; i < 16 && count < kMaxNotes; i++)
        {
            if (shape >> i & 1)
            {
                out[count++] = static_cast<int16_t>(base + i);
            }
        }
    }
    if (count == 0) // clamp() leaves no such chord
    {
        out[count++] = degreeNote(root, scale, chord.degree);
    }
    const uint8_t asked = chord.inversion >= kNearRoot ? 0 : chord.inversion; // voiceAll() moves those
    uint8_t inv = asked < count ? asked : static_cast<uint8_t>(count - 1);
    for (uint8_t k = 0; k < inv; k++) // the lowest note goes up an octave
    {
        int16_t low = out[0];
        for (uint8_t i = 1; i < count; i++)
        {
            out[i - 1] = out[i];
        }
        out[count - 1] = static_cast<int16_t>(low + 12);
    }
    if (inv > 0) // as CE's MIDI Chord inversions: it ends on the chord's root
    {
        for (uint8_t i = 0; i < count; i++)
        {
            out[i] = static_cast<int16_t>(out[i] - 12);
        }
    }
    return tidy(out, count);
}

uint8_t cycle(const int16_t* tones, uint8_t count, uint8_t octaves, uint8_t order, int8_t* out)
{
    int16_t notes[24];
    uint8_t n = 0;
    for (uint8_t o = 0; o < octaves; o++)
    {
        for (uint8_t i = 0; i < count && n < 24; i++)
        {
            notes[n++] = static_cast<int16_t>(tones[i] + 12 * o);
        }
    }
    n = tidy(notes, n); // a chord wider than an octave meets itself an octave up
    uint8_t len = 0;
    switch (order)
    {
        case orderDown:
            for (uint8_t i = n; i-- > 0;)
            {
                out[len++] = inRange(notes[i]);
            }
            break;
        case orderUpDown:
            for (uint8_t i = 0; i < n; i++)
            {
                out[len++] = inRange(notes[i]);
            }
            if (n > 2)
            {
                for (uint8_t i = n - 2; i > 0; i--)
                {
                    out[len++] = inRange(notes[i]);
                }
            }
            break;
        case orderDownUp:
            for (uint8_t i = n; i-- > 0;)
            {
                out[len++] = inRange(notes[i]);
            }
            if (n > 2)
            {
                for (uint8_t i = 1; i + 1 < n; i++)
                {
                    out[len++] = inRange(notes[i]);
                }
            }
            break;
        case orderConverge:
        case orderDiverge:
        {
            int8_t tmp[24];
            int lo = 0, hi = n - 1;
            while (lo <= hi)
            {
                tmp[len++] = inRange(notes[lo]);
                if (lo != hi)
                {
                    tmp[len++] = inRange(notes[hi]);
                }
                lo++;
                hi--;
            }
            for (uint8_t i = 0; i < len; i++)
            {
                out[i] = order == orderConverge ? tmp[i] : tmp[len - 1 - i];
            }
            break;
        }
        case orderUpDnUp: // Up-Down from its middle note
        case orderDnUpDn: // Down-Up from its middle note
        {
            int8_t tmp[kMaxCycle];
            uint8_t whole = cycle(tones, count, octaves, order == orderUpDnUp ? orderUpDown : orderDownUp, tmp);
            const uint8_t from = order == orderUpDnUp ? n / 2 : static_cast<uint8_t>(n - 1 - n / 2);
            for (uint8_t i = 0; i < whole; i++)
            {
                out[len++] = tmp[(from + i) % whole];
            }
            break;
        }
        case orderSkip: // every other note going up, then the ones skipped
            for (uint8_t i = 0; i < n; i += 2)
            {
                out[len++] = inRange(notes[i]);
            }
            for (uint8_t i = 1; i < n; i += 2)
            {
                out[len++] = inRange(notes[i]);
            }
            break;
        case orderLoPedal: // the lowest note between each of the others
        case orderHiPedal: // the top note between each of the others
            if (n == 1)
            {
                out[len++] = inRange(notes[0]);
                break;
            }
            for (uint8_t i = 0; i + 1 < n; i++)
            {
                const bool lo = order == orderLoPedal;
                out[len++] = inRange(lo ? notes[0] : notes[i]);
                out[len++] = inRange(lo ? notes[i + 1] : notes[n - 1]);
            }
            break;
        default: // Up; Random picks from these
            for (uint8_t i = 0; i < n; i++)
            {
                out[len++] = inRange(notes[i]);
            }
            break;
    }
    return len;
}

namespace
{

// Whole octaves so the lowest note is nearest Root; exactly 6 semitones either way goes down
void nearRoot(int16_t* tones, uint8_t count, uint8_t root)
{
    const int16_t d = static_cast<int16_t>(tones[0] - root);
    // floor((d + 6) / 12), for negative d too
    const int16_t up = static_cast<int16_t>(d + 6 >= 0 ? (d + 6) / 12 : -((5 - d) / 12));
    for (uint8_t i = 0; i < count; i++)
    {
        tones[i] = static_cast<int16_t>(tones[i] - 12 * up);
    }
}

// The inversion and octave of a root position chord that move least from `before`: for each note, the distance to
// the nearest note before, added up. Its lowest note stays within an octave of Root. Ties: the lowest note
// nearest Root, then the lower one.
uint8_t smooth(int16_t* tones, uint8_t count, const int16_t* before, uint8_t beforeCount, uint8_t root)
{
    int16_t rotated[kMaxNotes];
    memcpy(rotated, tones, sizeof(int16_t) * count);
    int16_t best[kMaxNotes];
    uint8_t bestCount = 0;
    int32_t bestCost = 0, bestFar = 0, bestLow = 0;
    for (uint8_t r = 0; r < count; r++)
    {
        if (r > 0) // the lowest note goes up an octave
        {
            const int16_t low = rotated[0];
            for (uint8_t i = 1; i < count; i++)
            {
                rotated[i - 1] = rotated[i];
            }
            rotated[count - 1] = static_cast<int16_t>(low + 12);
        }
        for (int8_t k = -5; k <= 5; k++)
        {
            int16_t cand[kMaxNotes];
            for (uint8_t i = 0; i < count; i++)
            {
                cand[i] = static_cast<int16_t>(rotated[i] + 12 * k);
            }
            const uint8_t n = tidy(cand, count);
            const int32_t low = cand[0];
            if (low < root - 12 || low > root + 12)
            {
                continue;
            }
            int32_t cost = 0;
            for (uint8_t i = 0; i < n; i++)
            {
                int32_t nearest = 1000;
                for (uint8_t j = 0; j < beforeCount; j++)
                {
                    const int32_t d = cand[i] > before[j] ? cand[i] - before[j] : before[j] - cand[i];
                    nearest = d < nearest ? d : nearest;
                }
                cost += nearest;
            }
            const int32_t far = low > root ? low - root : root - low;
            if (bestCount == 0 || cost < bestCost || (cost == bestCost && (far < bestFar || (far == bestFar && low < bestLow))))
            {
                memcpy(best, cand, sizeof(int16_t) * n);
                bestCount = n;
                bestCost = cost;
                bestFar = far;
                bestLow = low;
            }
        }
    }
    if (bestCount == 0) // no octave in the window: only for a chord wider than two octaves, which none is
    {
        nearRoot(tones, count, root);
        return count;
    }
    memcpy(tones, best, sizeof(int16_t) * bestCount);
    return bestCount;
}

} // namespace

void voiceAll(const Settings& s, int16_t (*out)[kMaxNotes], uint8_t* count)
{
    const uint8_t chords = s.chordCount >= 1 && s.chordCount <= kMaxChords ? s.chordCount : 1;
    for (uint8_t i = 0; i < chords; i++)
    {
        const Chord& c = s.chord[i];
        count[i] = chordTones(s.root, s.scale, c, out[i]);
        if (c.type == kOwnType || c.inversion < kNearRoot)
        {
            continue;
        }
        if (c.inversion == kNearRoot || i == 0)
        {
            nearRoot(out[i], count[i], s.root);
        }
        else
        {
            count[i] = smooth(out[i], count[i], out[i - 1], count[i - 1], s.root);
        }
    }
}

uint8_t voicedTones(const Settings& s, uint8_t i, int16_t* out)
{
    int16_t all[kMaxChords][kMaxNotes];
    uint8_t count[kMaxChords] = {};
    voiceAll(s, all, count);
    const uint8_t at = i < kMaxChords ? i : 0;
    memcpy(out, all[at], sizeof(int16_t) * count[at]);
    return count[at];
}

uint32_t seedStart(uint16_t seed)
{
    if (seed <= 1)
    {
        return 1;
    }
    uint32_t x = seed * 0x9E3779B1u;
    x ^= x >> 16;
    return x ? x : 1;
}

Interval interval(uint8_t time, uint8_t barSteps)
{
    uint16_t num, den;
    if (time < kDivisions)
    {
        num = static_cast<uint16_t>(16 * kDivA[time]);
        den = kDivB[time];
    }
    else
    {
        num = barSteps ? barSteps : 16;
        den = static_cast<uint16_t>(time - kDivisions + 1);
    }
    uint16_t g = gcd(num, den);
    return { static_cast<uint16_t>(num / g), static_cast<uint16_t>(den / g) };
}

bool timeAvailable(uint8_t time, uint8_t barSteps)
{
    if (time < kDivisions)
    {
        return true;
    }
    return time < kTimes && time - kDivisions + 1 <= (barSteps ? barSteps : 16);
}

int8_t micromoveFor(uint8_t want)
{
    if (want == 0)
    {
        return -1;
    }
    if (want > kMicro - 1)
    {
        want = kMicro - 1;
    }
    for (int m = 0; m <= 100; m++)
    {
        if (1 + (m + 1) * 47 / 100 >= want)
        {
            return static_cast<int8_t>(m);
        }
    }
    return 100;
}

uint8_t gateFxFor(uint8_t want)
{
    if (want > kMicro - 1)
    {
        want = kMicro - 1;
    }
    for (int v = 0; v <= 100; v++)
    {
        if (v * 47 / 100 >= want)
        {
            return static_cast<uint8_t>(v);
        }
    }
    return 100;
}

bool fxWithOff(uint8_t type)
{
    // Off, CC/Macro a-e, Tempo, Swing, Delay Send, Panning, Reverb Send, Micro-tune, CC/Macro f
    constexpr uint8_t kSafe[] = { 1, 8, 9, 10, 11, 12, 15, 17, 30, 31, 32, 34, 37 };
    for (uint8_t t : kSafe)
    {
        if (t == type)
        {
            return true;
        }
    }
    return false;
}

bool hasFx(const Settings& s)
{
    for (uint8_t t : s.fx)
    {
        if (t != kFxNone)
        {
            return true;
        }
    }
    return false;
}

#ifdef MT_HOST_TEST
// Sequencer::getFxMin and getFxMax by FX number, for the host tests: the unit asks CE (arpfillCe.cpp), and
// test_arpfill.py checks this copy (in arpfill_model.py) against it. 13 is Break pattern.
bool fxRange(uint8_t type, uint8_t& min, uint8_t& max)
{
    constexpr uint8_t kMax[] = { 0, 0, 100, 53, 174, 100, 47, 100, 127, 127, 127, 127, 127, 0, 67, 200,
                                 255, 75, 100, 100, 100, 33, 100, 23, 28, 47, 1, 100, 100, 100, 100, 100,
                                 100, 28, 198, 28, 28, 127, 100, 16, 48, 255, 255, 255, 255, 100 };
    if (type == kFxNone || type >= sizeof(kMax) || type == 13)
    {
        return false;
    }
    min = type == 15 || type == 39 ? 4 : type == 17 ? 25 : 0; // Tempo, Bit depth, Swing
    max = kMax[type];
    return true;
}
#endif

uint8_t fill(const Settings& s, uint8_t length, uint8_t barSteps, Written* out)
{
    for (uint8_t i = 0; i < length; i++)
    {
        out[i] = Written{};
    }
    if (length == 0)
    {
        return 0;
    }
    // Times are in units of 1 / (100 den) of a step: an interval is 100 num of them, and a gate
    // of g % of it is g num.
    Interval iv = interval(s.time, barSteps);
    const int32_t unit = 100 * iv.den; // a step
    const int32_t step = 100 * iv.num; // the interval
    const int32_t end = length * unit;

    // The progression's chords, as spans in units
    uint8_t count = s.chordCount >= 1 && s.chordCount <= kMaxChords ? s.chordCount : 1;
    int32_t spanStart[kMaxChords];
    int32_t cycleLength = 0;
    for (uint8_t c = 0; c < count; c++)
    {
        spanStart[c] = cycleLength;
        cycleLength += (s.chord[c].steps ? s.chord[c].steps : 1) * unit;
    }

    struct Slot
    {
        int32_t t;
        uint8_t level;
        int8_t note;
        uint8_t instrument;
        uint8_t fx;
        uint8_t fxValue;
    };
    Slot slots[kMaxSteps];
    uint8_t slotCount = 0;
    uint32_t rnd = seedStart(s.seed);
    int32_t lastChordStart = -1;
    uint8_t idx = 0;
    int16_t last = -1000;
    const uint8_t repeat = s.repeat >= 1 && s.repeat <= kMaxRepeat ? s.repeat : 1;
    int8_t held = 0;       // Random with Repeat: the note picked for this group of repeats
    int16_t heldGroup = -1;
    int16_t voiced[kMaxChords][kMaxNotes];
    uint8_t voicedCount[kMaxChords] = {};
    voiceAll(s, voiced, voicedCount);
    uint8_t rhythmLength = s.rhythmLength >= 1 && s.rhythmLength <= kMaxRhythm ? s.rhythmLength : 1;
    for (int32_t t = 0; t < end && slotCount < kMaxSteps; t += step)
    {
        int32_t within = t % cycleLength;
        uint8_t c = 0;
        while (c + 1 < count && spanStart[c + 1] <= within)
        {
            c++;
        }
        int32_t chordStart = t - within + spanStart[c];
        if (chordStart != lastChordStart)
        {
            lastChordStart = chordStart;
            idx = 0;
            heldGroup = -1;
        }
        const Chord& ch = s.chord[c];
        int8_t seq[kMaxCycle];
        uint8_t order = chordOrder(s, ch);
        uint8_t len = cycle(voiced[c], voicedCount[c], s.octaves >= 1 && s.octaves <= 4 ? s.octaves : 1, order, seq);
        uint8_t first = static_cast<uint8_t>(ch.start % len);
        const uint8_t group = static_cast<uint8_t>(idx / repeat); // the order's note number
        int8_t note;
        if (order == orderRandom && repeat > 1 && group > 0 && group == heldGroup)
        {
            note = held; // the same pick, repeated. With Repeat 1 every slot picks, as 1.1's did
        }
        else if (order == orderRandom && group > 0)
        {
            int8_t choices[kMaxCycle];
            uint8_t n = 0;
            for (uint8_t i = 0; i < len; i++)
            {
                if (seq[i] != last)
                {
                    choices[n++] = seq[i];
                }
            }
            if (n == 0)
            {
                memcpy(choices, seq, len);
                n = len;
            }
            note = choices[nextRandom(rnd) % n];
            held = note;
            heldGroup = group;
        }
        else
        {
            note = seq[(first + group) % len];
        }
        uint8_t r = static_cast<uint8_t>(slotCount % rhythmLength);
        uint8_t level = s.level[r];
        slots[slotCount++] = { t, level, note, s.instrument[r], s.fx[r], s.fxValue[r] };
        if (level != kRest && level != kTie)
        {
            last = note;
        }
        if (s.rests == restsMute || (level != kRest && level != kTie))
        {
            idx++; // Move note: the next note that plays takes this one
        }
    }

    auto place = [&](int32_t t, int8_t& m) -> int32_t {
        if (s.place == placeSnap)
        {
            m = -1;
            return (t + unit / 2) / unit;
        }
        int32_t whole = t / unit;
        int32_t frac = t - whole * unit;
        int32_t want = (2 * frac * kMicro + unit) / (2 * unit); // half up
        m = micromoveFor(static_cast<uint8_t>(want));
        return whole;
    };

    uint8_t notes = 0;
    int32_t nextHit = -1;
    // Walk the hits in order; the next hit of each is the following one
    uint8_t hits[kMaxSteps];
    uint8_t hitCount = 0;
    for (uint8_t i = 0; i < slotCount; i++)
    {
        if (slots[i].level != kRest && slots[i].level != kTie)
        {
            hits[hitCount++] = i;
        }
    }
    for (uint8_t h = 0; h < hitCount; h++)
    {
        uint8_t i = hits[h];
        const Slot& sl = slots[i];
        uint8_t ties = 0;
        while (i + 1 + ties < slotCount && slots[i + 1 + ties].level == kTie)
        {
            ties++;
        }
        int8_t m;
        int32_t at = place(sl.t, m);
        if (at >= length) // Snap rounds a note in the region's last half step past its end: none
        {
            continue;
        }
        Written w;
        w.note = sl.note;
        w.micromove = m;
        if (s.velocity == 0)
        {
            w.volume = sl.level == 100 ? -1 : static_cast<int8_t>(sl.level);
        }
        else
        {
            w.volume = static_cast<int8_t>((s.velocity * sl.level + 50) / 100);
        }
        w.instrument = sl.instrument ? static_cast<int16_t>(sl.instrument - 1) : -1;
        w.fx = sl.fx;
        w.fxValue = sl.fxValue;
        // Micro-move and Volume as the step's FX are what CE plays, so their columns stay empty
        w.micromove = sl.fx == kFxMicromove ? -1 : w.micromove;
        w.volume = sl.fx == kFxVolume ? -1 : w.volume;
        out[at] = w;
        notes++;
        nextHit = h + 1 < hitCount ? slots[hits[h + 1]].t : -1;
        if (s.gate == kHold || sl.fx == kFxGate) // the step's own Gate Length ends it
        {
            continue;
        }
        int32_t noteEnd = sl.t + static_cast<int32_t>(s.gate) * iv.num * (1 + ties);
        if (nextHit >= 0 && noteEnd >= nextHit)
        {
            continue;
        }
        if (noteEnd - sl.t < unit)
        {
            int32_t want = (2 * (noteEnd - sl.t) * kMicro + unit) / (2 * unit);
            out[at].gate = static_cast<int8_t>(gateFxFor(static_cast<uint8_t>(want > 47 ? 47 : want)));
            continue;
        }
        int8_t offM;
        int32_t offAt = place(noteEnd, offM);
        if (offAt >= length || out[offAt].note != kNoteEmpty)
        {
            continue;
        }
        if (nextHit >= 0)
        {
            int8_t ignored;
            if (place(nextHit, ignored) == offAt)
            {
                continue;
            }
        }
        out[offAt].note = kNoteOff;
        out[offAt].micromove = offM;
    }
    // A rest's or a tie's FX, on its step: alone there, or with the OFF of the note before
    for (uint8_t i = 0; i < slotCount; i++)
    {
        const Slot& sl = slots[i];
        if (sl.fx == kFxNone || (sl.level != kRest && sl.level != kTie))
        {
            continue;
        }
        int8_t ignored;
        int32_t at = place(sl.t, ignored);
        if (at >= length || out[at].note >= 0 || (out[at].note == kNoteOff && !fxWithOff(sl.fx)))
        {
            continue;
        }
        out[at].fx = sl.fx;
        out[at].fxValue = sl.fxValue;
        out[at].instrument = sl.instrument ? static_cast<int16_t>(sl.instrument - 1) : -1;
    }
    return notes;
}

// ---- the ready-made progressions and rhythms ---------------------------------------------------

void loadProgression(Settings& s, uint8_t n, uint8_t barSteps)
{
    if (n < 1 || n > kProgressions)
    {
        return;
    }
    const Preset& p = kPresets[n - 1];
    uint8_t bar = barSteps ? barSteps : 16;
    s.chordCount = p.count;
    for (uint8_t i = 0; i < kMaxChords; i++)
    {
        Chord c;
        if (i < p.count)
        {
            c.degree = p.chord[i].degree;
            c.type = p.chord[i].type;
            uint16_t steps = static_cast<uint16_t>(bar * p.chord[i].halfBars / 2);
            c.steps = static_cast<uint8_t>(steps < 1 ? 1 : steps > kMaxSteps ? kMaxSteps : steps);
            c.inversion = s.inversionAll; // Edit Chord's All
        }
        else
        {
            c.steps = bar;
        }
        s.chord[i] = c;
    }
    s.chords = n;
}

const char* progressionName(uint8_t n)
{
    return n >= 1 && n <= kProgressions ? kPresets[n - 1].name : "Custom";
}

void loadRhythm(Settings& s, uint8_t n)
{
    if (n < 1 || n > kRhythms)
    {
        return;
    }
    const char* text = kRhythmPresets[n - 1].steps;
    uint8_t len = 0;
    for (; text[len] != 0 && len < kMaxRhythm; len++)
    {
        char ch = text[len];
        s.level[len] = ch == 'x' ? 100 : ch == '-' ? kRest : ch == '_' ? kTie : static_cast<uint8_t>((ch - '0') * 10);
    }
    s.rhythmLength = len;
    memset(s.instrument, 0, sizeof(s.instrument));
    memset(s.fx, 0, sizeof(s.fx));
    memset(s.fxValue, 0, sizeof(s.fxValue));
    s.rhythm = n;
}

const char* rhythmName(uint8_t n)
{
    return n >= 1 && n <= kRhythms ? kRhythmPresets[n - 1].name : "Custom";
}

const char* timeName(uint8_t time, bool noteNames)
{
    if (time < kDivisions)
    {
        return noteNames ? kDivNoteNames[time] : kDivNames[time];
    }
    return time < kTimes ? kPerBarNames[time - kDivisions] : "";
}

const char* orderName(uint8_t order)
{
    return order <= kOrders ? kOrderNames[order] : "";
}

const char* typeName(uint8_t type)
{
    return type < kTypes ? kTypeNames[type] : "";
}

uint8_t typeAt(uint8_t row)
{
    if (row == 0 || row >= kTypeRows)
    {
        return kOwnType;
    }
    const uint8_t type = row - 1; // Triad, 7th, 9th, 6th, then past the two that are gone
    return type < kOldSus2 ? type : static_cast<uint8_t>(type + 2);
}

uint8_t typeRow(uint8_t type)
{
    if (type >= kOwnType)
    {
        return 0;
    }
    return static_cast<uint8_t>(type < kOldSus2 ? type + 1 : type - 1);
}

uint8_t orderAt(uint8_t row)
{
    return row < kOrders ? kOrderAtRow[row] : static_cast<uint8_t>(orderUp);
}

uint8_t orderRow(uint8_t order)
{
    for (uint8_t row = 0; row < kOrders; row++)
    {
        if (kOrderAtRow[row] == order)
        {
            return row;
        }
    }
    return 0;
}

void setInversionAll(Settings& s, uint8_t inversion)
{
    s.inversionAll = inversion;
    for (Chord& c : s.chord)
    {
        if (c.type != kOwnType)
        {
            c.inversion = inversion;
        }
    }
}

// ---- edits -------------------------------------------------------------------------------------

bool addChord(Settings& s, uint8_t i)
{
    if (s.chordCount >= kMaxChords || i >= s.chordCount)
    {
        return false;
    }
    for (uint8_t k = s.chordCount; k > i + 1; k--)
    {
        s.chord[k] = s.chord[k - 1];
    }
    s.chord[i + 1] = s.chord[i];
    s.chordCount++;
    s.chords = kCustom;
    return true;
}

bool deleteChord(Settings& s, uint8_t i)
{
    if (s.chordCount <= 1 || i >= s.chordCount)
    {
        return false;
    }
    for (uint8_t k = i; k + 1 < s.chordCount; k++)
    {
        s.chord[k] = s.chord[k + 1];
    }
    s.chordCount--;
    s.chord[s.chordCount] = Chord{};
    s.chords = kCustom;
    return true;
}

namespace
{

// The chord's notes as it plays them now become its own, and it stands in Root inversion on them.
void takeNotes(const Settings& s, Chord& c, const int16_t* notes, uint8_t count)
{
    const int16_t base = degreeNote(s.root, s.scale, c.degree);
    for (uint8_t i = 0; i < kMaxNotes; i++)
    {
        int16_t from = i < count ? static_cast<int16_t>(notes[i] - base) : static_cast<int16_t>(kNoOwn);
        while (i < count && (from < -127 || from > 127)) // a Root at the very top, and a note at the bottom
        {
            from = static_cast<int16_t>(from + (from < 0 ? 12 : -12));
        }
        c.own[i] = static_cast<int8_t>(from);
    }
    c.type = kOwnType;
    c.inversion = 0;
}

} // namespace

void setType(Settings& s, uint8_t i, uint8_t type)
{
    if (i >= s.chordCount || type >= kTypes)
    {
        return;
    }
    Chord& c = s.chord[i];
    if (type != kOwnType || c.type == kOwnType)
    {
        c.type = type;
        return;
    }
    if (c.own[0] != kNoOwn)
    {
        c.type = kOwnType;
        c.inversion = 0;
        return;
    }
    int16_t notes[kMaxNotes];
    takeNotes(s, c, notes, voicedTones(s, i, notes)); // where it was heard, voiced
}

bool toggleNote(Settings& s, uint8_t i, int16_t note)
{
    if (i >= s.chordCount)
    {
        return false;
    }
    Chord& c = s.chord[i];
    int16_t notes[kMaxNotes + 1];
    uint8_t count = voicedTones(s, i, notes); // the notes the pads light, voiced
    uint8_t at = 0;
    while (at < count && notes[at] != note)
    {
        at++;
    }
    if (at < count)
    {
        if (count == 1)
        {
            return false;
        }
        count--;
        for (uint8_t k = at; k < count; k++)
        {
            notes[k] = notes[k + 1];
        }
    }
    else
    {
        if (count >= kMaxNotes)
        {
            return false;
        }
        notes[count++] = note;
        sortUp(notes, count);
    }
    takeNotes(s, c, notes, count);
    s.chords = kCustom;
    return true;
}

void clamp(Settings& s)
{
    if (s.root > 127)
    {
        s.root = 48;
    }
    if (s.scale > MAX_SCALE)
    {
        s.scale = 1;
    }
    if (s.octaves < 1 || s.octaves > 4)
    {
        s.octaves = 1;
    }
    if (s.order >= kOrders)
    {
        s.order = orderUp;
    }
    if (s.time >= kTimes)
    {
        s.time = 0;
    }
    if (s.gate != kHold && (s.gate < 5 || s.gate > 100 || s.gate % 5 != 0))
    {
        s.gate = 50;
    }
    if (s.velocity > 100)
    {
        s.velocity = 0;
    }
    if (s.chords > kSavedProgression)
    {
        s.chords = kCustom;
    }
    if (s.rhythm > kSavedRhythm)
    {
        s.rhythm = kCustom;
    }
    if (s.place > placeSnap)
    {
        s.place = placeExact;
    }
    if (s.page >= 7)
    {
        s.page = 0;
    }
    if (s.seed == 0)
    {
        s.seed = 1;
    }
    if (s.inversionAll > kSmooth || (s.inversionAll > 3 && s.inversionAll < kNearRoot))
    {
        s.inversionAll = 0;
    }
    if (s.repeat < 1 || s.repeat > kMaxRepeat)
    {
        s.repeat = 1;
    }
    if (s.barLength > kMaxBarLength)
    {
        s.barLength = 0;
    }
    if (s.rests > restsMove)
    {
        s.rests = restsMute;
    }
    if (s.chordCount < 1 || s.chordCount > kMaxChords)
    {
        s.chordCount = 1;
    }
    for (Chord& c : s.chord)
    {
        // One past the scale's notes stays: it plays from the next octave (chordTones), and turning Scale
        // past a short scale and back must not change the progression
        if (c.degree < 1 || c.degree > 12)
        {
            c.degree = 1;
        }
        if (c.type == kOldSus2)
        {
            c.type = kScaleTypes; // CE's 27
        }
        else if (c.type == kOldSus4)
        {
            c.type = kScaleTypes + 6; // CE's 57
        }
        int16_t own[kMaxNotes];
        uint8_t count = 0;
        for (int8_t n : c.own)
        {
            if (n != kNoOwn)
            {
                own[count++] = n;
            }
        }
        count = tidy(own, count);
        for (uint8_t i = 0; i < kMaxNotes; i++)
        {
            c.own[i] = i < count ? static_cast<int8_t>(own[i]) : kNoOwn;
        }
        if (c.type >= kTypes || (c.type == kOwnType && count == 0))
        {
            c.type = 0;
        }
        if (c.inversion > kSmooth || (c.inversion > 5 && c.type == kOwnType))
        {
            c.inversion = 0; // and a chord of the user's own notes isn't voiced
        }
        if (c.steps < 1 || c.steps > kMaxSteps)
        {
            c.steps = 16;
        }
        if (c.order > kOrders)
        {
            c.order = 0;
        }
        if (c.start >= kMaxCycle)
        {
            c.start = 0;
        }
    }
    if (s.rhythmLength < 1 || s.rhythmLength > kMaxRhythm)
    {
        s.rhythmLength = 1;
    }
    for (uint8_t& l : s.level)
    {
        if (l != kRest && l != kTie && (l < 10 || l > 100 || l % 10 != 0))
        {
            l = 100;
        }
    }
    for (uint8_t& i : s.instrument)
    {
        if (i > 128)
        {
            i = 0;
        }
    }
    for (uint8_t i = 0; i < kMaxRhythm; i++)
    {
        uint8_t min = 0;
        uint8_t max = 0;
        if (s.fx[i] == kFxNone || !fxRange(s.fx[i], min, max))
        {
            s.fx[i] = kFxNone;
            s.fxValue[i] = 0;
            continue;
        }
        s.fxValue[i] = s.fxValue[i] < min ? min : s.fxValue[i] > max ? max : s.fxValue[i];
    }
    s.chordsName[kNameSize - 1] = 0;
    s.rhythmName[kNameSize - 1] = 0;
    if (s.chords == kSavedProgression && s.chordsName[0] == 0)
    {
        s.chords = kCustom;
    }
    if (s.rhythm == kSavedRhythm && s.rhythmName[0] == 0)
    {
        s.rhythm = kCustom;
    }
}

// ---- the record and the library files ----------------------------------------------------------

namespace
{

constexpr char kChordsMagic[] = "AFC1";
constexpr char kRhythmMagic[] = "AFR1";
constexpr uint8_t kFileVersion = 1;
constexpr uint8_t kChordsFileVersion = 2; // with own notes
constexpr uint8_t kRhythmFileVersion = 2; // with FX

uint8_t* putChords(const Settings& s, uint8_t* p)
{
    *p++ = s.chordCount;
    for (const Chord& c : s.chord)
    {
        *p++ = c.degree;
        *p++ = c.type;
        *p++ = c.inversion;
        *p++ = c.steps;
        *p++ = c.order;
        *p++ = c.start;
    }
    return p;
}

const uint8_t* getChords(Settings& s, const uint8_t* p)
{
    s.chordCount = *p++;
    for (Chord& c : s.chord)
    {
        c.degree = *p++;
        c.type = *p++;
        c.inversion = *p++;
        c.steps = *p++;
        c.order = *p++;
        c.start = *p++;
    }
    return p;
}

// The chords' own notes, after everything an older record or file has
uint8_t* putOwn(const Settings& s, uint8_t* p)
{
    for (const Chord& c : s.chord)
    {
        memcpy(p, c.own, kMaxNotes);
        p += kMaxNotes;
    }
    return p;
}

void getOwn(Settings& s, const uint8_t* p)
{
    for (Chord& c : s.chord)
    {
        memcpy(c.own, p, kMaxNotes);
        p += kMaxNotes;
    }
}

uint8_t* putRhythm(const Settings& s, uint8_t* p)
{
    *p++ = s.rhythmLength;
    memcpy(p, s.level, kMaxRhythm);
    p += kMaxRhythm;
    memcpy(p, s.instrument, kMaxRhythm);
    return p + kMaxRhythm;
}

const uint8_t* getRhythm(Settings& s, const uint8_t* p)
{
    s.rhythmLength = *p++;
    memcpy(s.level, p, kMaxRhythm);
    p += kMaxRhythm;
    memcpy(s.instrument, p, kMaxRhythm);
    return p + kMaxRhythm;
}

// The steps' FX, after everything an older record or file has
uint8_t* putFx(const Settings& s, uint8_t* p)
{
    memcpy(p, s.fx, kMaxRhythm);
    p += kMaxRhythm;
    memcpy(p, s.fxValue, kMaxRhythm);
    return p + kMaxRhythm;
}

void getFx(Settings& s, const uint8_t* p)
{
    memcpy(s.fx, p, kMaxRhythm);
    memcpy(s.fxValue, p + kMaxRhythm, kMaxRhythm);
}

// The record's number for a saved progression, so the ready-made list can grow at its end
constexpr uint8_t kSavedInRecord = 0xFF;

// Records without chords' own notes have the first list's numbers: Custom, 13 ready-made, then saved
uint8_t oldProgression(uint8_t n)
{
    constexpr uint8_t kNow[] = { 0, 1, 2, 3, 4, 5, 6, 9, 8, 12, 7, 13, 10, 11, kSavedProgression };
    return n < sizeof(kNow) ? kNow[n] : kCustom;
}

} // namespace

size_t encode(const Settings& s, uint8_t* out)
{
    uint8_t* p = out;
    *p++ = s.root;
    *p++ = s.scale;
    *p++ = s.chords == kSavedProgression ? kSavedInRecord : s.chords;
    *p++ = s.octaves;
    *p++ = s.order;
    *p++ = s.time;
    *p++ = s.gate;
    *p++ = s.velocity;
    *p++ = s.rhythm;
    *p++ = s.place;
    *p++ = s.page;
    *p++ = static_cast<uint8_t>(s.seed & 0xFF);
    *p++ = static_cast<uint8_t>(s.seed >> 8);
    *p++ = s.barLength;
    p = putChords(s, p);
    p = putRhythm(s, p);
    memcpy(p, s.chordsName, kNameSize - 1);
    p += kNameSize - 1;
    memcpy(p, s.rhythmName, kNameSize - 1);
    p += kNameSize - 1;
    *p++ = s.rests;
    p = putOwn(s, p);
    const bool newer = s.inversionAll != 0 || s.repeat != 1;
    if (hasFx(s) || newer)
    {
        p = putFx(s, p);
    }
    if (newer)
    {
        *p++ = s.inversionAll;
        *p++ = s.repeat;
    }
    return static_cast<size_t>(p - out);
}

bool decode(const uint8_t* data, size_t length, Settings& s)
{
    if (data == nullptr || (length != kRecordSize && length != kRecordSizeV5 && length != kRecordSizeV4 &&
                            length != kRecordSizeV3 && length != kRecordSizeV2 && length != kRecordSizeV1))
    {
        return false;
    }
    Settings d;
    const uint8_t* p = data;
    d.root = *p++;
    d.scale = *p++;
    d.chords = *p++;
    d.octaves = *p++;
    d.order = *p++;
    d.time = *p++;
    d.gate = *p++;
    d.velocity = *p++;
    d.rhythm = *p++;
    d.place = *p++;
    d.page = *p++;
    d.seed = static_cast<uint16_t>(p[0] | p[1] << 8);
    p += 2;
    d.barLength = *p++;
    p = getChords(d, p);
    p = getRhythm(d, p);
    const size_t nameLength = length >= kRecordSizeV3 ? kNameSize - 1 : kOldNameLength;
    memcpy(d.chordsName, p, nameLength); // d's names are all zeros, so a name that fills its place ends
    p += nameLength;
    memcpy(d.rhythmName, p, nameLength);
    p += nameLength;
    d.rests = length != kRecordSizeV1 ? *p : static_cast<uint8_t>(restsMute); // a record from before Rests and ties: Mute note
    if (length >= kRecordSizeV4)
    {
        getOwn(d, p + 1);
        if (length >= kRecordSizeV5)
        {
            getFx(d, data + kRecordSizeV4);
        }
        if (length == kRecordSize)
        {
            d.inversionAll = data[kRecordSizeV5];
            d.repeat = data[kRecordSizeV5 + 1];
        }
        if (d.chords >= kSavedProgression)
        {
            d.chords = d.chords == kSavedInRecord ? kSavedProgression : kCustom;
        }
    }
    else
    {
        d.chords = oldProgression(d.chords);
    }
    clamp(d);
    s = d;
    return true;
}

size_t encodeChords(const Settings& s, uint8_t* out)
{
    memcpy(out, kChordsMagic, 4);
    out[4] = kChordsFileVersion;
    out[5] = 0;
    return static_cast<size_t>(putOwn(s, putChords(s, out + 6)) - out);
}

bool decodeChords(const uint8_t* data, size_t length, Settings& s)
{
    if (data == nullptr || (length != kChordsFileSize && length != kChordsFileSizeV1) ||
        memcmp(data, kChordsMagic, 4) != 0 ||
        data[4] != (length == kChordsFileSize ? kChordsFileVersion : kFileVersion))
    {
        return false;
    }
    Settings d = s;
    for (Chord& c : d.chord)
    {
        c = Chord{};
    }
    const uint8_t* p = getChords(d, data + 6);
    if (length == kChordsFileSize)
    {
        getOwn(d, p);
    }
    clamp(d);
    bool voiced = false;
    for (const Chord& c : d.chord)
    {
        voiced = voiced || c.inversion >= kNearRoot;
    }
    for (uint8_t i = 0; i < kMaxChords; i++)
    {
        Chord& c = d.chord[i];
        if (!voiced && i < d.chordCount && c.inversion == 0 && c.type != kOwnType)
        {
            c.inversion = s.inversionAll; // a progression from before voicing: its Root chords follow All
        }
        s.chord[i] = c;
    }
    s.chordCount = d.chordCount;
    return true;
}

size_t encodeRhythm(const Settings& s, uint8_t* out)
{
    memcpy(out, kRhythmMagic, 4);
    const bool fx = hasFx(s);
    out[4] = fx ? kRhythmFileVersion : kFileVersion;
    out[5] = 0;
    uint8_t* p = putRhythm(s, out + 6);
    if (fx)
    {
        p = putFx(s, p);
    }
    return static_cast<size_t>(p - out);
}

bool decodeRhythm(const uint8_t* data, size_t length, Settings& s)
{
    if (data == nullptr || (length != kRhythmFileSize && length != kRhythmFileSizeV1) ||
        memcmp(data, kRhythmMagic, 4) != 0 ||
        data[4] != (length == kRhythmFileSize ? kRhythmFileVersion : kFileVersion))
    {
        return false;
    }
    Settings d = s;
    memset(d.fx, 0, sizeof(d.fx));
    memset(d.fxValue, 0, sizeof(d.fxValue));
    const uint8_t* p = getRhythm(d, data + 6);
    if (length == kRhythmFileSize)
    {
        getFx(d, p);
    }
    clamp(d);
    s.rhythmLength = d.rhythmLength;
    memcpy(s.level, d.level, kMaxRhythm);
    memcpy(s.instrument, d.instrument, kMaxRhythm);
    memcpy(s.fx, d.fx, kMaxRhythm);
    memcpy(s.fxValue, d.fxValue, kMaxRhythm);
    return true;
}

bool validName(const char* name)
{
    if (name == nullptr)
    {
        return false;
    }
    bool blank = true;
    size_t n = 0;
    for (; name[n] != 0; n++)
    {
        char c = name[n];
        bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == ' ' ||
                  c == '-' || c == '+' || c == '@' || c == '.' || c == '_';
        if (!ok || n >= kNameSize - 1)
        {
            return false;
        }
        blank = blank && c == ' ';
    }
    return !blank;
}

// ---- the Chords page's numerals ----------------------------------------------------------------

void degreeName(uint8_t root, uint8_t scale, const Chord& chord, char* out, size_t size)
{
    static const char* const kNumerals[12] = { "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII" };
    static const char* const kSuffix[kScaleTypes] = { "", "7", "9", "6", "", "", "5" };
    if (out == nullptr || size == 0)
    {
        return;
    }
    if (chord.type == kOwnType)
    {
        snprintf(out, size, "%s", kTypeNames[kOwnType]);
        return;
    }
    Chord triad;
    triad.degree = chord.degree;
    int16_t tones[kMaxNotes];
    const uint8_t n = chordTones(root, scale, triad, tones);
    int third = n > 1 ? tones[1] - tones[0] : 4;
    int fifth = n > 2 ? tones[2] - tones[0] : 7;
    if (chord.type >= kScaleTypes)
    {
        // one of CE's shapes: its own third and fifth. One without a third, such as Sus4, keeps the scale's
        triad.type = chord.type;
        const uint8_t count = chordTones(root, scale, triad, tones);
        bool has[12] = {};
        for (uint8_t i = 0; i < count; i++)
        {
            has[(tones[i] - tones[0]) % 12] = true;
        }
        if (has[3] || has[4])
        {
            third = has[4] ? 4 : 3;
            fifth = has[7] ? 7 : has[6] && third == 3 ? 6 : has[8] && third == 4 ? 8 : 7;
        }
    }
    const uint8_t d = chord.degree >= 1 && chord.degree <= 12 ? chord.degree : 1;
    char name[8];
    snprintf(name, sizeof(name), "%s", kNumerals[d - 1]);
    const char* mark = "";
    if (third == 3)
    {
        for (char* c = name; *c; c++)
        {
            *c = static_cast<char>(*c - 'A' + 'a');
        }
        mark = fifth == 6 ? "o" : "";
    }
    else if (fifth == 8)
    {
        mark = "+";
    }
    snprintf(out, size, "%s%s%s", name, mark, chord.type < kScaleTypes ? kSuffix[chord.type] : "");
}

// ---- the unit's settings ------------------------------------------------------------------------

uint8_t timeNames = 0;

const char* const kTimeNamesTexts[2] = { "Fractions", "Triplet, dotted" };

const char* const kRestsTexts[2] = { "Mute note", "Move note" };

const char* const kPlaceTexts[2] = { "Exact", "Snap" };

const char* const kBarLengthTexts[kMaxBarLength + 1] = {
    "Metronome", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16",
    "17", "18", "19", "20", "21", "22", "23", "24", "25", "26", "27", "28", "29", "30", "31", "32",
    "33", "34", "35", "36", "37", "38", "39", "40", "41", "42", "43", "44", "45", "46", "47", "48",
    "49", "50", "51", "52", "53", "54", "55", "56", "57", "58", "59", "60", "61", "62", "63", "64"
};

uint8_t readTimeNames(const Store& config)
{
    uint16_t length = 0;
    uint8_t version = 0;
    const uint8_t* data = config.find(kRecord, &version, &length);
    if (data == nullptr || version != kRecordVersion || length != 1 || data[0] > 1)
    {
        return 0;
    }
    return data[0];
}

bool writeTimeNames(Store& config, uint8_t value)
{
    const uint8_t v = value ? 1 : 0;
    return config.put(kRecord, kRecordVersion, &v, 1);
}

// ---- the project's settings --------------------------------------------------------------------

namespace
{
uint8_t projectRoot = 48;
uint8_t projectScale = 1;
} // namespace

void setProjectKey(uint8_t root, uint8_t scale)
{
    projectRoot = static_cast<uint8_t>(48 + root % 12);
    projectScale = scale <= MAX_SCALE ? scale : 1;
}

namespace
{
// What the project holds: its record, or the defaults with the project's key.
Settings readSettings(const Store& store)
{
    uint16_t length = 0;
    uint8_t version = 0;
    const uint8_t* data = store.find(kRecord, &version, &length);
    Settings s;
    if (data == nullptr || version != kRecordVersion || !decode(data, length, s))
    {
        s = Settings{};
        s.root = projectRoot;
        s.scale = projectScale;
    }
    return s;
}
} // namespace

void init()
{
    new (&settingsStore.settings) Settings;
}

void load(const Store& store)
{
    settings = readSettings(store);
}

bool storeIfEdited(Store& store)
{
    uint8_t now[kRecordSize];
    uint8_t held[kRecordSize];
    const size_t n = encode(settings, now);
    // the sizes too: taking out the last FX only makes the record shorter
    if (encode(readSettings(store), held) == n && memcmp(now, held, n) == 0)
    {
        return false;
    }
    return store.put(kRecord, kRecordVersion, now, static_cast<uint16_t>(n));
}

} // namespace arpfill
} // namespace mods

#endif // MT_HAS_ARPFILL
