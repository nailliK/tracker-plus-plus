// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// The unit's clock, for the mods' main-loop code (Platform's timer; both wrap at 2^32).

#ifndef MODS_MODSTIME_H_
#define MODS_MODSTIME_H_

#include <cstdint>

namespace mods
{

uint32_t nowMs();
uint32_t nowUs();

} // namespace mods

#endif /* MODS_MODSTIME_H_ */
