// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode's own stack: every engine call from the main loop runs on 32 KB in SDRAM (liveMemory.h's
// block), switched with the process stack pointer (PSP). Interrupts keep using the main stack (MSP):
// the CPU stacks an interrupt's frame (up to 104 B with the FPU's) on the PSP, then runs the handler
// on the MSP. Below the stack lies a 4 KB guard; it and the stack are painted with 0xA5 at first use
// and the guard is checked after each call. A touched guard stops the engine for good: the call
// returns overflow, and every later one stopped, without running anything.

#ifndef MODS_LIVE_LIVESTACK_H_
#define MODS_LIVE_LIVESTACK_H_

#include "modsBuild.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstddef>
#include <cstdint>

#include "liveMemory.h"

namespace mods
{
namespace live
{

enum class StackResult : uint8_t
{
    ok,
    overflow, // the guard was written: the engine is stopped from now on
    stopped,  // an earlier call overflowed: fn was not called
};

// Main loop only (never from an interrupt, never nested): fn(arg) on Live mode's stack.
StackResult callOnStack(void (*fn)(void*), void* arg);

// Bytes of the 32 KB stack ever written (the paint scanned up from the bottom); 0 before the first call.
size_t stackHighWater();

// Boot: forgets the paint and a stop (DTCM only).
void resetStack();

// The unit's microsecond clock (it wraps at 2^32), for tl::Runtime::update()'s budget.
uint32_t microsNow();

// The start-up check (live.cpp): Parts made, the engine run on its stack with each self-test pattern.
bool selfTest(SelfTestReport& out);

// How many audio blocks the check plays on its fake clock for kCycles cycles at this tempo: 0 for a cps that
// is not above 0 (or NaN), at most kMaxSelfTestBlocks, so a tiny cps can't make it run for ever.
constexpr int kMaxSelfTestBlocks = 4096;
int selfTestBlocks(float cps);

#if defined(MT_LIVE_TEST_HOOKS)
// Test image only (test_live.py): recurses depth times with 1 KB frames on Live mode's stack.
StackResult testDeepCall(uint32_t depth);
// The same recursion without the switch, for code already on that stack.
void testDeep(uint32_t depth);
// Set to a depth: the next main-loop pass (live.cpp's update()) recurses so deep, once.
extern volatile uint8_t testDeepUpdate;
// live.cpp: tl::Server::receive and send on Live mode's stack, as the serial port will call them.
int testReceive(const uint8_t* data, int len);
int testSend(uint8_t* out, int cap);
// Set to 1: the check evaluates a pattern the engine rejects in place of the first one.
extern volatile uint8_t testBadPattern;
// selfTestBlocks, for the rig (a float argument).
int testBlocks(float cps);
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST

#endif /* MODS_LIVE_LIVESTACK_H_ */
