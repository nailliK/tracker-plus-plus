// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// The most each mod's record in mods.bin takes, for a build that leaves the mod out. Its header has nothing
// then, but a project saved with it still has its record, and mods.bin must fit the store's buffer whole: a
// file that doesn't is taken for a damaged one, and every mod's settings go. A built mod's size comes from the
// mod itself. tests/test_leftout.cpp checks these against the mods.

#ifndef MODS_MODSLEFTOUT_H_
#define MODS_MODSLEFTOUT_H_

#include "modsBuild.h"

#include <cstddef>

namespace mods
{
namespace leftout
{

constexpr size_t humanize = 5;
constexpr size_t swing = 1;
constexpr size_t masterfx = 208;
constexpr size_t synthfx = 582 + (MT_SYNTH_PARTS - 3) * 192;
constexpr size_t pnemqol = 1;
constexpr size_t arpfill = 307;
constexpr size_t acidfill = 135;
constexpr size_t colorsong = 5124;
constexpr size_t tracklen = 4335;
constexpr size_t slicethru = 16;
constexpr size_t resample = 1;
constexpr size_t wr2 = 1022;

} // namespace leftout
} // namespace mods

#endif /* MODS_MODSLEFTOUT_H_ */
