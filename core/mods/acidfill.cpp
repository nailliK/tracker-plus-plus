// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Acid Fill's generator: a port of tools/docs/acidfill_model.py, function by function. Credit for the
// generator it follows: Skinnerbox, TimeSting (Time & Timbre pack). See docs/mt/ACIDFILL_DESIGN.md.
// All 16 Density rows are drawn (the random streams advance as in the model) but only the chosen row
// is kept, so nothing big sits on the stack.

#include "acidfill.h"

#if MT_HAS_ACIDFILL

#include <cstring>
#include <new>

#include "modsSdram.h"

namespace mods
{
namespace acidfill
{

namespace
{
MT_SDRAM_ALIGNED(alignof(Settings), uint8_t) settingsBytes[sizeof(Settings)];
} // namespace

Settings& current()
{
    return *reinterpret_cast<Settings*>(settingsBytes);
}

namespace
{

constexpr uint8_t kRows = 16;
constexpr uint8_t kNoteValues = 13;
constexpr uint8_t kStepValues = 16;

constexpr uint8_t kFirstGates[2] = { 100, 70 };
constexpr uint8_t kGateB[kRows] = { 11, 12, 14, 16, 18, 19, 22, 24, 26, 28, 30, 32, 35, 37, 40, 42 };
constexpr uint8_t kGateBySum[3] = { 30, 70, 127 };
constexpr uint8_t kVelBySum[3] = { 0, 80, 110 };

enum Stream : uint8_t
{
    streamNotes,
    streamVariations,
    streamVelocity,
    streamGate,
    streamOctave,
    streamCount
};

uint32_t nextRandom(uint32_t& x)
{
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    return x;
}

uint32_t below(uint32_t& x, uint32_t n)
{
    return nextRandom(x) % n;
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

uint32_t halfUpDiv(uint32_t a, uint32_t b)
{
    return (2 * a + b) / (2 * b);
}

} // namespace

void generate(const Settings& s, Tables& out, uint8_t* carryOut, uint8_t& carryOutCount)
{
    const uint8_t length = s.length;
    const uint8_t size = length > 16 ? length : 16;
    const uint8_t density = s.density >= 1 && s.density <= kRows ? s.density : kRows;

    uint32_t rnd[streamCount];
    const uint32_t base = seedStart(s.seed);
    for (uint8_t k = 0; k < streamCount; k++)
    {
        const uint32_t x = base + k * 0x9E3779B1u;
        rnd[k] = x ? x : 1;
    }

    // ---- notes: the line and the zl group's leftovers
    uint8_t group[kMaxSteps];
    uint8_t line[kMaxSteps] = {};
    uint8_t groupCount = 0;
    auto push = [&](uint8_t v)
    {
        group[groupCount++] = v;
        if (groupCount == size)
        {
            for (uint8_t i = 0; i < size; i++)
            {
                line[i] = group[i];
            }
            groupCount = 0;
        }
    };
    const uint32_t pairs = length <= 16 ? s.type : halfUpDiv(s.type * length, 16);
    const uint8_t carryCount = s.carryCount <= kMaxCarry ? s.carryCount : kMaxCarry;
    for (uint8_t i = 0; i < carryCount; i++)
    {
        push(s.carry[i]);
    }
    for (uint8_t i = 0; i < size; i++)
    {
        push(static_cast<uint8_t>(below(rnd[streamNotes], kNoteValues)));
    }
    const uint8_t home = static_cast<uint8_t>(below(rnd[streamNotes], kNoteValues));
    for (uint32_t i = 0; i < pairs; i++)
    {
        push(static_cast<uint8_t>(below(rnd[streamNotes], kStepValues) + 1));
        push(home);
    }
    carryOutCount = groupCount;
    for (uint8_t i = 0; i < groupCount; i++)
    {
        carryOut[i] = group[i];
    }

    // ---- variations: 16 rows, only the Density row is kept
    const uint32_t subs = length <= 16 ? s.variations : halfUpDiv(s.variations * length, 16);
    for (uint8_t i = 0; i < length; i++)
    {
        out.note[i] = line[i];
    }
    for (uint8_t r = 1; r <= kRows; r++)
    {
        for (uint32_t i = 0; i < subs; i++)
        {
            const uint32_t at = below(rnd[streamVariations], size);
            const uint8_t v = static_cast<uint8_t>(below(rnd[streamVariations], kNoteValues));
            if (r == density)
            {
                if (at < length)
                {
                    out.note[at] = v;
                }
            }
        }
    }

    // ---- velocity
    for (uint8_t r = 1; r <= kRows; r++)
    {
        const uint32_t t1 = 5 + (r - 1) * 85u / 15;
        const uint32_t t2 = 10 + (r - 1) * 70u / 15;
        uint8_t row0 = 0;
        for (uint8_t i = 0; i < size; i++)
        {
            const uint32_t a = below(rnd[streamVelocity], 100) < t2;
            const uint32_t b = below(rnd[streamVelocity], 100) < t1;
            if (r == density && i < length)
            {
                out.vel[i] = kVelBySum[a + b];
            }
        }
        if (r < kRows && below(rnd[streamVelocity], 10) > 7)
        {
            row0 = 0;
        }
        else
        {
            row0 = kVelBySum[1 + below(rnd[streamVelocity], 2)];
        }
        if (r == density)
        {
            out.vel[0] = row0;
        }
    }

    // ---- gate: one 15-value (size - 1) group runs through all 16 rows
    {
        const uint8_t first = kFirstGates[below(rnd[streamGate], 2)];
        uint8_t gg[kMaxSteps];
        uint8_t ggCount = 0;
        for (uint8_t r = 1; r <= kRows; r++)
        {
            const uint32_t ga = 5 + r * 45u / 15;
            const uint32_t gb = kGateB[r - 1];
            for (uint8_t i = 0; i < size; i++)
            {
                const uint32_t a = below(rnd[streamGate], 100) < ga;
                const uint32_t b = below(rnd[streamGate], 100) < gb;
                gg[ggCount++] = kGateBySum[a + b];
                if (ggCount == size - 1)
                {
                    if (r == density)
                    {
                        out.gate[0] = first;
                        for (uint8_t k = 0; k < ggCount && k + 1 < length; k++)
                        {
                            out.gate[k + 1] = gg[k];
                        }
                    }
                    ggCount = 0;
                }
            }
        }
    }

    // ---- octave
    for (uint8_t r = 1; r <= kRows; r++)
    {
        const uint32_t t = 10 + r * 20u / 15;
        for (uint8_t i = 0; i < size; i++)
        {
            const int sign = static_cast<int>(below(rnd[streamOctave], 3)) - 1;
            const int a = below(rnd[streamOctave], 100) < t;
            const int b = below(rnd[streamOctave], 100) < t;
            if (r == density && i < length)
            {
                out.oct[i] = static_cast<int8_t>(sign * (a + b));
            }
        }
    }
}

namespace
{

constexpr int kBaseNote = 36;  // note value 0 is the root in octave 2 (the model's BASE_NOTE)
constexpr int kNoteMax = 127;  // STEP_NOTE_MAX
constexpr int kMicro = 48;     // micro-steps in a step

int floorDiv(int a, int b)
{
    int q = a / b;
    if ((a % b != 0) && ((a < 0) != (b < 0)))
    {
        q--;
    }
    return q;
}

// round(a / b), halves up, a >= 0, b > 0
int halfUpDiv(int a, int b)
{
    return (2 * a + b) / (2 * b);
}

int noteFor(int value, int octave, int root, uint16_t mask, int pitch)
{
    uint8_t scaleNotes[12];
    int n = 0;
    for (int i = 0; i < 12; i++)
    {
        if (mask >> i & 1)
        {
            scaleNotes[n++] = static_cast<uint8_t>(i);
        }
    }
    if (n == 0)
    {
        scaleNotes[n++] = 0; // an empty scale: the root only
    }
    int degree = value <= 12 ? halfUpDiv(value * n, 12) : n + value - 12;
    degree += pitch;
    const int octs = floorDiv(degree, n);
    const int note = kBaseNote + root % 12 + 12 * octs + scaleNotes[degree - octs * n] + 12 * octave;
    return note < 0 ? 0 : (note > kNoteMax ? kNoteMax : note);
}

// CE's Gate Length FX: a note ends v * 47 / 100 micro-steps after it starts. TimeSting plays (g + 5) / 127 of a step.
int gateFxFor(int g)
{
    int want = halfUpDiv((g + 5) * kMicro, 127);
    if (want > kMicro - 1)
    {
        want = kMicro - 1;
    }
    int v = 0;
    while (v * 47 / 100 < want)
    {
        v++;
    }
    return v;
}

} // namespace

void steps(const Tables& t, const Settings& s, uint8_t root, uint16_t scaleMask, Step* out)
{
    const int n = s.length;
    if (n < 1 || n > kMaxSteps)
    {
        return;
    }
    const int shift = s.shift % n;
    bool sounding = false; // a note (or a tie) is still sounding, unended
    int heldNote = -1;
    int heldGate = 0;
    int rests = 0; // consecutive rests since that note
    // Pass 0 only primes the state from the end of the (rotated) line, so the wrap ends a note that is still
    // sounding there; pass 1 writes the steps. The wrap never glides or ties into step 0 (heldNote is reset).
    for (int pass = 0; pass < 2; pass++)
    {
        for (int i = 0; i < n; i++)
        {
            const int src = (i - shift + n) % n; // Shift moves the tables later, within the line
            Step st = { kNoteEmpty, -1, -1, false };
            if (t.vel[src] == 0)
            {
                if (sounding && !(heldGate == 127 && rests == 0))
                {
                    st.note = kNoteOff;
                    sounding = false;
                }
                rests++;
                heldNote = -1; // after gate 127 the note holds through the first rest, but only the very next step can glide or tie
                if (pass)
                {
                    out[i] = st;
                }
                continue;
            }
            const int note = noteFor(t.note[src], t.oct[src], root, scaleMask, s.pitch);
            const bool from127 = sounding && heldGate == 127 && heldNote >= 0;
            rests = 0;
            if (from127 && note == heldNote)
            {
                heldGate = t.gate[src]; // a tie: the step stays empty
                if (pass)
                {
                    out[i] = st;
                }
                continue;
            }
            st.note = static_cast<int8_t>(note);
            st.volume = t.vel[src] == 110 ? 100 : 73;
            st.glide = from127;
            if (t.gate[src] != 127 && !st.glide)
            {
                st.gate = static_cast<int8_t>(gateFxFor(t.gate[src]));
            }
            sounding = true;
            heldNote = note;
            heldGate = t.gate[src];
            if (pass)
            {
                out[i] = st;
            }
        }
        heldNote = -1;
    }
}

// ---- the project's settings --------------------------------------------------------------------

namespace
{
uint8_t keyRoot = 0;
uint8_t keyScale = 0;

template <typename T> T clampTo(int v, int lo, int hi)
{
    return static_cast<T>(v < lo ? lo : (v > hi ? hi : v));
}

Settings readSettings(const Store& store)
{
    uint16_t length = 0;
    uint8_t version = 0;
    const uint8_t* data = store.find(kRecord, &version, &length);
    Settings s;
    if (data == nullptr || version != kRecordVersion || !decode(data, length, s))
    {
        s = Settings{};
    }
    return s;
}
} // namespace

void setProjectKey(uint8_t root, uint8_t scale)
{
    keyRoot = root % 12;
    keyScale = scale;
}

uint8_t projectRoot() { return keyRoot; }
uint8_t projectScale() { return keyScale; }

size_t encode(const Settings& s, uint8_t* out)
{
    const uint8_t count = s.carryCount <= kMaxCarry ? s.carryCount : kMaxCarry;
    out[0] = static_cast<uint8_t>(s.seed & 0xFF);
    out[1] = static_cast<uint8_t>(s.seed >> 8);
    out[2] = s.type;
    out[3] = s.density;
    out[4] = s.variations;
    out[5] = s.length;
    out[6] = static_cast<uint8_t>(s.pitch);
    out[7] = s.shift;
    out[8] = count;
    for (uint8_t i = 0; i < count; i++)
    {
        out[9 + i] = s.carry[i];
    }
    return 9u + count;
}

bool decode(const uint8_t* data, size_t length, Settings& s)
{
    if (data == nullptr || length < 9 || data[8] > kMaxCarry || length != 9u + data[8])
    {
        return false;
    }
    Settings d;
    d.seed = static_cast<uint16_t>(data[0] | (data[1] << 8));
    d.type = clampTo<uint8_t>(data[2], 0, 15);
    d.density = clampTo<uint8_t>(data[3], 1, 16);
    d.variations = clampTo<uint8_t>(data[4], 0, 16);
    d.length = clampTo<uint8_t>(data[5], 1, kMaxSteps);
    d.pitch = clampTo<int8_t>(static_cast<int8_t>(data[6]), -24, 24);
    d.shift = clampTo<uint8_t>(data[7], 0, d.length - 1);
    d.carryCount = data[8];
    for (uint8_t i = 0; i < d.carryCount; i++)
    {
        d.carry[i] = clampTo<uint8_t>(data[9 + i], 0, 16);
    }
    s = d;
    return true;
}

void init()
{
    new (settingsBytes) Settings;
    keyScale = 1; // not an initializer: .data would grow
}

void load(const Store& store)
{
    current() = readSettings(store);
}

bool storeIfEdited(Store& store)
{
    uint8_t now[kRecordSize];
    uint8_t held[kRecordSize];
    const size_t n = encode(current(), now);
    if (encode(readSettings(store), held) == n && memcmp(now, held, n) == 0)
    {
        return false;
    }
    return store.put(kRecord, kRecordVersion, now, static_cast<uint16_t>(n));
}

} // namespace acidfill
} // namespace mods

#endif // MT_HAS_ACIDFILL
