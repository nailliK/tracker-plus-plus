// Modular-Trackular mods. SPDX-License-Identifier: MIT
#include "coldHeap.h"

#if MT_COLD_HEAP || defined(MT_HOST_TEST)

#ifdef MT_HOST_TEST
#define MT_SDRAM_ALIGNED(A, T) alignas(A) T
#else
#include "modsSdram.h"
#endif

#include <cstring>

namespace mods
{
namespace coldheap
{

volatile int depth = 0;

namespace
{

// Blocks one after another to the end of the pool, each behind a header: its whole size (a multiple
// of 8), and kTaken. Free neighbors are joined as alloc passes them.
constexpr uint32_t kTaken = 1;
constexpr size_t kHeader = 8;

MT_SDRAM_ALIGNED(8, uint8_t) pool[kSize];
bool ready = false;  // the pool starts as junk: the first alloc clears it
size_t rover = 0;    // where the last alloc ended: a block's start

volatile uint32_t& header(size_t at)
{
    return *reinterpret_cast<volatile uint32_t*>(pool + at);
}

class InterruptsOff
{
#ifndef MT_HOST_TEST
  public:
    InterruptsOff()
    {
        __asm volatile("mrs %0, primask\n\tcpsid i" : "=r"(primask)::"memory");
    }
    ~InterruptsOff() { __asm volatile("msr primask, %0" ::"r"(primask) : "memory"); }

  private:
    uint32_t primask;
#endif
};

void* take(size_t from, size_t want)
{
    for (size_t at = from; at < kSize; at += header(at) & ~kTaken)
    {
        uint32_t size = header(at);
        if ((size & kTaken) != 0)
        {
            continue;
        }
        while (at + size < kSize && (header(at + size) & kTaken) == 0)
        {
            size += header(at + size);
        }
        header(at) = size;
        if (size < want)
        {
            continue;
        }
        if (size - want >= 2 * kHeader)
        {
            header(at + want) = size - want;
            size = want;
        }
        header(at) = size | kTaken;
        rover = at + size < kSize ? at + size : 0;
        return pool + at + kHeader;
    }
    return nullptr;
}

} // namespace

void* alloc(size_t size)
{
    if (size > kSize - kHeader)
    {
        return nullptr;
    }
    const size_t want = kHeader + ((size + 7) & ~size_t{ 7 });
    if (!ready)
    {
        // At boot, as Synth::init makes the first patches: before any interrupt can ask for memory.
        // CE's descriptions are read in part before they are written (MidiOutVoice::createMetadata's
        // first pass), so with junk here the time a boot and an Open take changed with each power-on.
        std::memset(pool, 0, kSize);
    }
    [[maybe_unused]] const InterruptsOff off;
    if (!ready)
    {
        header(0) = kSize;
        ready = true;
    }
    void* found = take(rover, want);
    if (found == nullptr)
    {
        rover = 0;
        found = take(0, want);
    }
    return found;
}

bool release(void* ptr)
{
    const uintptr_t at = reinterpret_cast<uintptr_t>(ptr) - reinterpret_cast<uintptr_t>(pool);
    if (at >= kSize)
    {
        return false;
    }
    header(at - kHeader) = header(at - kHeader) & ~kTaken;
    return true;
}

size_t used()
{
    size_t total = 0;
    for (size_t at = 0; ready && at < kSize; at += header(at) & ~kTaken)
    {
        total += (header(at) & kTaken) != 0 ? header(at) & ~kTaken : 0;
    }
    return total;
}

} // namespace coldheap
} // namespace mods

#endif
