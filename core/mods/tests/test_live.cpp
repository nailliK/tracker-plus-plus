// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
//
// Host tests for Live mode's clock (core/mods/live/liveClock.h): the engine's position from the sequencer's
// timer. The sequencer here counts as CE's does; the real one is in tools/emu/test_live.py.

#include "live/liveClock.h"

#include <cstdio>
#include <string>

using namespace mods::live;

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
#define CHECK(x) check((x), #x)

// CE's counting: play() sets the timer to 1, each tick adds one, a step's notes sound at 13, 589, ...
struct FakeSequencer
{
    bool playing = false, external = false;
    uint32_t timer = 0;
    uint8_t from = 0;
    double due = 0;
    int stepPlayed = -1; // in this block

    void play(uint8_t step)
    {
        playing = true;
        timer = 1;
        from = step;
        due = 0;
    }
    void stop()
    {
        playing = false;
        timer = 0;
    }
    void count(uint32_t ticks)
    {
        stepPlayed = -1;
        for (; playing && ticks > 0; ticks--)
        {
            timer++;
            if (timer % kStepTicks == 13)
            {
                stepPlayed = static_cast<int>(timer / kStepTicks);
            }
        }
    }
    void block(double ticks) // the internal clock
    {
        due += ticks;
        const auto whole = static_cast<uint32_t>(due);
        due -= whole;
        count(whole);
    }
    Sequence now() const
    {
        return { playing, external, timer, static_cast<uint8_t>(from + (timer ? (timer - 1) / kStepTicks : 0)) };
    }
};

double ticksPerBlock(double bpm)
{
    return bpm / 240 * 9216 * 128 / 44100;
}

void bars()
{
    CHECK(firstBarTick(0) == 1);
    CHECK(firstBarTick(5) == 1 + 11 * 576);
    CHECK(firstBarTick(16) == 1);
    CHECK(firstBarTick(63) == 1 + 576);
}

// Every step of the first bars is due in the engine (tick <= step < tick + a block's ticks) in the block CE plays it.
void sameBlockAsTheSong()
{
    for (double bpm : { 40.0, 120.0, 138.0, 333.0, 800.0 })
    {
        for (int from : { 0, 5, 15, 16, 63 })
        {
            FakeSequencer s;
            Clock c;
            c.block(s.now());
            s.play(static_cast<uint8_t>(from));
            const double step = ticksPerBlock(bpm);
            const int bar = (16 - from % 16) % 16; // steps before the first bar line
            int steps = 0, wrong = 0, off = 0;
            int32_t before = -1000000;
            while (steps < 40)
            {
                s.block(step);
                const int32_t t = c.block(s.now());
                off += t < before;
                before = t;
                if (s.stepPlayed >= 0)
                {
                    const int32_t due = (s.stepPlayed - bar) * 576;
                    wrong += !(t <= due + 1 && due < t + step + 1); // a tick of rounding
                    steps++;
                }
            }
            const std::string what = std::to_string(bpm) + " bpm from step " + std::to_string(from);
            check(wrong == 0, what + ": due in the block CE plays the step (" + std::to_string(wrong) + ")");
            check(off == 0, what + ": never steps back");
        }
    }
}

void playAndStop()
{
    FakeSequencer s;
    Clock c;
    CHECK(c.block(s.now()) == 0 && c.takeEvents() == 0 && !c.isPlaying());
    s.play(0);
    s.block(15);
    CHECK(c.block(s.now()) == -12);
    CHECK(c.isPlaying() && c.takeEvents() == Clock::kPlayed && c.takeEvents() == 0);
    s.block(15);
    CHECK(c.block(s.now()) == 3 && c.takeEvents() == 0);
    s.stop();
    CHECK(c.block(s.now()) == 0 && !c.isPlaying() && c.takeEvents() == Clock::kStopped);
    CHECK(c.block(s.now()) == 0 && c.takeEvents() == 0);
    // Stop and Play between two blocks, and Play while playing: a new Play each time
    s.play(0);
    s.block(15);
    c.block(s.now());
    for (int i = 0; i < 100; i++)
    {
        s.block(15);
        c.block(s.now());
    }
    c.takeEvents();
    s.play(5);
    s.block(15);
    CHECK(c.block(s.now()) == 1 - static_cast<int32_t>(firstBarTick(5)) - 12);
    CHECK(c.takeEvents() == Clock::kPlayed);
    // again from another step before the timer has shown it
    s.play(0);
    s.block(15);
    CHECK(c.block(s.now()) == -12 && c.takeEvents() == Clock::kPlayed);
    // Play, Stop between two looks of the main loop
    s.stop();
    c.block(s.now());
    s.play(0);
    s.block(15);
    c.block(s.now());
    CHECK(c.takeEvents() == (Clock::kPlayed | Clock::kStopped) && c.isPlaying());
}

// Live goes on while the song plays: on the grid it would have had from Play.
void joins()
{
    for (int from : { 0, 5 })
    {
        FakeSequencer s;
        Clock all, late;
        s.play(static_cast<uint8_t>(from));
        all.block(s.now());
        for (int b = 0; b < 2000; b++)
        {
            s.block(15.37);
            const int32_t a = all.block(s.now());
            if (b < 1234)
            {
                continue;
            }
            const int32_t l = late.block(s.now());
            check(b == 1234 ? l - a >= 0 && l - a <= 17 : l == a || b == 1235, "joined at block 1234: the same bars");
        }
        CHECK(late.takeEvents() == Clock::kPlayed);
    }
}

// Pulses of 96 ticks: nothing is due before the first one, and each bar line is due with the pulse CE plays it at.
void externalClock()
{
    FakeSequencer s;
    s.external = true;
    Clock c;
    c.block(s.now());
    s.play(0);
    for (int b = 0; b < 20; b++)
    {
        s.count(0);
        CHECK(c.block(s.now()) + 90 < 0); // 800 bpm counts 89 a block
    }
    int32_t before = -1000;
    for (int b = 0; b < 7 * 400; b++)
    {
        s.count(b % 7 == 0 ? 96 : 0);
        const int32_t t = c.block(s.now());
        check(t == (b / 7) * 96, "external clock: the pulse's own tick, held until the next");
        check(t >= before, "external clock: never steps back");
        before = t;
    }
}

} // namespace

int main()
{
    bars();
    sameBlockAsTheSong();
    playAndStop();
    joins();
    externalClock();
    printf("%d checks, %d failures\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
