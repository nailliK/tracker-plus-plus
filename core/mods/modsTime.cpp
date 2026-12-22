// Modular-Trackular mods. SPDX-License-Identifier: MIT
#include "modsTime.h"

#if !defined(MT_HOST_TEST)

#include "Platform.h"
#include "Tracker.h"

namespace mods
{

uint32_t nowMs()
{
    return Tracker::getInstance()->getPlatform()->getTimer()->millis();
}

uint32_t nowUs()
{
    return Tracker::getInstance()->getPlatform()->getTimer()->micros();
}

} // namespace mods

#endif // !MT_HOST_TEST
