// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode. The registry descriptor (modsRegistry.cpp), mods::liveOn() (mods.cpp), the engine's
// memory (liveMemory.h) and its own stack (liveStack.h). update() runs the engine's start-up check.

#include "live.h"

#include "liveMemory.h"
#include "liveStack.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

namespace mods
{
namespace live
{

namespace
{
bool checked; // DTCM: the start-up check has run since boot
} // namespace

void init()
{
    memory::reset();
    resetStack();
    checked = false;
#if defined(MT_LIVE_TEST_HOOKS)
    // The test image's hooks, which only the rig calls: their addresses keep them past --gc-sections.
    asm volatile("" : : "r"(&testDeepCall), "r"(&stackHighWater));
#endif
}

void update()
{
    if (!checked)
    {
        checked = true;
        SelfTestReport report;
        selfTest(report);
        memory::construct()->report = report; // Parts exists now: selfTest made it
    }
}

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
