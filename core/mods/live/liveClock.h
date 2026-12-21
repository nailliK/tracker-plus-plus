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

// A bar: 16 steps.
constexpr uint32_t kBarTicks = 16 * kStepTicks;
// The engine's ticks are an int32_t. Past this many since the first bar line the clock moves its bar on by
// kRebaseTicks, a whole number of bars: the engine sees a jump back to the same place in a bar, and starts its
// patterns again there (every 64 h at 120 BPM, every 9.7 h at 800, without a Stop).
constexpr uint32_t kRebaseAt = 1u << 30;
constexpr uint32_t kRebaseTicks = kRebaseAt / kBarTicks * kBarTicks;

// The sequencer after its work for a block.
struct Sequence
{
    bool playing;
    bool external; // it counts an external clock's pulses
    uint32_t timer;
    uint8_t pos; // the step it plays (player.globalPos: forward from the step Play started at, whatever track 1 does)
};

// The sequencer's position as the engine wants it (tc::Transport::ticks and pulse), a block at a time. No CE in it:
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
    // starts again from there. They step back at a Play only (and by kRebaseTicks past kRebaseAt).
    // With an external clock: where its last pulse began (the sequencer counts a pulse's 96 ticks at once, as it
    // arrives), the same until the next one; before the first, a pulse before the first bar line.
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
            pulseTicks = 0;
            return 0;
        }
        pulseTicks = s.external ? kPulseTicks : 0;
        const uint32_t steps = (s.timer - 1) / kStepTicks; // since Play
        // CE's timer runs over after 2^32 ticks (258 h at 120 BPM): that is no Play
        const bool wrapped = timer >= 0xFFFF0000u && s.timer < 0x10000u;
        // Play while playing: the timer went down, or it is still in its first step, but from another one.
        if (!playing || (s.timer < timer && !wrapped) || (steps == 0 && s.pos != from))
        {
            events |= kPlayed;
            playing = true;
            from = static_cast<uint8_t>(s.pos - steps);
            bar = firstBarTick(from) + (s.external ? 0 : kStepNoteTicks);
            if (s.external)
            {
                // no pulse yet (or Live came on mid-song): the last pulse's start; pulses already counted at this
                // Play: from the first one, the rest come with the next pulse
                at = first || s.timer == 1 ? s.timer - kPulseTicks : 1;
            }
            else
            {
                at = first ? s.timer : 1;
            }
            timer = s.timer;
        }
        else if (s.timer != timer)
        {
            at = s.external ? s.timer - kPulseTicks : timer; // where this pulse, or this block, started
            timer = s.timer;
        }
        if (static_cast<int32_t>(at - bar) >= static_cast<int32_t>(kRebaseAt))
        {
            bar += kRebaseTicks;
        }
        return static_cast<int32_t>(at - bar);
    }

    // The ticks of a pulse after the last block(): kPulseTicks with an external clock, 0 with the internal one.
    int32_t pulse() const { return pulseTicks; }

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
    uint32_t at = 0;    // the timer where the ticks of this block (or of the last pulse) begin
    uint32_t bar = 0;   // the timer at the first bar line (later ones: kRebaseAt)
    int32_t pulseTicks = 0;
    uint8_t from = 0; // the step Play started from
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

// Every pass during an export, which stops the audio interrupt's own block: the first time, Live's notes end and the
// sample tracks are given back as the song had them. exportOver(): every pass outside one.
void stopForExport();
void exportOver();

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
