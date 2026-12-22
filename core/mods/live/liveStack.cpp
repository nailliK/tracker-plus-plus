// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode's stack (liveStack.h).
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

#include "liveMemory.h"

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

namespace
{

bool painted; // DTCM (.bss): the guard and the stack hold the paint
bool stopped; // the guard was written once: nothing runs on the stack again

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

void resetStack()
{
    painted = false;
    stopped = false;
}

// -- test image only -------------------------------------------------------------------------------

#if defined(MT_LIVE_TEST_HOOKS)
namespace
{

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

size_t stackHighWater()
{
    return painted ? scan() : 0;
}

StackResult testDeepCall(uint32_t depth)
{
    return callOnStack(deepEntry, reinterpret_cast<void*>(static_cast<uintptr_t>(depth)));
}

void testDeep(uint32_t depth)
{
    deep(depth);
}

volatile uint8_t testDeepUpdate; // DTCM, test image only
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
