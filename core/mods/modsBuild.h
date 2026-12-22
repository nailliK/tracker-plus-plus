// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Which builds carry the mods. They target the Tracker+ only: Original Tracker and
// Tracker Mini builds stay plain CE. Host tests define MT_HOST_TEST.
//
// Each mod also has its own flag, MT_HAS_<NAME>, on by default in a mods build. A
// build can leave one out with CUSTOM_DEFINES=-DMT_HAS_<NAME>=0, or every mod with
// -DMT_NO_MODS (the plain-CE reference build the tests compare against).

#ifndef MODS_MODSBUILD_H_
#define MODS_MODSBUILD_H_

#if !defined(MT_NO_MODS) &&                                                                \
  (defined(MT_HOST_TEST) || (defined(PLATFORM_IMX) && !defined(TRACKER_MINI)))
#define MT_MODS 1
#else
#define MT_MODS 0
#endif

#ifndef MT_HAS_COLORSONG
#define MT_HAS_COLORSONG MT_MODS
#elif !MT_MODS
#undef MT_HAS_COLORSONG
#define MT_HAS_COLORSONG 0
#endif

#ifndef MT_HAS_COPYPATTERN
#define MT_HAS_COPYPATTERN MT_MODS
#elif !MT_MODS
#undef MT_HAS_COPYPATTERN
#define MT_HAS_COPYPATTERN 0
#endif

#ifndef MT_HAS_HUMANIZE
#define MT_HAS_HUMANIZE MT_MODS
#elif !MT_MODS
#undef MT_HAS_HUMANIZE
#define MT_HAS_HUMANIZE 0
#endif

#ifndef MT_HAS_MASTERFX
#define MT_HAS_MASTERFX MT_MODS
#elif !MT_MODS
#undef MT_HAS_MASTERFX
#define MT_HAS_MASTERFX 0
#endif

#ifndef MT_HAS_TRACKLEN
#define MT_HAS_TRACKLEN MT_MODS
#elif !MT_MODS
#undef MT_HAS_TRACKLEN
#define MT_HAS_TRACKLEN 0
#endif

#ifndef MT_HAS_SONGLOOP
#define MT_HAS_SONGLOOP MT_MODS
#elif !MT_MODS
#undef MT_HAS_SONGLOOP
#define MT_HAS_SONGLOOP 0
#endif

#ifndef MT_HAS_SYNTHS
#define MT_HAS_SYNTHS MT_MODS
#elif !MT_MODS
#undef MT_HAS_SYNTHS
#define MT_HAS_SYNTHS 0
#endif

#ifndef MT_HAS_SYNTHFX
#define MT_HAS_SYNTHFX MT_MODS
#elif !MT_MODS
#undef MT_HAS_SYNTHFX
#define MT_HAS_SYNTHFX 0
#endif

#ifndef MT_HAS_LEGATO
#define MT_HAS_LEGATO MT_MODS
#elif !MT_MODS
#undef MT_HAS_LEGATO
#define MT_HAS_LEGATO 0
#endif

#ifndef MT_HAS_VISUALIZER
#define MT_HAS_VISUALIZER MT_MODS
#elif !MT_MODS
#undef MT_HAS_VISUALIZER
#define MT_HAS_VISUALIZER 0
#endif

#ifndef MT_HAS_SWING
#define MT_HAS_SWING MT_MODS
#elif !MT_MODS
#undef MT_HAS_SWING
#define MT_HAS_SWING 0
#endif

#ifndef MT_HAS_RESAMPLE
#define MT_HAS_RESAMPLE MT_MODS
#elif !MT_MODS
#undef MT_HAS_RESAMPLE
#define MT_HAS_RESAMPLE 0
#endif

#ifndef MT_HAS_SLICETHRU
#define MT_HAS_SLICETHRU MT_MODS
#elif !MT_MODS
#undef MT_HAS_SLICETHRU
#define MT_HAS_SLICETHRU 0
#endif

#ifndef MT_HAS_TEMPLATES
#define MT_HAS_TEMPLATES MT_MODS
#elif !MT_MODS
#undef MT_HAS_TEMPLATES
#define MT_HAS_TEMPLATES 0
#endif

#ifndef MT_HAS_PNEMQOL
#define MT_HAS_PNEMQOL MT_MODS
#elif !MT_MODS
#undef MT_HAS_PNEMQOL
#define MT_HAS_PNEMQOL 0
#endif

#ifndef MT_HAS_ARPFILL
#define MT_HAS_ARPFILL MT_MODS
#elif !MT_MODS
#undef MT_HAS_ARPFILL
#define MT_HAS_ARPFILL 0
#endif

