// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode's clock: in the audio interrupt, right after the sequencer's own work for the block, the
// engine gets the sequencer's position and plays what is due (tl::Runtime::tick). Play, Stop and synth
// overload are noted here, in DTCM, and told to the editor by the main loop (live.cpp's update()).

#ifndef MODS_LIVE_LIVECLOCK_H_
#define MODS_LIVE_LIVECLOCK_H_

#include "modsBuild.h"

#if MT_HAS_LIVE

#include <cstdint>

namespace mods
{
namespace live
{

// The sequencer's timer (Sequencer::getSeqTimer): 1 at Play, 0 after Stop, 576 a step.
constexpr uint32_t kStepTicks = 576;

// The timer at the first bar line (16 steps) at or after Play from `fromStep`.
constexpr uint32_t firstBarTick(uint8_t fromStep)
{
    return 1u + ((16u - fromStep % 16u) % 16u) * kStepTicks;
}

// CE plays a step's notes when its timer has counted 12 ticks past the step's start (tick_uStep's
// timerTicks % 12 == 1). With an external clock those 12 fall into the clock's own pulse.
constexpr uint32_t kStepNoteTicks = 12;
// An external clock's pulse: its ticks are counted at once, when it arrives.
constexpr int32_t kPulseTicks = 96;

// The sequencer after its work for a block.
struct Sequence
{
    bool playing;
    bool external; // it counts an external clock's pulses
    uint32_t timer;
    uint8_t pos; // track 1's step
};

// The sequencer's position as the engine wants it (tc::Transport::ticks), a block at a time. No CE in it:
// core/mods/tests/test_live.cpp.
class Clock
{
  public:
    enum : uint8_t
    {
        kPlayed = 1,
        kStopped = 2,
    };

    // Live goes on: the sequencer may be playing already.
    void reset() { *this = Clock(); }

    // The ticks since the first bar line at the block's start, before it negative; 0 while stopped. Every Play
    // starts again from there. They step back at a Play only.
    int32_t block(const Sequence& s)
    {
        const bool first = !seen;
        seen = true;
        if (!s.playing)
        {
            if (playing)
            {
                events |= kStopped;
            }
            playing = false;
            return 0;
        }
        const uint32_t steps = (s.timer - 1) / kStepTicks; // since Play
        // Play while playing: the timer went down, or it is still in its first step, but from another one.
        if (!playing || s.timer < timer || (steps == 0 && s.pos != from))
        {
            events |= kPlayed;
            playing = true;
            from = static_cast<uint8_t>(s.pos - steps);
            bar = static_cast<int32_t>(firstBarTick(from) + (s.external ? 0 : kStepNoteTicks));
            timer = first ? s.timer : 1;
            // Before the external clock's first pulse the first bar line isn't due yet.
            at = first ? static_cast<int32_t>(s.timer) : 1 - kPulseTicks;
        }
        if (s.timer != timer)
        {
            at = static_cast<int32_t>(timer); // where this block (or this pulse) started
            timer = s.timer;
        }
        return at - bar;
    }

    bool isPlaying() const { return playing; }
    // kPlayed, kStopped: what happened since the last call. Not while block() can run.
    uint8_t takeEvents()
    {
        const uint8_t e = events;
        events = 0;
        return e;
    }

  private:
    uint32_t timer = 0; // after the last block
    int32_t at = 0;     // before the last ticks were counted
    int32_t bar = 0;    // the first bar line
    uint8_t from = 0;   // the step Play started from
    uint8_t events = 0;
    bool playing = false;
    bool seen = false; // block() has run since reset()
};

#if !defined(MT_HOST_TEST)
// Audio interrupt, after Sequencer::tick() (Tracker.cpp): the engine's part of the block. Nothing unless Live is
// on. An export counts as Stop: the song renders alone.
void audioBlock();

// Audio interrupt (synth_PolySynth.cpp): the synths took too long and are silent for a while.
void synthOverloaded();

// -- main loop --
void resetClock(); // before Live goes on

// An export has begun, which stops the audio interrupt's own block: Live's notes end now.
void stopForExport();

struct ClockEvents
{
    uint8_t transport; // Clock::kPlayed, kStopped
    bool playing;
    bool overload;
};
ClockEvents takeClockEvents();
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE

#endif /* MODS_LIVE_LIVECLOCK_H_ */
