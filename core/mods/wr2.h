// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// wr2 (Slice Weighted Random): on a Beat Slice instrument, slices can be put in groups. A group has
// one master slice and any number of member slices, each with a weight in percent, the group's
// weights adding up to 100. A note on the master plays one slice of its group, chosen at random by
// those weights (the master is a candidate too). A note on a member, or with CE's Slice FX, plays
// that slice as CE does. After Psygoo's WR2 for stock 1.2.0 (TrackerPlus-CT-Web, MIT), written anew
// for CE: no code or data format is shared with it.
//
// The choice is made once per note, in playerEngine's note-on, before the voice's players start:
// both channels of a stereo voice and an LFO retrigger play the same slice.
//
// Memory: the groups (48 instruments x 48 slices, a master byte and a weight byte each) are 4.5 KB
// in SDRAM; the audio interrupt reads them only for an instrument whose bit is set in groupMask
// (8 bytes, DTCM), and keeps a 4-byte random state there.

#ifndef MODS_WR2_H_
#define MODS_WR2_H_

#include "mods.h"

#if MT_HAS_WR2

#include "modsStore.h"

#include <cstddef>
#include <cstdint>

namespace mods
{
namespace wr2
{

constexpr uint8_t kRecord = static_cast<uint8_t>(Mod::wr2) + 1;
constexpr uint8_t kRecordVersion = 1;
constexpr size_t kInstruments = 48; // CE's kSampleInstrumentsCount
constexpr size_t kSlices = 48;      // CE's MAX_SLICE_NUMBER
constexpr uint8_t kNone = 0xFF;     // a slice in no group
constexpr uint8_t kNewMemberWeight = 10;
// Grouped slices a project may have in all, so the record stays under 1 KB of mods.bin.
constexpr size_t kMaxGrouped = 255;

// The record, little-endian: a u16 count, then count entries of 4 bytes: instrument, slice, its
// group's master slice, weight. Only grouped slices are written.
constexpr size_t kEntrySize = 4;
constexpr size_t kMaxRecordSize = 2 + kMaxGrouped * kEntrySize;

// --- Main loop ---------------------------------------------------------------------------------

// Boot: no groups.
void init();

// The project's record in (no groups if it has none or a damaged one).
void load(const Store& store);
// The groups into store's record (removed when there are none). False if it doesn't fit.
bool store(Store& target);

// The record's bytes into the tables, replacing them. False (tables empty) if damaged.
bool fromRecord(const uint8_t* data, uint16_t length);
// The tables' record: its length, written into data (capacity bytes); 0 if it doesn't fit.
uint16_t toRecord(uint8_t* data, size_t capacity);

uint8_t masterOf(size_t instr, size_t slice); // kNone if the slice is in no group
uint8_t weightOf(size_t instr, size_t slice); // 0 if the slice is in no group
bool isMaster(size_t instr, size_t slice);
size_t groupSize(size_t instr, size_t master); // the master included
size_t groupCount(size_t instr);
size_t groupedCount(); // grouped slices, every instrument

// Edits. Each returns true if something changed; the caller then stores the record.
// A new group with this slice as its master, at 100 %. Only for a slice in no group.
bool createGroup(size_t instr, size_t slice);
// The slice joins master's group at kNewMemberWeight %, the others scaled to make 100.
bool addMember(size_t instr, size_t master, size_t slice);
// A member leaves its group, its weight shared out; a master takes its whole group away.
bool remove(size_t instr, size_t slice);
// A member's (or the master's) weight, 0 to 100, the rest of its group scaled to make 100.
bool setWeight(size_t instr, size_t slice, int weight);
// Every group of one instrument, or of all of them.
bool clearInstrument(size_t instr);
void clearAll();

// The project's random state from a seed (main loop; never 0 inside).
void seed(uint32_t value);

// Workspace loaded, after load: the random state seeded from the clock, and the groups of
// instrument slots that are empty dropped (a sample loaded there later starts with none).
void apply();

// --- Audio interrupt ---------------------------------------------------------------------------

// Instruments with at least one group, one bit each; written only by the main loop, a word at a time.
extern volatile uint32_t groupMask[2];

inline bool hasGroups(size_t instr)
{
    return instr < kInstruments && (groupMask[instr >> 5] >> (instr & 31) & 1u) != 0;
}

// A Beat Slice note on instr, firstNote being CE's FIRST_BEAT_SLICE_NOTE: the note to play. A note
// on a master becomes the note of the slice drawn from its group; any other note comes back as it
// is, as does one on a group with no weight or whose master is past sliceNumber. Members past
// sliceNumber are never drawn.
int8_t pick(size_t instr, int8_t note, uint8_t sliceNumber, int8_t firstNote);

// The slice index pick() draws from a random value r, for the tests: the same walk.
uint8_t draw(size_t instr, uint8_t master, uint8_t sliceNumber, uint32_t r);

} // namespace wr2
} // namespace mods

#endif // MT_HAS_WR2

#endif /* MODS_WR2_H_ */
