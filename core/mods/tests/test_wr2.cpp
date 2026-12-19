// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Host tests for Slice Weighted Random (wr2): group edits keep each group at 100 %, the record
// round-trips and refuses damage, and pick() follows the weights, leaves members and ungrouped
// slices alone and falls back when a group can't play. Build and run with `make -C core/mods/tests`.

#include "modsStore.h"
#include "wr2.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

using namespace mods;
using namespace mods::wr2;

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

constexpr int8_t kFirst = 0; // any FIRST_BEAT_SLICE_NOTE: the mapping is relative to it

int groupTotal(size_t instr, size_t master)
{
    int t = 0;
    for (size_t s = 0; s < kSlices; s++)
    {
        if (masterOf(instr, s) == master)
        {
            t += weightOf(instr, s);
        }
    }
    return t;
}

void testEdits()
{
    clearAll();
    check(!hasGroups(3), "no groups at first");
    check(createGroup(3, 4), "group at slice 4");
    check(hasGroups(3) && isMaster(3, 4) && weightOf(3, 4) == 100, "master at 100 %");
    check(!createGroup(3, 4), "a slice already grouped can't start a group");
    check(!setWeight(3, 4, 50), "a group of one stays at 100 %");

    check(addMember(3, 4, 5), "member 5");
    check(weightOf(3, 5) == kNewMemberWeight && weightOf(3, 4) == 90, "new member 10 %, master 90 %");
    check(addMember(3, 4, 6), "member 6");
    check(groupTotal(3, 4) == 100 && groupSize(3, 4) == 3, "three slices adding up to 100");
    check(!addMember(3, 5, 7), "a member isn't a master");
    check(!addMember(3, 4, 5), "already in the group");

    check(setWeight(3, 4, 60), "master to 60");
    check(weightOf(3, 4) == 60 && groupTotal(3, 4) == 100, "60 and the rest make 100");
    check(setWeight(3, 6, 10), "member 6 to 10");
    check(weightOf(3, 6) == 10 && groupTotal(3, 4) == 100, "still 100");
    check(setWeight(3, 5, 100) && weightOf(3, 4) == 0 && weightOf(3, 6) == 0, "one at 100, others 0");
    check(setWeight(3, 5, 40) && groupTotal(3, 4) == 100 && weightOf(3, 4) == weightOf(3, 6),
          "from all-zero, the rest shared evenly");
    check(setWeight(3, 5, 250) && weightOf(3, 5) == 100, "weight clamped to 100");
    check(setWeight(3, 5, -4) && weightOf(3, 5) == 0 && groupTotal(3, 4) == 100, "clamped to 0");

    check(remove(3, 6), "member 6 out");
    check(masterOf(3, 6) == kNone && groupTotal(3, 4) == 100 && groupSize(3, 4) == 2,
          "its weight shared out");
    check(createGroup(3, 10) && addMember(3, 10, 11) && groupCount(3) == 2, "a second group");
    check(remove(3, 4), "master 4 takes its group away");
    check(masterOf(3, 5) == kNone && masterOf(3, 4) == kNone && hasGroups(3), "group 4 gone, 10 stays");
    check(remove(3, 10) && !hasGroups(3), "last group gone: mask bit clear");
    check(!remove(3, 10), "nothing to remove");

    check(createGroup(47, 47) && hasGroups(47) && !hasGroups(46), "instrument 47's bit is its own");
    check(clearInstrument(47) && !hasGroups(47), "clearInstrument");
    check(!createGroup(48, 0) && !createGroup(0, 48), "out of range refused");
}

void testRounding()
{
    clearAll();
    createGroup(0, 0);
    for (size_t s = 1; s < 7; s++)
    {
        addMember(0, 0, s);
    }
    check(groupTotal(0, 0) == 100, "seven slices still make 100");
    for (int w = 0; w <= 100; w += 7)
    {
        setWeight(0, 3, w);
        check(groupTotal(0, 0) == 100 && weightOf(0, 3) == w, "100 at weight " + std::to_string(w));
    }
}

void testLimit()
{
    clearAll();
    size_t made = 0;
    for (size_t i = 0; i < kInstruments; i++)
    {
        for (size_t s = 0; s < kSlices; s++)
        {
            if (s == 0 ? createGroup(i, 0) : addMember(i, 0, s))
            {
                made++;
            }
        }
    }
    check(made == kMaxGrouped && groupedCount() == kMaxGrouped, "stops at kMaxGrouped");
}

