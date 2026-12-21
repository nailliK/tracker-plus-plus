// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode's screen, opened with the button Live on page 4 of the Pattern screen's bottom bar (there while the
// switch is On). It shows state, and has one control: Live, On or Off. Live mode doesn't need it: patterns play on
// while another screen is open. Mockups: docs/mods/img/live-off.svg, live-on.svg; user page: docs/mods/live.md.

#ifndef MODS_LIVE_LIVESCREEN_H_
#define MODS_LIVE_LIVESCREEN_H_

#include "modsBuild.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

namespace mods
{
namespace live
{
namespace screen
{

// The Pattern screen's button. Main loop only. The pattern is saved first, as every way off that screen does.
void open();

} // namespace screen
} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST

#endif /* MODS_LIVE_LIVESCREEN_H_ */
