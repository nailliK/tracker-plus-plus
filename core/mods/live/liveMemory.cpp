// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)

#include "liveMemory.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstddef>
#include <cstring>
#include <new>

#include "mtStructs.h"
#include "modsSdram.h"

namespace mods
{
namespace live
{
namespace memory
{

static_assert(MT_LIVE_SDRAM_KIB <= 2048, "Live mode may take at most 2 MB from sample memory (the user's limit)");
static_assert(kGuardBytes + kStackBytes + sizeof(Parts) <= MT_LIVE_BLOCK_KIB * 1024u,
              "Live mode's block is too small for the engine: raise MT_LIVE_BLOCK_KIB (modsBuild.h)");
static_assert(MT_LIVE_BLOCK_KIB < MT_LIVE_SDRAM_KIB, "sample memory gives the block and the engine's buffers");
static_assert((kGuardBytes + kStackBytes) % 32 == 0, "Parts must start 32-byte aligned");

// Raw bytes: the type has no constructor, so nothing runs before main sets SDRAM up. Not zeroed at
// start either: construct() makes everything it uses.
MT_SDRAM_ALIGNED(32, uint8_t) block[MT_LIVE_BLOCK_KIB * 1024];

namespace
{
Parts* made; // DTCM (zero-initialised .bss); set by construct() only
}

Parts* construct()
{
    if (made == nullptr)
    {
        made = new (block + kGuardBytes + kStackBytes) Parts;
        memset(&made->usage, 0, sizeof(made->usage));
        made->exportStopped = false;
    }
    return made;
}

Parts* parts()
{
    return made;
}

void reset()
{
    made = nullptr;
}

uint8_t* stackBase()
{
    return block;
}

uint8_t* stackTop()
{
    return block + kGuardBytes + kStackBytes;
}

} // namespace memory
} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
