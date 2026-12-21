// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Host tests for Acid Fill's generator (acidfill.h) against the vectors from the reference model
// (tools/docs/acidfill_model.py, written by tools/docs/acidfill_vectors.py): the tables, the carry and the
// Tracker steps, plus named cases built from hand-made tables. Build and run with `make -C core/mods/tests`.

#include "acidfill.h"
#include "modsStore.h"

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

#include "acidfill_vectors.inc"

using namespace mods::acidfill;

namespace
{

int failures = 0;
int checks = 0;

void check(bool condition, const std::string& name)
{
    checks++;
    if (!condition)
    {
        failures++;
        printf("FAIL %s\n", name.c_str());
    }
}

// core/source/scales.h's scaleDef (bit 0 = the root); 0 Chromatic, 1 Minor, 17 Penta Min
const uint16_t kScaleDef[] = {
    0b111111111111,
    0b010110101101,
    0b101010110101,
    0b011010101101,
    0b101011010101,
    0b010111010101,
    0b010101101011,
    0b010110101011,
    0b010110110011,
    0b011010110101,
    0b101010101101,
    0b100110101101,
    0b101110110101,
    0b011010111101,
    0b111010110101,
    0b010011101001,
    0b001010011101,
    0b010010101001,
    0b001010010101,
    0b100111001101,
    0b011011001101,
    0b101011010011,
    0b010110101011,
    0b010101010101,
    0b101101101101,
    0b010101011011,
    0b000110001101,
    0b010010100011,
    0b001010100101,
    0b010001100011,
    0b101101101101,
    0b001010001101,
    0b011011010101,
    0b100110110011,
    0b010110110001,
    0b100111001101,
    0b101010101011,
    0b100110101011,
    0b110101010011,
};
constexpr uint16_t kChromatic = 0xFFF;
constexpr uint16_t kPentaMin = 0b010010101001;

bool eq(int a, int b)
{
    return a == b;
}

void testVectors()
{
    const int16_t* p = kVectors;
    int n = 0;
    int bad = 0;
    while (*p != -32768)
    {
        Settings s{};
        s.seed = static_cast<uint16_t>(*p++);
        s.type = static_cast<uint8_t>(*p++);
        s.density = static_cast<uint8_t>(*p++);
        s.variations = static_cast<uint8_t>(*p++);
        int length = *p++;
        const uint8_t root = static_cast<uint8_t>(*p++);
        int scale = *p++;
        s.pitch = static_cast<int8_t>(*p++);
        s.shift = static_cast<uint8_t>(*p++);
        int carryCount = *p++;
        bool ok = length >= 1 && length <= kMaxSteps && scale >= 0 &&
                  scale < static_cast<int>(sizeof kScaleDef / sizeof kScaleDef[0]) && carryCount >= 0 &&
                  carryCount <= kMaxCarry;
        if (!ok)
        {
            printf("vector %d: header out of range\n", n);
            failures++;
            break;
        }
        s.length = static_cast<uint8_t>(length);
        s.carryCount = static_cast<uint8_t>(carryCount);
        for (int i = 0; i < carryCount; i++)
        {
            s.carry[i] = static_cast<uint8_t>(*p++);
        }
        Tables t{};
        uint8_t carryOut[kMaxCarry] = {};
        uint8_t carryOutCount = 0;
        generate(s, t, carryOut, carryOutCount);
        for (int i = 0; i < length; i++)
        {
            ok &= eq(t.note[i], *p++);
        }
        for (int i = 0; i < length; i++)
        {
            ok &= eq(t.vel[i], *p++);
        }
        for (int i = 0; i < length; i++)
        {
            ok &= eq(t.gate[i], *p++);
        }
        for (int i = 0; i < length; i++)
        {
            ok &= eq(t.oct[i], *p++);
        }
        int count = *p++;
        ok &= eq(carryOutCount, count);
        for (int i = 0; i < count; i++)
        {
            const int v = *p++;
            ok &= i < kMaxCarry && eq(carryOut[i], v);
        }
        Step out[kMaxSteps];
        steps(t, s, root, kScaleDef[scale], out);
        for (int i = 0; i < length; i++)
        {
            ok &= eq(out[i].note, *p++);
            ok &= eq(out[i].volume, *p++);
            ok &= eq(out[i].gate, *p++);
            ok &= eq(out[i].glide ? 1 : 0, *p++);
        }
        if (!ok)
        {
            bad++;
            printf("vector %d differs\n", n);
        }
        n++;
    }
    check(n > 100, "vectors present");
    check(bad == 0, "every vector matches the model");
}

// Hand-made tables: a line of {note value, velocity, gate, octave} per step, Chromatic from root 0 unless said.
struct Hand
{
    uint8_t note, vel, gate;
    int8_t oct;
};

void run(const Hand* h, int n, Step* out, uint16_t mask = kChromatic, int pitch = 0, int shift = 0, uint8_t root = 0)
{
    Tables t{};
    for (int i = 0; i < n; i++)
    {
        t.note[i] = h[i].note;
        t.vel[i] = h[i].vel;
        t.gate[i] = h[i].gate;
        t.oct[i] = h[i].oct;
    }
    Settings s{};
    s.length = static_cast<uint8_t>(n);
    s.pitch = static_cast<int8_t>(pitch);
    s.shift = static_cast<uint8_t>(shift);
    steps(t, s, root, mask, out);
}

bool is(const Step& s, int note, int volume, int gate, bool glide)
{
    return s.note == note && s.volume == volume && s.gate == gate && s.glide == glide;
}

void testNamed()
{
    Step o[kMaxSteps + 2];
    // a short note: Volume 80 -> 73, Gate 30 -> 28; the first rest after it is an OFF, the next is empty
    {
        const Hand h[] = { { 0, 80, 30, 0 }, { 0, 0, 30, 0 }, { 0, 0, 30, 0 } };
        run(h, 3, o);
        check(is(o[0], 36, 73, 28, false), "note: Volume 73, Gate 28");
        check(is(o[1], kNoteOff, -1, -1, false), "OFF on the first rest after a short note");
        check(is(o[2], kNoteEmpty, -1, -1, false), "the second rest stays empty");
    }
    {
        const Hand h[] = { { 0, 110, 70, 0 }, { 0, 110, 100, 0 } };
        run(h, 2, o);
        check(is(o[0], 36, 100, 60, false), "Volume 100, Gate 60");
        check(is(o[1], 36, 100, 86, false), "Gate 100 is 86");
    }
    // gate 127 holds through the first rest only: the second consecutive rest is the OFF
    {
        const Hand h[] = { { 0, 80, 127, 0 }, { 0, 0, 30, 0 }, { 0, 0, 30, 0 }, { 0, 0, 30, 0 } };
        run(h, 4, o);
        check(is(o[0], 36, 73, -1, false), "gate 127: no Gate FX");
        check(is(o[1], kNoteEmpty, -1, -1, false), "hold through the first rest after gate 127");
        check(is(o[2], kNoteOff, -1, -1, false), "OFF on the second rest after gate 127");
        check(is(o[3], kNoteEmpty, -1, -1, false), "the third rest stays empty");
    }
    // wrap: a glided note on the last step is ended by a rest on step 0
    {
        const Hand h[] = { { 0, 0, 30, 0 }, { 0, 0, 30, 0 }, { 5, 110, 70, 0 } };
        run(h, 3, o);
        check(is(o[0], kNoteOff, -1, -1, false), "wrap: OFF on step 0 after a short last-step note");
        check(is(o[1], kNoteEmpty, -1, -1, false), "wrap: step 1 stays empty");
        check(is(o[2], 41, 100, 60, false), "wrap: the note itself is unchanged");
    }
    {
        const Hand h[] = { { 0, 0, 30, 0 }, { 0, 110, 127, 0 }, { 5, 110, 70, 0 } };
        run(h, 3, o);
        check(is(o[2], 41, 100, -1, true), "wrap: glided last note");
        check(is(o[0], kNoteOff, -1, -1, false), "wrap: OFF on step 0 after a glided last note");
    }
    // wrap: a gate-127 last note holds through step 0, step 1 gets the OFF
    {
        const Hand h[] = { { 0, 0, 30, 0 }, { 0, 0, 30, 0 }, { 0, 110, 127, 0 } };
        run(h, 3, o);
        check(is(o[0], kNoteEmpty, -1, -1, false), "wrap: step 0 holds after a gate-127 last note");
        check(is(o[1], kNoteOff, -1, -1, false), "wrap: step 1 is the OFF");
    }
    // wrap: a short last note already has its OFF inside the line: nothing changes at step 0
    {
        const Hand h[] = { { 0, 0, 30, 0 }, { 0, 110, 70, 0 }, { 0, 0, 30, 0 } };
        run(h, 3, o);
        check(is(o[2], kNoteOff, -1, -1, false), "OFF inside the line");
        check(is(o[0], kNoteEmpty, -1, -1, false), "wrap: nothing at step 0 once the note was ended");
    }
    // wrap: never a glide or tie into step 0
    {
        const Hand h[] = { { 5, 110, 70, 0 }, { 0, 110, 127, 0 } };
        run(h, 2, o);
        check(is(o[0], 41, 100, 60, false), "wrap: step 0 is a plain note, no glide");
        const Hand g[] = { { 0, 110, 70, 0 }, { 0, 110, 127, 0 } };
        run(g, 2, o);
        check(is(o[0], 36, 100, 60, false), "wrap: step 0 is not a tie");
    }
    // gate 127 into a new pitch: Glide
    {
        const Hand h[] = { { 0, 110, 127, 0 }, { 5, 110, 127, 0 } };
        run(h, 2, o);
        check(is(o[1], 41, 100, -1, true), "glide into a new pitch");
    }
    // into the same pitch: a tie, the step is empty, and its own gate decides what follows
    {
        const Hand h[] = { { 0, 110, 127, 0 }, { 0, 110, 30, 0 }, { 0, 0, 30, 0 } };
        run(h, 3, o);
        check(is(o[1], kNoteEmpty, -1, -1, false), "tie into the same pitch: empty step");
        check(is(o[2], kNoteOff, -1, -1, false), "the tied step's gate decides: OFF after it");
    }
    // Volume + Gate + Glide: Gate is dropped
    {
        const Hand h[] = { { 0, 110, 127, 0 }, { 5, 80, 70, 0 } };
        run(h, 2, o);
        check(is(o[1], 41, 73, -1, true), "the three-FX case drops Gate");
        const Hand g[] = { { 0, 110, 30, 0 }, { 5, 80, 70, 0 } };
        run(g, 2, o);
        check(is(o[1], 41, 73, 60, false), "without a glide, Gate stays");
    }
    // a rest after a rest after a glide: only the very next step glides
    {
        const Hand h[] = { { 0, 110, 127, 0 }, { 0, 0, 30, 0 }, { 5, 110, 30, 0 } };
        run(h, 3, o);
        check(is(o[2], 41, 100, 28, false), "no glide after a rest");
    }
    // Shift rotates right
    {
        const Hand h[] = { { 0, 80, 30, 0 }, { 0, 0, 30, 0 }, { 0, 0, 30, 0 } };
        run(h, 3, o, kChromatic, 0, 1);
        check(is(o[0], kNoteEmpty, -1, -1, false) && is(o[1], 36, 73, 28, false) &&
                  is(o[2], kNoteOff, -1, -1, false),
              "Shift 1 moves the note one step later");
    }
    // Length 1 and Length 128
    {
        const Hand h[] = { { 0, 110, 100, 0 } };
        memset(o, 0x5A, sizeof o);
        run(h, 1, o);
        check(is(o[0], 36, 100, 86, false), "Length 1");
        check(static_cast<uint8_t>(o[1].note) == 0x5A, "Length 1 writes one step");
    }
    {
        Hand h[kMaxSteps];
        for (int i = 0; i < kMaxSteps; i++)
        {
            h[i] = { static_cast<uint8_t>(i % 13), static_cast<uint8_t>(i % 5 == 4 ? 0 : 80), 30, 0 };
        }
        memset(o, 0x5A, sizeof o);
        run(h, kMaxSteps, o);
        bool good = true;
        for (int i = 0; i < kMaxSteps; i++)
        {
            good = good && (i % 5 == 4 ? is(o[i], kNoteOff, -1, -1, false)
                                       : (o[i].note == 36 + i % 13 && o[i].volume == 73 && o[i].gate == 28 &&
                                          !o[i].glide));
        }
        check(good, "Length 128: every step as expected");
        check(static_cast<uint8_t>(o[128].note) == 0x5A, "Length 128 writes nothing past the end");
    }
    // a 5-note scale (Penta Min: 0 3 5 7 10): value v -> degree round(v * 5 / 12), 13 and up continue the scale
    {
        const uint8_t values[] = { 0, 1, 2, 6, 11, 12, 13, 16 };
        const int want[] = { 36, 36, 39, 43, 48, 48, 51, 58 };
        Hand h[8];
        for (int i = 0; i < 8; i++)
        {
            h[i] = { values[i], 80, 30, 0 };
        }
        run(h, 8, o, kPentaMin);
        bool good = true;
        for (int i = 0; i < 8; i++)
        {
            good = good && o[i].note == want[i];
        }
        check(good, "Penta Min maps 0-12 onto its 5 notes and 13-16 continue up");
    }
    // Pitch moves in scale steps (a 5-note scale: 5 steps an octave), and the root's semitone adds
    {
        const Hand h[] = { { 0, 80, 30, 0 } };
        run(h, 1, o, kPentaMin, 5);
        check(o[0].note == 48, "Penta Min, Pitch +5: an octave up");
        run(h, 1, o, kPentaMin, -1);
        check(o[0].note == 34, "Penta Min, Pitch -1: the note below the root (a minor 7th down)");
        run(h, 1, o, kChromatic, 7, 0, 62); // root 62 % 12 = 2
        check(o[0].note == 45, "Chromatic, Pitch +7 semitones, root D");
    }
    // Pitch -24 / +24 with octave jumps, clamped into 0-127
    {
        const Hand lo[] = { { 0, 80, 30, -2 } };
        run(lo, 1, o, kChromatic, -24);
        check(o[0].note == 0, "Pitch -24 and -2 octaves clamp to 0");
        const Hand hi[] = { { 16, 80, 30, 2 } };
        run(hi, 1, o, kPentaMin, 24, 0, 11);
        check(o[0].note == 127, "Pitch +24 and +2 octaves clamp to 127");
        const Hand mid[] = { { 0, 80, 30, 0 }, { 0, 80, 30, 1 } };
        run(mid, 2, o, kChromatic, 24);
        check(o[0].note == 60 && o[1].note == 72, "Pitch +24, unclamped, with an octave jump");
        run(mid, 2, o, kChromatic, -24);
        check(o[0].note == 12 && o[1].note == 24, "Pitch -24, unclamped, with an octave jump");
    }
}

void testEdges()
{
    for (uint8_t length : { 1, 128 })
    {
        Settings s{};
        s.seed = 77;
        s.type = 15;
        s.density = 16;
        s.variations = 16;
        s.length = length;
        Tables t;
        memset(&t, 0xA5, sizeof t);
        uint8_t co[kMaxCarry];
        uint8_t coCount;
        generate(s, t, co, coCount);
        bool untouched = true;
        for (uint8_t i = length; i < kMaxSteps; i++)
        {
            untouched = untouched && t.note[i] == 0xA5 && t.vel[i] == 0xA5 && t.gate[i] == 0xA5 &&
                        static_cast<uint8_t>(t.oct[i]) == 0xA5;
        }
        check(untouched, "nothing written past length");
        Tables u;
        uint8_t co2[kMaxCarry];
        uint8_t co2Count;
        generate(s, u, co2, co2Count);
        check(memcmp(t.note, u.note, length) == 0 && memcmp(t.vel, u.vel, length) == 0 &&
                  memcmp(t.gate, u.gate, length) == 0 && memcmp(t.oct, u.oct, length) == 0 && coCount == co2Count &&
                  memcmp(co, co2, coCount) == 0,
              "same settings, same tables");
    }
}

void testRecord()
{
    using mods::Store;
    check(kRecord == static_cast<uint8_t>(mods::Mod::acidfill) + 1, "record id");

    Settings s;
    s.seed = 0xBEEF;
    s.type = 9;
    s.density = 5;
    s.variations = 3;
    s.length = 100;
    s.pitch = -7;
    s.shift = 99;
    s.carryCount = kMaxCarry;
    for (uint8_t i = 0; i < kMaxCarry; i++)
    {
        s.carry[i] = i % 17;
    }
    uint8_t buf[kRecordSize];
    const size_t n = encode(s, buf);
    check(n <= kRecordSize, "encode fits kRecordSize");
    Settings d;
    check(decode(buf, n, d), "decode ok");
    check(d.seed == s.seed && d.type == 9 && d.density == 5 && d.variations == 3 && d.length == 100 &&
              d.pitch == -7 && d.shift == 99 && d.carryCount == kMaxCarry && memcmp(d.carry, s.carry, kMaxCarry) == 0,
          "round trip");

    Settings e; // no carry: the shortest record
    const size_t m = encode(e, buf);
    check(m < n && decode(buf, m, d) && d.carryCount == 0, "empty carry round trip");

    // short, long, and unknown data leave the defaults
    Settings keep;
    keep.seed = 77;
    Settings t = keep;
    check(!decode(buf, 3, t) && t.seed == 77, "short data rejected, settings untouched");
    check(!decode(buf, 0, t) && !decode(nullptr, 5, t), "empty rejected");
    encode(s, buf);
    check(!decode(buf, n - 1, t) && t.seed == 77, "truncated carry rejected");
    check(!decode(buf, n + 1, t), "extra bytes rejected");

    // every field clamps into range
    uint8_t bad[kRecordSize];
    memset(bad, 0xFF, sizeof(bad));
    bad[0] = 1;
    bad[1] = 2;
    bad[8] = 0;
    Settings c;
    check(decode(bad, 9, c), "damaged but whole record decodes");
    check(c.type <= 15 && c.density >= 1 && c.density <= 16 && c.variations <= 16 && c.length >= 1 &&
              c.length <= 128 && c.pitch >= -24 && c.pitch <= 24 && c.shift < c.length && c.carryCount == 0,
          "clamped (0xFF fields)");
    memset(bad, 0, sizeof(bad));
    Settings z;
    check(decode(bad, 9, z) && z.density >= 1 && z.length >= 1 && z.shift < z.length, "clamped (zero fields)");
    // carryCount over 127 is rejected (its size can't match); carry values clamp
    encode(s, bad);
    memset(bad + n - kMaxCarry, 0xFF, kMaxCarry);
    Settings v;
    bool ok = decode(bad, n, v);
    bool all = ok;
    for (uint8_t i = 0; ok && i < v.carryCount; i++)
    {
        all = all && v.carry[i] <= 16;
    }
    check(ok && all, "carry values clamped to 0-16");

    // the store
    uint8_t mem[512];
    Store store(mem, sizeof(mem), "TEST");
    store.clear();
    current() = Settings{};
    current().seed = 4242;
    current().carryCount = 3;
    current().carry[2] = 11;
    check(storeIfEdited(store), "edited: stored");
    check(!storeIfEdited(store), "unchanged: not stored again");
    current() = Settings{};
    load(store);
    check(current().seed == 4242 && current().carryCount == 3 && current().carry[2] == 11, "load reads it back");
    Store empty(mem, sizeof(mem), "TEST");
    empty.clear();
    load(empty);
    check(current().seed == 0 && current().length == 16 && current().carryCount == 0, "no record: defaults");
    store.put(kRecord, 9, buf, static_cast<uint16_t>(n)); // unknown version
    load(store);
    check(current().seed == 0, "unknown version: defaults");
    setProjectKey(5, 3);
    init();
    check(current().length == 16, "init sets defaults");
}

} // namespace

int main()
{
    testVectors();
    testEdges();
    testNamed();
    testRecord();
    printf("%d checks, %d failed\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
