// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode's stack (liveStack.h) and the engine's start-up check.
//
// The firmware's main loop runs in privileged Thread mode on the MSP, with no RTOS (ResetISR sets
// the MSP and nothing writes CONTROL), so CONTROL.SPSEL is free for this. While it is set:
//  - an interrupt stacks its frame (32 B, or 104 B with the FPU's extended frame) on the PSP, i.e.
//    on this stack, below whatever the engine is using, then runs on the MSP as always. A frame
//    stacked during the engine's deepest call can land in the guard: that is reported as overflow.
//  - the fault handlers pick the frame by EXC_RETURN bit 2 (MSP or PSP), so they find it here.

#include "liveStack.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstring>
#include <new>

#include "Platform.h"
#include "Tracker.h"
#include "runtime.h"
#include "selftest.h"

// Switches the thread to the PSP at top, calls fn(arg) there, and switches back. Thumb-2, in flash
// (.text). The MSP keeps r4 and lr only; the frame the interrupts stack goes to the PSP while fn
// runs. CONTROL is read again on the way back, as fn's FPU use may have set FPCA: only SPSEL is
// cleared. Interrupts stay enabled: each MSR leaves a consistent state (PSP first, then SPSEL), and
// the ISBs make the instructions after them use the new stack pointer.
extern "C" __attribute__((naked, noinline, used)) void modsLiveSwitchStack(void (* /*fn: r0*/)(void*), void* /*arg: r1*/, uint8_t* /*top: r2*/)
{
    asm volatile(".syntax unified\n"
                 "push {r4, lr}\n"
                 "msr psp, r2\n"
                 "mrs r4, control\n"
                 "orr r4, r4, #2\n"
                 "msr control, r4\n"
                 "isb\n"
                 "mov r4, r0\n"
                 "mov r0, r1\n"
                 "blx r4\n"
                 "mrs r4, control\n"
                 "bic r4, r4, #2\n"
                 "msr control, r4\n"
                 "isb\n"
                 "pop {r4, pc}\n");
}

namespace mods
{
namespace live
{

constexpr uint8_t kPaint = 0xA5;

// The deepest stack each self-test pattern used, for the rig and the plan's figures (DTCM).
uint32_t selfTestStack[tl::kSelfTestPatternCount];

namespace
{

bool painted; // DTCM (.bss): the guard and the stack hold the paint
bool stopped; // the guard was written once: nothing runs on the stack again
uint32_t peak; // the deepest seen before a repaint (selfTest repaints between patterns)

void paint()
{
    memset(memory::stackBase(), kPaint, memory::kGuardBytes + memory::kStackBytes);
    painted = true;
}

bool guardTouched()
{
    // by words: this runs in every main-loop pass
    const uint32_t* g = reinterpret_cast<const uint32_t*>(memory::stackBase());
    for (size_t i = 0; i < memory::kGuardBytes / sizeof(uint32_t); i++)
    {
        if (g[i] != kPaint * 0x01010101u)
        {
            return true;
        }
    }
    return false;
}

size_t scan()
{
    const uint8_t* s = memory::stackBase() + memory::kGuardBytes;
    size_t untouched = 0;
    while (untouched < memory::kStackBytes && s[untouched] == kPaint)
    {
        untouched++;
    }
    return memory::kStackBytes - untouched;
}

} // namespace

StackResult callOnStack(void (*fn)(void*), void* arg)
{
    if (stopped)
    {
        return StackResult::stopped;
    }
    if (!painted)
    {
        paint();
    }
    modsLiveSwitchStack(fn, arg, memory::stackTop());
    if (guardTouched())
    {
        stopped = true;
        return StackResult::overflow;
    }
    return StackResult::ok;
}

size_t stackHighWater()
{
    if (!painted)
    {
        return 0;
    }
    const size_t now = scan();
    return now > peak ? now : peak;
}

void resetStack()
{
    painted = false;
    stopped = false;
    peak = 0;
    for (uint32_t& s : selfTestStack)
    {
        s = 0;
    }
}

uint32_t microsNow()
{
    return Tracker::getInstance()->getPlatform()->getTimer()->micros();
}

// -- the start-up check ----------------------------------------------------------------------------

namespace
{

// The project as the check sees it: instruments bd and sn, no synths. Counts the notes it is given.
// A local of runPattern, so on Live mode's stack: 128 B of DTCM less than a global (the dev console took 512 B).
struct StubHost final : tl::LiveHost, tl::VoiceSink, tl::RuntimeEvents
{
    tl::SynthState none;
    uint32_t notes;

