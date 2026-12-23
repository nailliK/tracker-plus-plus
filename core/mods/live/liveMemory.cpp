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

constexpr size_t kPoolsAt = (kGuardBytes + kStackBytes + sizeof(Parts) + alignof(Pools) - 1) / alignof(Pools) *
                           alignof(Pools);
constexpr size_t kBlockBytes = kPoolsAt + sizeof(Pools);
static_assert(kBlockBytes <= MY_LIVE_MEMORY_KIB * size_t{ 1024 },
              "my-settings.h: MY_LIVE_MEMORY_KIB is less than Live mode's engine takes");
static_assert((kGuardBytes + kStackBytes) % 32 == 0, "Parts must start 32-byte aligned");

// Raw bytes: the type has no constructor, so nothing runs before main sets SDRAM up. Not zeroed at
// start either: construct() makes everything it uses.
MT_SDRAM_ALIGNED(32, uint8_t) block[kBlockBytes];

namespace
{
Parts* made; // DTCM (zero-initialised .bss); set by construct() only
Pools* madePools;
}

Parts* construct()
{
    if (made == nullptr)
    {
        made = new (block + kGuardBytes + kStackBytes) Parts;
        madePools = new (block + kPoolsAt) Pools; // raw bytes: Runtime::init() gives them to the engine
        memset(&made->usage, 0, sizeof(made->usage));
        made->exportStopped = false;
    }
    return made;
}

Parts* parts()
{
    return made;
}

tl::PoolStorage pools()
{
    return madePools->storage();
}

void reset()
{
    made = nullptr;
    madePools = nullptr;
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
