// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode's memory: one block in SDRAM, taken from SAMPLE_MEMORY_SIZE (mtStructs.h):
//   [guard 4,096 B][stack 32,768 B][Parts]
// The engine's objects are made in it by placement new on the first construct(), from the main loop,
// never by static constructors: SDRAM works only once main has set it up (modsSdram.h, PAST_FAILURES:
// Arp Fill 1.0). With the switch Off nothing calls construct() and the block is never written.

#ifndef MODS_LIVE_LIVEMEMORY_H_
#define MODS_LIVE_LIVEMEMORY_H_

#include "modsBuild.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstddef>
#include <cstdint>

#include "liveHost.h"
#include "runtime.h"
#include "server.h"

namespace mods
{
namespace live
{

// What the engine uses, for the screen and the editor. Load: the share of the time that Live mode's main-loop passes
// took, in the last whole second. Memory: the fullest that the engine's store for one query got (its events or their
// controls), of this 2 s and the 2 s before.
struct Usage
{
    uint32_t loadFromUs, busyUs;
    uint32_t memoryFromUs;
    uint8_t load, memory, memoryBefore; // percent

    int loadPercent() const { return load; }
    int memoryPercent() const { return memory > memoryBefore ? memory : memoryBefore; }
};

// Live mode's state that no audio block needs, and the engine, as one object.
struct Parts
{
    tl::Runtime runtime;
    tl::Server server;
    Host host;
    Usage usage;
    uint32_t overloadToldMs; // Runtime::nowMs() of the last overload warning
    bool exportStopped;      // this export has ended Live's notes (liveClock.cpp's stopForExport)
};

namespace memory
{

constexpr size_t kGuardBytes = 4096;
constexpr size_t kStackBytes = 32 * 1024;

// Makes Parts in the block the first time, and returns it; later calls return the same pointer.
// Main loop only, once SDRAM is up (never from a static constructor or the interrupt).
Parts* construct();

// The same, without making it: nullptr before the first construct().
Parts* parts();

// Forgets the objects (the pointer in DTCM only); called at boot. SDRAM is not touched.
void reset();

// The stack's lowest address (the guard's start) and its top: the stack grows down from stackTop().
uint8_t* stackBase();
uint8_t* stackTop();

} // namespace memory
} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST

#endif /* MODS_LIVE_LIVEMEMORY_H_ */
