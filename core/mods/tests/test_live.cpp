// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
//
// Host tests for Live mode's clock (core/mods/live/liveClock.h): the engine's position from the sequencer's
// timer. The sequencer here counts as CE's does; the real one is in tools/emu/test_live.py.

#include "live/liveClock.h"
#include "live/livePlayer.h"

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
            int64_t before = -1000000;
            while (steps < 40)
            {
                s.block(step);
                const int64_t t = c.block(s.now());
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
            const int64_t a = all.block(s.now());
            if (b < 1234)
            {
                continue;
            }
            const int64_t l = late.block(s.now());
            check(b == 1234 ? l - a >= 0 && l - a <= 17 : l == a || b == 1235, "joined at block 1234: the same bars");
        }
        CHECK(late.takeEvents() == Clock::kPlayed);
    }
}

// Pulses of 96 ticks: nothing is due before the first one, and each pulse's ticks are where it began, held until the
// next one, with Transport::pulse 96 (0 on the internal clock).
void externalClock()
{
    FakeSequencer s;
    s.external = true;
    Clock c;
    c.block(s.now());
    CHECK(c.pulse() == 0); // stopped
    s.play(0);
    for (int b = 0; b < 20; b++)
    {
        s.count(0);
        check(c.block(s.now()) == -kPulseTicks, "external clock, before the first pulse: a pulse before the bar line");
        check(c.pulse() == kPulseTicks, "external clock: pulses of 96 ticks");
    }
    int64_t before = -1000;
    for (int b = 0; b < 7 * 400; b++)
    {
        s.count(b % 7 == 0 ? 96 : 0);
        const int64_t t = c.block(s.now());
        check(t == (b / 7) * 96, "external clock: the pulse's own tick, held until the next");
        check(t >= before, "external clock: never steps back");
        before = t;
    }
    // two pulses in one block: where the last one began
    s.count(192);
    CHECK(c.block(s.now()) == 400 * 96 + 96);
    CHECK(c.takeEvents() == Clock::kPlayed);
    // the clock stops without a Stop: the position stands
    for (int b = 0; b < 700; b++)
    {
        s.count(0);
        check(c.block(s.now()) == 400 * 96 + 96, "external clock stopped: the position stands");
    }
    // Start and the first pulse in one block (and a compensation pulse): from the first pulse's start
    s.play(0);
    s.count(192);
    CHECK(c.block(s.now()) == 0 && c.takeEvents() == Clock::kPlayed);
    s.count(96);
    CHECK(c.block(s.now()) == 192);
    // from step 5: the first bar line 11 steps on, with no 12 of CE's (they fall into the pulse)
    s.play(5);
    s.count(0);
    CHECK(c.block(s.now()) == 1 - kPulseTicks - static_cast<int32_t>(firstBarTick(5)));
    // Live on while the song plays: the last pulse's start
    Clock late;
    s.count(96 * 10);
    CHECK(late.block(s.now()) == static_cast<int32_t>(1 + 96 * 9) - static_cast<int32_t>(firstBarTick(5)));
    CHECK(late.pulse() == kPulseTicks && late.takeEvents() == Clock::kPlayed);
    // back on the internal clock
    s.external = false;
    s.play(0);
    s.block(15);
    CHECK(c.block(s.now()) == -12 && c.pulse() == 0);
}

// A song that plays for days without a Stop: the ticks never step back, and the sequencer's timer running over is no Play.
void longPlay()
{
    for (const bool external : { false, true })
    {
        FakeSequencer s;
        s.external = external;
        Clock c;
        c.block(s.now());
        s.play(0);
        c.block(s.now());
        c.takeEvents();
        int64_t before = c.block(s.now());
        int backs = 0, wrong = 0;
        // 2^33 + 10^7 ticks in blocks of about a million, of 89 where the timer runs over as CE's does, and with it
        // in its first step again while CE's step is another
        uint64_t total = 1; // the timer, not run over
        while (total < (1ull << 33) + 10000000)
        {
            const uint64_t was = total;
            const uint64_t over = total >> 32 << 32;
            const bool nearOver = total + 3000000 > over + (1ull << 32) || (over && total < over + 3000000);
            total += nearOver ? 89 : 1000003; // a block at 800 BPM where the timer runs over
            s.timer = static_cast<uint32_t>(total);
            Sequence seq = s.now();
            seq.pos = static_cast<uint8_t>(s.from + (total - 1) / kStepTicks); // CE's step goes on past the run-over
            const int64_t t = c.block(seq);
            // where the block (internal) or the pulse (external) began, from the first bar line
            const int64_t want = external ? static_cast<int64_t>(total) - kPulseTicks - 1 : static_cast<int64_t>(was) - 13;
            backs += t < before;
            wrong += t != want;
            before = t;
        }
        const std::string what = external ? "external clock" : "internal clock";
        check(c.takeEvents() == 0, what + ": 2^33 ticks without a Stop, no Play");
        check(wrong == 0, what + ": the ticks count on past each time CE's timer runs over");
        check(backs == 0, what + ": they never step back (" + std::to_string(backs) + ")");
    }
}

// A Live note's cents on top of the instrument's Fine Tune, whole semitones past +-100 into the note.
void fineTune()
{
    auto is = [](Pitch p, int note, int cents) { return p.note == note && p.cents == cents; };
    CHECK(is(addFineTune(60, 60, 10), 60, 70));
    CHECK(is(addFineTune(60, 0, 10), 60, 10));
    CHECK(is(addFineTune(60, 60, 40), 60, 100));
    CHECK(is(addFineTune(60, 60, 45), 61, 5));
    CHECK(is(addFineTune(60, 60, -50), 60, 10));
    CHECK(is(addFineTune(60, -60, -45), 59, -5));
    CHECK(is(addFineTune(60, -60, 45), 60, -15));
    CHECK(is(addFineTune(60, 100, 50), 61, 50));
    CHECK(is(addFineTune(60, -100, -50), 59, -50));
    CHECK(is(addFineTune(0, -60, -45), 0, -5));
    CHECK(is(addFineTune(120, 60, 45), 120, 5));
    CHECK(is(addFineTune(60, 60, 45, false), 60, 100));
    CHECK(is(addFineTune(60, -60, -45, false), 60, -100));
}

} // namespace

int main()
{
    bars();
    sameBlockAsTheSong();
    playAndStop();
    joins();
    externalClock();
    longPlay();
    fineTune();
    printf("%d checks, %d failures\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
