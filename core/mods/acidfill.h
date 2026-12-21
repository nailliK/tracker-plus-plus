// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Acid Fill: a Pattern button that generates an acid line (notes, velocities, gates, octaves) from a
// seed, after the generator of Skinnerbox's TimeSting (Time & Timbre pack, Max for Live). Design:
// docs/mt/ACIDFILL_DESIGN.md; reference model: tools/docs/acidfill_model.py.
//
// This header is the generator on plain numbers (no CE types), host-tested against the model's vectors
// (tools/docs/acidfill_vectors.py): what a set of settings generates, and the notes' `zl group`
// leftovers that carry over to the next Generate. Everything runs in the main loop.
//
// Off: the button isn't there.

#ifndef MODS_ACIDFILL_H_
#define MODS_ACIDFILL_H_

#include "mods.h"

#if MT_HAS_ACIDFILL

#include <cstdint>

namespace mods
{
namespace acidfill
{

constexpr uint8_t kMaxSteps = 128;               // the Tracker's longest pattern
constexpr uint8_t kMaxCarry = kMaxSteps - 1;     // the notes' group never holds a full line

struct Settings
{
    uint16_t seed = 0;
    uint8_t type = 15;       // 0-15: how many (step, home note) pairs the line gets
    uint8_t density = 16;    // 1-16: which row of velocity, gate and octave
    uint8_t variations = 0;  // 0-16: substitutions in the notes
    uint8_t length = 16;     // 1-128
    int8_t pitch = 0;        // steps()'s
    uint8_t shift = 0;       // steps()'s
    uint8_t carryCount = 0;  // the note group's leftovers this seed was generated WITH (carry-in)
    uint8_t carry[kMaxCarry] = {};
};

struct Tables
{
    uint8_t note[kMaxSteps];  // 0-16
    uint8_t vel[kMaxSteps];   // 0 (rest), 80, 110
    uint8_t gate[kMaxSteps];  // 30, 70, 100 (step 1 only), 127
    int8_t oct[kMaxSteps];    // -2..+2
};

// One Generate: the Density row of the four tables, s.length steps (only those are written), and the
// note group's leftovers after it (carryOut has kMaxCarry room) for the next Generate.
void generate(const Settings& s, Tables& out, uint8_t* carryOut, uint8_t& carryOutCount);

constexpr int8_t kNoteEmpty = -1;  // STEP_NOTE_EMPTY
constexpr int8_t kNoteOff = -4;    // STEP_NOTE_OFF_DEFAULT

// One Tracker step: note (0-127, kNoteEmpty or kNoteOff), the Volume FX and Gate Length FX values (-1: none)
// and whether the step has a Glide FX.
struct Step
{
    int8_t note;
    int8_t volume;
    int8_t gate;
    bool glide;
};

// The tables as Tracker steps (the design's "How it becomes Tracker steps"): s.length steps into out. The scale
// is its 12-bit mask (bit 0 = the root, core/source/scales.h's scaleDef); root is the project's root note
// (only root % 12 counts); s.pitch moves in scale steps, s.shift rotates the tables first.
void steps(const Tables& t, const Settings& s, uint8_t root, uint16_t scaleMask, Step* out);

} // namespace acidfill
} // namespace mods

#endif // MT_HAS_ACIDFILL

#endif // MODS_ACIDFILL_H_