    constexpr StubHost() : none{}, notes(0) {} // constant: no static constructor

    int instrumentCount() const override { return 2; }
    tc::InstrumentInfo instrument(int i) const override
    {
        return tc::InstrumentInfo{true, tc::InstrKind::OneShot, 0, i == 0 ? "bd.wav" : "sn.wav"};
    }
    uint8_t volumeStep(int, float) const override { return 50; }
    int synthSlots() const override { return 0; }
    int patchCount() const override { return 0; }
    bool patch(int, const char*&, const char*&, int&) const override { return false; }
    const tl::SynthState& synth(int) const override { return none; }
    void startLoad(int, int, int) override {}
    void start(const tl::NoteStart&) override { notes++; }
    void stop(bool, int, uint32_t) override {}
    void dropped(int, char) override {}
    void slotChanged(int, const tl::SlotStatus&) override {}
    void synthChanged(int, bool, const char*) override {}
    void warn(const char*, int, const char*, int) override {}
    void lit(int, uint32_t, tc::SrcRange, uint32_t, uint32_t) override {}
};

constexpr int kTracks = 8;
constexpr int kCycles = 4;
constexpr float kRate = static_cast<float>(tl::kTrackerPlusProfile.rateNum) / tl::kTrackerPlusProfile.rateDen;
constexpr float kBpm = 138.0f;             // of the fake sequencer: the engine's usual 0.575 cycles a second
constexpr int kTicksPerUpdate = 16;        // 46 ms of blocks a main-loop pass; the scheduler looks 250 ms ahead

struct Job
{
    int pattern;
    bool ok;
    uint32_t evalUs, updateUs;
    uint32_t notes;
    char msg[sizeof(SelfTestReport::reason)]; // why not ok
};

// "pattern N: " then the engine's text on one line (control characters become spaces), cut to fit.
void setReason(char* out, size_t size, int pattern, const char* text)
{
    size_t n = 0;
    const char* head = "pattern ";
    for (; *head && n + 1 < size; head++)
    {
        out[n++] = *head;
    }
    if (n + 1 < size)
    {
        out[n++] = static_cast<char>('1' + pattern); // the patterns are numbered from 1 (at most 9)
    }
    for (const char* tail = ": "; *tail && n + 1 < size; tail++)
    {
        out[n++] = *tail;
    }
    for (; *text && n + 1 < size; text++)
    {
        const unsigned char c = static_cast<unsigned char>(*text);
        out[n++] = (c < 0x20 || c > 0x7e) ? ' ' : static_cast<char>(c);
    }
    out[n] = '\0';
}

void setText(char* out, size_t size, const char* text)
{
    size_t n = 0;
    for (; *text && n + 1 < size; text++)
    {
        out[n++] = *text;
    }
    out[n] = '\0';
}

// On Live mode's stack: Parts made (the first time), the runtime set up afresh, one pattern
// evaluated, then kCycles of its cycles played on a fake clock and a fake sequencer that plays from a
// bar line: tick() here stands for the audio interrupt, which never sees this runtime.
void runPattern(void* arg)
{
    Job& job = *static_cast<Job*>(arg);
    StubHost stubHost;
    Parts* parts = memory::construct();
    tl::Runtime& rt = parts->runtime;
    rt.init(&stubHost, &stubHost, &stubHost, kTracks, tl::kTrackerPlusProfile);
    const char* text = tl::kSelfTestPatterns[job.pattern];
#if defined(MT_LIVE_TEST_HOOKS)
    if (testBadPattern && job.pattern == 0)
    {
        text = "d1 $ s \"bd*2 [sn";
    }
#endif
    const uint32_t t0 = microsNow();
    const tl::EvalResult r = rt.eval(text, static_cast<int>(strlen(text)));
    job.evalUs = microsNow() - t0;
    job.ok = r.ok;
    if (!r.ok)
    {
        setReason(job.msg, sizeof(job.msg), job.pattern, r.msg);
        return;
    }
    const int blocks = selfTestBlocks(kBpm / 240.0f);
    constexpr float kTicksPerBlock = kBpm / 240.0f * tc::kTicksPerCycle * tc::kBlockSamples / kRate;
    if (blocks == 0)
    {
        job.ok = false;
        setReason(job.msg, sizeof(job.msg), job.pattern, "tempo is not above 0");
        return;
    }
    for (int b = 0; b < blocks; b++)
    {
        if (b % kTicksPerUpdate == 0)
        {
            const uint32_t u0 = microsNow();
            rt.update();
            const uint32_t us = microsNow() - u0;
            job.updateUs = us > job.updateUs ? us : job.updateUs;
        }
        rt.tick(tc::Transport{true, static_cast<int32_t>(static_cast<float>(b) * kTicksPerBlock), kBpm});
    }
    rt.update();
    rt.hush();
    job.notes = stubHost.notes;
}

} // namespace

// The 4,096 block cap is about 11.9 s of audio: a pattern under about 0.34 cps (80 BPM at 4 beats a cycle)
// plays fewer than kCycles cycles in the check, which is enough for it (it is a start-up check, not a test of tempo).
int selfTestBlocks(float cps)
{
    if (!(cps > 0.0f)) // 0, negative and NaN
    {
        return 0;
    }
    const float blocks = static_cast<float>(kCycles) / cps * kRate / tc::kBlockSamples + 1.0f;
    return blocks < static_cast<float>(kMaxSelfTestBlocks) ? static_cast<int>(blocks) : kMaxSelfTestBlocks;
}

bool selfTest(SelfTestReport& out)
{
    SelfTestReport r = {};
    uint32_t notes = 0;
    r.partsBytes = sizeof(Parts);
    bool ok = true;
    for (int i = 0; i < tl::kSelfTestPatternCount; i++)
    {
        Job job = {i, false, 0, 0, 0, {}};
        if (painted && !stopped)
        {
            const size_t before = scan();
            peak = before > peak ? before : peak;
            paint(); // each pattern measured on its own
        }
        const StackResult s = callOnStack(runPattern, &job);
        selfTestStack[i] = static_cast<uint32_t>(scan());
        if (s != StackResult::ok)
        {
            r.stackOverflow = 1;
            ok = false;
            setText(r.reason, sizeof(r.reason), "stack overflow");
            break;
        }
        if (!job.ok && ok)
        {
            setText(r.reason, sizeof(r.reason), job.msg); // the first one that failed
        }
        notes += job.notes;
        ok = ok && job.ok;
        r.evalUs = job.evalUs > r.evalUs ? job.evalUs : r.evalUs;
        r.updateUs = job.updateUs > r.updateUs ? job.updateUs : r.updateUs;
        if (selfTestStack[i] > peak)
        {
            peak = selfTestStack[i];
        }
    }
    r.stackHighWater = static_cast<uint32_t>(stackHighWater());
    r.queryEvents = notes;
    if (ok && r.queryEvents == 0)
    {
        ok = false;
        setText(r.reason, sizeof(r.reason), "no notes queued");
    }
    r.ok = ok ? 1 : 0;
    r.magic = 0x4C495645; // "LIVE"
    out = r;
    return ok;
}

// -- test image only -------------------------------------------------------------------------------

#if defined(MT_LIVE_TEST_HOOKS)
namespace
{

__attribute__((noinline)) void deep(uint32_t depth)
{
    volatile uint8_t frame[1024 - 8]; // with the pushed registers, about 1 KB a call
    for (size_t i = 0; i < sizeof(frame); i++)
    {
        frame[i] = 0;
    }
    if (depth > 1)
    {
        deep(depth - 1);
    }
    frame[0] = frame[1]; // keeps the frame live across the call
}

void deepEntry(void* arg)
{
    deep(static_cast<uint32_t>(reinterpret_cast<uintptr_t>(arg)));
}

} // namespace

StackResult testDeepCall(uint32_t depth)
{
    return callOnStack(deepEntry, reinterpret_cast<void*>(static_cast<uintptr_t>(depth)));
}

void testDeep(uint32_t depth)
{
    deep(depth);
}

volatile uint8_t testBadPattern; // DTCM, test image only
volatile uint8_t testDeepUpdate; // the same

int testBlocks(float cps)
{
    return selfTestBlocks(cps);
}
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
