// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Host tests for Acid Fill's generator (acidfill.h) against the vectors from the reference model
// (tools/docs/acidfill_model.py, written by tools/docs/acidfill_vectors.py). The vectors' Tracker steps
// belong to steps() and are skipped here. Build and run with `make -C core/mods/tests`.

#include "acidfill.h"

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
        s.length = static_cast<uint8_t>(*p++);
        p += 3; // root, scale, pitch: steps()'s
        s.pitch = 0;
        s.shift = 0;
        p++; // shift
        s.carryCount = static_cast<uint8_t>(*p++);
        for (uint8_t i = 0; i < s.carryCount; i++)
        {
            s.carry[i] = static_cast<uint8_t>(*p++);
        }
        Tables t{};
        uint8_t carryOut[kMaxCarry] = {};
        uint8_t carryOutCount = 0;
        generate(s, t, carryOut, carryOutCount);
        bool ok = true;
        for (uint8_t i = 0; i < s.length; i++)
        {
            ok = ok && t.note[i] == *p++;
        }
        for (uint8_t i = 0; i < s.length; i++)
        {
            ok = ok && t.vel[i] == *p++;
        }
        for (uint8_t i = 0; i < s.length; i++)
        {
            ok = ok && t.gate[i] == *p++;
        }
        for (uint8_t i = 0; i < s.length; i++)
        {
            ok = ok && t.oct[i] == *p++;
        }
        const int count = *p++;
        ok = ok && carryOutCount == count;
        for (int i = 0; i < count; i++)
        {
            ok = ok && i < kMaxCarry && carryOut[i] == *p++;
        }
        p += 4 * s.length; // the steps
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

} // namespace

int main()
{
    testVectors();
    testEdges();
    printf("%d checks, %d failed\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