// Acid Fill uses Arp Fill's helpers (arpfill.h), so it goes off with it
#ifndef MT_HAS_ACIDFILL
#define MT_HAS_ACIDFILL MT_HAS_ARPFILL
#elif !MT_HAS_ARPFILL
#undef MT_HAS_ACIDFILL
#define MT_HAS_ACIDFILL 0
#endif

#ifndef MT_HAS_WR2
#define MT_HAS_WR2 MT_MODS
#elif !MT_MODS
#undef MT_HAS_WR2
#define MT_HAS_WR2 0
#endif

// Live mode (tracker-live's engine in core/mods/live/). A device-wide switch, as Templates.
#ifndef MT_HAS_LIVE
#define MT_HAS_LIVE MT_MODS
#elif !MT_MODS
#undef MT_HAS_LIVE
#define MT_HAS_LIVE 0
#endif
// KiB of SDRAM Live mode takes from SAMPLE_MEMORY_SIZE, in two parts, each rounded up to 64 KB:
//  - MT_LIVE_BLOCK_KIB, its block (core/mods/live/liveMemory.h): the engine's sizeof(Parts) on ARM,
//    1,025,312 B, plus the 36 KB of guard and stack. A static_assert in liveMemory.cpp checks it.
//  - the engine's own buffers, which core/makefile places in SDRAM (TC_ENGINE_ARENA_ATTR, TC_CHECKER_ATTR,
//    TC_FNINFO_ATTR): 173,176 B on ARM, 192 KiB. tools/emu/test_live.py checks it from the image's symbols.
// At most 2048 in all (the user's limit; liveMemory.cpp).
#define MT_LIVE_BLOCK_KIB 1088
#define MT_LIVE_SDRAM_KIB (MT_LIVE_BLOCK_KIB + 192)

// The synth parts: CE's three, or as many as my-settings.h has MY_SYNTH_n lines (moresynths.h).
#ifndef MT_HAS_MORESYNTHS
#define MT_HAS_MORESYNTHS MT_MODS
#elif !MT_MODS
#undef MT_HAS_MORESYNTHS
#define MT_HAS_MORESYNTHS 0
#endif
#if MT_HAS_MORESYNTHS
#include "../../my-settings.h"
#if defined(MY_SYNTH_13)
#error "my-settings.h: at most 12 synths (MY_SYNTH_1 to MY_SYNTH_12): the Global Mixer shows 12"
#elif defined(MY_SYNTH_12)
#define MT_SYNTH_PARTS 12
#elif defined(MY_SYNTH_11)
#define MT_SYNTH_PARTS 11
#elif defined(MY_SYNTH_10)
#define MT_SYNTH_PARTS 10
#elif defined(MY_SYNTH_9)
#define MT_SYNTH_PARTS 9
#elif defined(MY_SYNTH_8)
#define MT_SYNTH_PARTS 8
#elif defined(MY_SYNTH_7)
#define MT_SYNTH_PARTS 7
#elif defined(MY_SYNTH_6)
#define MT_SYNTH_PARTS 6
#elif defined(MY_SYNTH_5)
#define MT_SYNTH_PARTS 5
#elif defined(MY_SYNTH_4)
#define MT_SYNTH_PARTS 4
#elif defined(MY_SYNTH_3)
#define MT_SYNTH_PARTS 3
#else
#error "my-settings.h: at least 3 synths (MY_SYNTH_1 to MY_SYNTH_3): a project file holds three"
#endif
#if (MT_SYNTH_PARTS > 1 && !defined(MY_SYNTH_1)) || \
  (MT_SYNTH_PARTS > 2 && !defined(MY_SYNTH_2)) || \
  (MT_SYNTH_PARTS > 3 && !defined(MY_SYNTH_3)) || \
  (MT_SYNTH_PARTS > 4 && !defined(MY_SYNTH_4)) || \
  (MT_SYNTH_PARTS > 5 && !defined(MY_SYNTH_5)) || \
  (MT_SYNTH_PARTS > 6 && !defined(MY_SYNTH_6)) || \
  (MT_SYNTH_PARTS > 7 && !defined(MY_SYNTH_7)) || \
  (MT_SYNTH_PARTS > 8 && !defined(MY_SYNTH_8)) || \
  (MT_SYNTH_PARTS > 9 && !defined(MY_SYNTH_9)) || \
  (MT_SYNTH_PARTS > 10 && !defined(MY_SYNTH_10)) || \
  (MT_SYNTH_PARTS > 11 && !defined(MY_SYNTH_11))
#error "my-settings.h: a MY_SYNTH_n line is missing: the synths are numbered from 1 with none left out"
#endif
#else
#define MT_SYNTH_PARTS 3
#endif

#endif /* MODS_MODSBUILD_H_ */
