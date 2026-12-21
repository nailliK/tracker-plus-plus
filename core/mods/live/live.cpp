// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode. The registry descriptor (modsRegistry.cpp), mods::liveOn() (mods.cpp), the engine's
// memory (liveMemory.h) and its own stack (liveStack.h). update() runs the engine's start-up check.

#include "live.h"

#include "liveMemory.h"
#include "liveStack.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstdio>

// The dev console's log (platforms/imx/source/DevConsole.cpp): queued, sent whole-line by the main loop's USB
// task once /.develop has put the serial port on. In every mods build (the makefiles define ENABLE_DEV_CONSOLE).
extern "C" void DevConsole_Printf(const char* format, ...) __attribute__((format(printf, 1, 2)));
// A build without the console (the lockup recorder's, whose fault handlers the console's would replace) keeps
// this weak do-nothing one: DevConsole.cpp's own takes its place when it is linked.
extern "C" __attribute__((weak)) void DevConsole_Printf(const char*, ...) {}

namespace mods
{
namespace live
{

namespace
{
bool checked; // DTCM: the start-up check has run since boot
} // namespace

// "live: selftest ok parts=<bytes> stack=<high water> events=<n> sdram=<MT_LIVE_SDRAM_KIB>K" or
// "live: selftest FAILED <reason>", with no line break: plain log text, never an "@" line.
int formatSelfTestLine(char* out, size_t size, const SelfTestReport& r)
{
    if (r.ok)
    {
        return snprintf(out, size, "live: selftest ok parts=%lu stack=%lu events=%lu sdram=%luK",
                        static_cast<unsigned long>(r.partsBytes), static_cast<unsigned long>(r.stackHighWater),
                        static_cast<unsigned long>(r.queryEvents), static_cast<unsigned long>(MT_LIVE_SDRAM_KIB));
    }
    return snprintf(out, size, "live: selftest FAILED %.*s", static_cast<int>(sizeof(r.reason)), r.reason);
}

void init()
{
    memory::reset();
    resetStack();
    checked = false;
#if defined(MT_LIVE_TEST_HOOKS)
    // The test image's hooks, which only the rig calls: their addresses keep them past --gc-sections.
    asm volatile("" : : "r"(&testDeepCall), "r"(&stackHighWater), "r"(&testBlocks), "r"(&testBadPattern));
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
        char line[128];
        formatSelfTestLine(line, sizeof(line), report);
        DevConsole_Printf("%s\n", line); // one write: a whole line
    }
}

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
