// Modular-Trackular mods. SPDX-License-Identifier: MIT
#include "wr2.h"

#if MT_HAS_WR2

#include "modsSdram.h"

#include <cstring>

#ifndef MT_HOST_TEST
#include "mtStructs.h"
#include "Platform.h"
#include "Tracker.h"
#endif

namespace mods
{
namespace wr2
{

namespace
{

// [instrument * kSlices + slice]. Main loop writes single bytes; the interrupt reads them only
// for an instrument in groupMask, and copes with any mid-edit state (see pick).
MT_SDRAM(uint8_t) masters[kInstruments * kSlices];
MT_SDRAM(uint8_t) weights[kInstruments * kSlices];

inline size_t at(size_t instr, size_t slice)
{
    return instr * kSlices + slice;
}

bool valid(size_t instr, size_t slice)
{
    return instr < kInstruments && slice < kSlices;
}

void refreshMask(size_t instr)
{
    bool any = false;
    for (size_t s = 0; s < kSlices && !any; s++)
    {
        any = masters[at(instr, s)] == s;
    }
    const size_t w = instr >> 5;
    const uint32_t b = 1u << (instr & 31);
    groupMask[w] = any ? (groupMask[w] | b) : (groupMask[w] & ~b); // one word store
}

// The weights of master's group, all but `except`, scaled to add up to `total` (largest remainder;
// shared evenly if they were all 0).
void scaleGroup(size_t instr, size_t master, size_t except, int total)
{
    uint8_t idx[kSlices];
    size_t n = 0;
    int sum = 0;
    for (size_t s = 0; s < kSlices; s++)
    {
        if (s != except && masters[at(instr, s)] == master)
        {
            idx[n++] = static_cast<uint8_t>(s);
            sum += weights[at(instr, s)];
        }
    }
    if (n == 0)
    {
        return;
    }
    if (total < 0)
    {
        total = 0;
    }
    int newW[kSlices];
    int rem[kSlices];
    int given = 0;
    for (size_t k = 0; k < n; k++)
    {
        const int old = sum > 0 ? weights[at(instr, idx[k])] : 1;
        const int base = sum > 0 ? sum : static_cast<int>(n);
        newW[k] = old * total / base;
        rem[k] = old * total % base;
        given += newW[k];
    }
    for (int left = total - given; left > 0; left--)
    {
        size_t best = 0;
        for (size_t k = 1; k < n; k++)
        {
            if (rem[k] > rem[best])
            {
                best = k;
            }
        }
        newW[best]++;
        rem[best] = -1;
    }
    for (size_t k = 0; k < n; k++)
    {
        weights[at(instr, idx[k])] = static_cast<uint8_t>(newW[k]);
    }
}

void put16(uint8_t* b, uint16_t v)
{
    b[0] = static_cast<uint8_t>(v);
    b[1] = static_cast<uint8_t>(v >> 8);
}

} // namespace

volatile uint32_t groupMask[2] = { 0, 0 };
static uint32_t rngState = 0x9E3779B9u; // DTCM

void init()
{
    clearAll();
}

void clearAll()
{
    groupMask[0] = 0;
    groupMask[1] = 0;
    memset(masters, kNone, sizeof(masters));
    memset(weights, 0, sizeof(weights));
}

void seed(uint32_t value)
{
    rngState = value != 0 ? value : 0x9E3779B9u;
}

uint8_t masterOf(size_t instr, size_t slice)
{
    return valid(instr, slice) ? masters[at(instr, slice)] : kNone;
}

uint8_t weightOf(size_t instr, size_t slice)
{
    return valid(instr, slice) && masters[at(instr, slice)] != kNone ? weights[at(instr, slice)] : 0;
}

bool isMaster(size_t instr, size_t slice)
{
    return valid(instr, slice) && masters[at(instr, slice)] == slice;
}

size_t groupSize(size_t instr, size_t master)
{
    if (!isMaster(instr, master))
    {
        return 0;
    }
    size_t n = 0;
    for (size_t s = 0; s < kSlices; s++)
    {
        n += masters[at(instr, s)] == master ? 1 : 0;
    }
    return n;
}

size_t groupCount(size_t instr)
{
    size_t n = 0;
    for (size_t s = 0; instr < kInstruments && s < kSlices; s++)
    {
        n += masters[at(instr, s)] == s ? 1 : 0;
    }
    return n;
}

size_t groupedCount()
{
    size_t n = 0;
    for (size_t i = 0; i < kInstruments * kSlices; i++)
    {
        n += masters[i] != kNone ? 1 : 0;
    }
    return n;
}

bool createGroup(size_t instr, size_t slice)
{
    if (!valid(instr, slice) || masters[at(instr, slice)] != kNone || groupedCount() >= kMaxGrouped)
    {
        return false;
    }
    weights[at(instr, slice)] = 100;
    masters[at(instr, slice)] = static_cast<uint8_t>(slice);
    refreshMask(instr);
    return true;
}

bool addMember(size_t instr, size_t master, size_t slice)
{
    if (!valid(instr, slice) || !isMaster(instr, master) || masters[at(instr, slice)] != kNone ||
        groupedCount() >= kMaxGrouped)
    {
        return false;
    }
    scaleGroup(instr, master, kSlices, 100 - kNewMemberWeight);
    weights[at(instr, slice)] = kNewMemberWeight;
    masters[at(instr, slice)] = static_cast<uint8_t>(master);
    return true;
}

bool remove(size_t instr, size_t slice)
{
    if (!valid(instr, slice) || masters[at(instr, slice)] == kNone)
    {
        return false;
    }
    const uint8_t master = masters[at(instr, slice)];
    if (master == slice)
    {
        // The master first, so the interrupt stops drawing from this group at once.
        masters[at(instr, slice)] = kNone;
        weights[at(instr, slice)] = 0;
        for (size_t s = 0; s < kSlices; s++)
        {
            if (masters[at(instr, s)] == master)
            {
                masters[at(instr, s)] = kNone;
                weights[at(instr, s)] = 0;
            }
        }
        refreshMask(instr);
        return true;
    }
    masters[at(instr, slice)] = kNone;
    weights[at(instr, slice)] = 0;
    scaleGroup(instr, master, kSlices, 100);
    return true;
}

bool setWeight(size_t instr, size_t slice, int weight)
{
    if (!valid(instr, slice) || masters[at(instr, slice)] == kNone)
    {
        return false;
    }
    const uint8_t master = masters[at(instr, slice)];
    if (groupSize(instr, master) < 2)
    {
        return false; // a group of one stays at 100 %
    }
    weight = weight < 0 ? 0 : (weight > 100 ? 100 : weight);
    if (weights[at(instr, slice)] == weight)
    {
        return false;
    }
    weights[at(instr, slice)] = static_cast<uint8_t>(weight);
    scaleGroup(instr, master, slice, 100 - weight);
    return true;
}

bool clearInstrument(size_t instr)
{
    if (instr >= kInstruments || !hasGroups(instr))
    {
        return false;
    }
    // Masters first, as remove does.
    for (size_t s = 0; s < kSlices; s++)
    {
        if (masters[at(instr, s)] == s)
        {
            masters[at(instr, s)] = kNone;
        }
    }
    for (size_t s = 0; s < kSlices; s++)
    {
        masters[at(instr, s)] = kNone;
        weights[at(instr, s)] = 0;
    }
    refreshMask(instr);
    return true;
}

bool fromRecord(const uint8_t* data, uint16_t length)
{
    clearAll();
    if (data == nullptr || length < 2)
    {
        return false;
    }
    const size_t count = static_cast<size_t>(data[0]) | static_cast<size_t>(data[1]) << 8;
    if (count > kMaxGrouped || length != 2 + count * kEntrySize)
    {
        return false;
    }
    // Masters first, so a member always names an existing master.
    for (int pass = 0; pass < 2; pass++)
    {
        for (size_t k = 0; k < count; k++)
        {
            const uint8_t* e = data + 2 + k * kEntrySize;
            const size_t instr = e[0], slice = e[1], master = e[2], weight = e[3];
            if (!valid(instr, slice) || master >= kSlices || weight > 100 ||
                (pass == 0 && master == slice && masters[at(instr, slice)] != kNone))
            {
                clearAll();
                return false;
            }
            if ((pass == 0) != (master == slice))
            {
                continue;
            }
            if (pass == 1 && (masters[at(instr, master)] != master || masters[at(instr, slice)] != kNone))
            {
                clearAll();
                return false;
            }
            masters[at(instr, slice)] = static_cast<uint8_t>(master);
            weights[at(instr, slice)] = static_cast<uint8_t>(weight);
        }
    }
    for (size_t i = 0; i < kInstruments; i++)
    {
        refreshMask(i);
    }
    return true;
}

uint16_t toRecord(uint8_t* data, size_t capacity)
{
    const size_t count = groupedCount();
    const size_t length = 2 + count * kEntrySize;
    if (count > kMaxGrouped || length > capacity)
    {
        return 0;
    }
    put16(data, static_cast<uint16_t>(count));
    uint8_t* e = data + 2;
    for (size_t i = 0; i < kInstruments; i++)
    {
        for (size_t s = 0; s < kSlices; s++)
        {
            if (masters[at(i, s)] != kNone)
            {
                e[0] = static_cast<uint8_t>(i);
                e[1] = static_cast<uint8_t>(s);
                e[2] = masters[at(i, s)];
                e[3] = weights[at(i, s)];
                e += kEntrySize;
            }
        }
    }
    return static_cast<uint16_t>(length);
}

void load(const Store& store)
{
    uint16_t length = 0;
    const uint8_t* data = store.find(kRecord, nullptr, &length);
    fromRecord(data, length);
}

bool store(Store& target)
{
    if (groupedCount() == 0)
    {
        target.remove(kRecord);
        return true;
    }
    uint8_t data[2 + kMaxGrouped * kEntrySize];
    const uint16_t length = toRecord(data, sizeof(data));
    return length != 0 && target.put(kRecord, kRecordVersion, data, length);
}

#ifndef MT_HOST_TEST
void apply()
{
    const uint32_t ms = Tracker::getInstance()->getPlatform()->getTimer()->millis();
    seed(ms * 2654435761u ^ 0x5bd1e995u);
    bool changed = false;
    for (size_t i = 0; i < kInstruments; i++)
    {
        if (hasGroups(i) && mtProject.instrument[i].isActive != 1)
        {
            changed |= clearInstrument(i);
        }
    }
    if (changed)
    {
        wr2Changed();
    }
}
#else
void apply()
{
    seed(1); // no clock or instruments on the host
}
#endif

uint8_t draw(size_t instr, uint8_t master, uint8_t sliceNumber, uint32_t r)
{
    uint32_t total = 0;
    const size_t n = sliceNumber < kSlices ? sliceNumber : kSlices;
    for (size_t s = 0; s < n; s++)
    {
        if (masters[at(instr, s)] == master)
        {
            total += weights[at(instr, s)];
        }
    }
    if (total == 0)
    {
        return master;
    }
    uint32_t x = r % total;
    for (size_t s = 0; s < n; s++)
    {
        if (masters[at(instr, s)] == master)
        {
            const uint32_t w = weights[at(instr, s)];
            if (x < w)
            {
                return static_cast<uint8_t>(s);
            }
            x -= w;
        }
    }
    return master; // weights changed under us (an edit in the main loop): play the master
}

int8_t pick(size_t instr, int8_t note, uint8_t sliceNumber, int8_t firstNote)
{
    if (!hasGroups(instr) || sliceNumber == 0)
    {
        return note;
    }
    // CE's own note-to-slice mapping (play_memory_beat_slice.cpp).
    size_t slice;
    if (note < firstNote)
        slice = 0;
    else if (note > firstNote + sliceNumber - 1)
        slice = sliceNumber - 1;
    else
        slice = static_cast<size_t>(note - firstNote);
    if (slice >= kSlices || masters[at(instr, slice)] != slice)
    {
        return note; // not a master: CE plays it
    }
    // xorshift32
    uint32_t x = rngState;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rngState = x;
    const uint8_t chosen = draw(instr, static_cast<uint8_t>(slice), sliceNumber, x);
    return static_cast<int8_t>(firstNote + chosen);
}

} // namespace wr2
} // namespace mods

#endif // MT_HAS_WR2