void testRecord()
{
    clearAll();
    createGroup(2, 1);
    addMember(2, 1, 3);
    addMember(2, 1, 8);
    setWeight(2, 3, 33);
    createGroup(40, 20);
    std::vector<uint8_t> buf(2 + kMaxGrouped * kEntrySize);
    const uint16_t len = toRecord(buf.data(), buf.size());
    check(len == 2 + 4 * kEntrySize, "four grouped slices, 18 bytes");
    const uint8_t w3 = weightOf(2, 3), w1 = weightOf(2, 1), w8 = weightOf(2, 8);

    clearAll();
    check(fromRecord(buf.data(), len), "record back");
    check(isMaster(2, 1) && masterOf(2, 3) == 1 && masterOf(2, 8) == 1 && isMaster(40, 20),
          "groups back");
    check(weightOf(2, 3) == w3 && weightOf(2, 1) == w1 && weightOf(2, 8) == w8, "weights back");
    check(hasGroups(2) && hasGroups(40) && !hasGroups(3), "mask rebuilt");

    std::vector<uint8_t> bad = buf;
    bad[0] = 9;
    check(!fromRecord(bad.data(), len) && groupedCount() == 0, "wrong count refused, tables empty");
    bad = buf;
    bad[2 + 3] = 101;
    check(!fromRecord(bad.data(), len) && groupedCount() == 0, "weight over 100 refused");
    bad = buf;
    // An entry naming a master that isn't one: the entry for slice 3 points at slice 8.
    for (size_t k = 0; k < 4; k++)
    {
        uint8_t* e = bad.data() + 2 + k * kEntrySize;
        if (e[0] == 2 && e[1] == 3)
        {
            e[2] = 8;
        }
    }
    check(!fromRecord(bad.data(), len) && groupedCount() == 0, "member of a non-master refused");
    check(!fromRecord(nullptr, 0) && groupedCount() == 0, "no record: no groups");

    // Through a Store, as mods.bin keeps it.
    fromRecord(buf.data(), len);
    std::vector<uint8_t> image(4096);
    Store st(image.data(), image.size(), "MTPJ");
    check(store(st), "stored");
    clearAll();
    load(st);
    check(isMaster(2, 1) && weightOf(2, 3) == w3, "loaded from the store");
    clearAll();
    check(store(st), "no groups stored");
    check(st.find(kRecord, nullptr, nullptr) == nullptr, "an empty set removes the record");
}

void testPick()
{
    clearAll();
    seed(12345);
    // Instrument 5, 16 slices: group 2 = {2: 60, 9: 30, 12: 10}.
    createGroup(5, 2);
    addMember(5, 2, 9);
    addMember(5, 2, 12);
    setWeight(5, 2, 60);
    setWeight(5, 9, 30); // the master and 12 rescaled to share 70: 52 and 18
    check(weightOf(5, 9) == 30 && groupTotal(5, 2) == 100, "member at 30, group at 100");
    const double p2 = weightOf(5, 2) / 100.0, p9 = weightOf(5, 9) / 100.0, p12 = weightOf(5, 12) / 100.0;

    const int n = 100000;
    int hits[kSlices] = {};
    for (int k = 0; k < n; k++)
    {
        const int8_t note = pick(5, kFirst + 2, 16, kFirst);
        hits[note - kFirst]++;
    }
    auto near = [&](int slice, double p) { return std::fabs(hits[slice] / double(n) - p) < 0.01; };
    check(near(2, p2) && near(9, p9) && near(12, p12), "draws follow the weights within 1 %");
    check(hits[2] + hits[9] + hits[12] == n, "only the group's slices");

    check(pick(5, kFirst + 9, 16, kFirst) == kFirst + 9, "a member plays itself");
    check(pick(5, kFirst + 3, 16, kFirst) == kFirst + 3, "an ungrouped slice plays itself");
    check(pick(6, kFirst + 2, 16, kFirst) == kFirst + 2, "another instrument: untouched");

    // Fewer slices now (the sample re-sliced): members past the count are never drawn.
    bool past = false;
    for (int k = 0; k < 2000; k++)
    {
        past |= pick(5, kFirst + 2, 10, kFirst) == kFirst + 12;
    }
    check(!past, "member 12 not drawn with 10 slices");
    check(pick(5, kFirst + 2, 2, kFirst) == kFirst + 2, "master past the count: the note as it was");

    // A group whose weights are all on members past the count: the master plays.
    setWeight(5, 12, 100);
    check(pick(5, kFirst + 2, 10, kFirst) == kFirst + 2, "no weight left: the master");
    check(draw(5, 2, 16, 0) == 12, "draw walks to the weighted slice");
}

} // namespace

int main()
{
    testEdits();
    testRounding();
    testLimit();
    testRecord();
    testPick();
    printf("wr2: %d checks, %d failed\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
