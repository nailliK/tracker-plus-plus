// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode. The registry descriptor (modsRegistry.cpp), mods::liveOn() (mods.cpp) and the engine's
// memory (liveMemory.h) exist; the engine in engine/ is compiled but nothing calls it yet.

#include "live.h"

#include "liveMemory.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

namespace mods
{
namespace live
{

void init()
{
    memory::reset();
}

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
