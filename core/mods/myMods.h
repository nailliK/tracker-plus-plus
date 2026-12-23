// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// my-settings.h's MY_MOD_ lines as the mods' MT_HAS_<NAME> flags, for modsBuild.h. A flag given to the compiler
// (CUSTOM_DEFINES) goes before the line. A mod with no line here is in the build, as modsBuild.h has it: a new
// mod gets its line when it's merged. Host tests have every mod, whatever my-settings.h leaves out.

#ifndef MODS_MYMODS_H_
#define MODS_MYMODS_H_

#include "../../my-settings.h"

#ifndef MY_MOD_ACID_FILL
#error "my-settings.h: the MY_MOD_ACID_FILL line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_ACIDFILL)
#define MT_HAS_ACIDFILL MY_MOD_ACID_FILL
#endif

#ifndef MY_MOD_ARP_FILL
#error "my-settings.h: the MY_MOD_ARP_FILL line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_ARPFILL)
#define MT_HAS_ARPFILL MY_MOD_ARP_FILL
#endif

#ifndef MY_MOD_COLOR_SONG
#error "my-settings.h: the MY_MOD_COLOR_SONG line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_COLORSONG)
#define MT_HAS_COLORSONG MY_MOD_COLOR_SONG
#endif

#ifndef MY_MOD_COPY_TO_NEW
#error "my-settings.h: the MY_MOD_COPY_TO_NEW line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_COPYPATTERN)
#define MT_HAS_COPYPATTERN MY_MOD_COPY_TO_NEW
#endif

#ifndef MY_MOD_GLOBAL_SWING
#error "my-settings.h: the MY_MOD_GLOBAL_SWING line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_SWING)
#define MT_HAS_SWING MY_MOD_GLOBAL_SWING
#endif

#ifndef MY_MOD_HUMANIZE
#error "my-settings.h: the MY_MOD_HUMANIZE line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_HUMANIZE)
#define MT_HAS_HUMANIZE MY_MOD_HUMANIZE
#endif

#ifndef MY_MOD_LEGATO
#error "my-settings.h: the MY_MOD_LEGATO line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_LEGATO)
#define MT_HAS_LEGATO MY_MOD_LEGATO
#endif

#ifndef MY_MOD_LIVE_MODE
#error "my-settings.h: the MY_MOD_LIVE_MODE line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_LIVE)
#define MT_HAS_LIVE MY_MOD_LIVE_MODE
#endif

#ifndef MY_MOD_MASTER_FX
#error "my-settings.h: the MY_MOD_MASTER_FX line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_MASTERFX)
#define MT_HAS_MASTERFX MY_MOD_MASTER_FX
#endif

#ifndef MY_MOD_PNEM_QOL
#error "my-settings.h: the MY_MOD_PNEM_QOL line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_PNEMQOL)
#define MT_HAS_PNEMQOL MY_MOD_PNEM_QOL
#endif

#ifndef MY_MOD_RESAMPLE
#error "my-settings.h: the MY_MOD_RESAMPLE line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_RESAMPLE)
#define MT_HAS_RESAMPLE MY_MOD_RESAMPLE
#endif

#ifndef MY_MOD_SLICE_LOOP
#error "my-settings.h: the MY_MOD_SLICE_LOOP line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_SLICETHRU)
#define MT_HAS_SLICETHRU MY_MOD_SLICE_LOOP
#endif

#ifndef MY_MOD_SONG_LOOP
#error "my-settings.h: the MY_MOD_SONG_LOOP line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_SONGLOOP)
#define MT_HAS_SONGLOOP MY_MOD_SONG_LOOP
#endif

#ifndef MY_MOD_SYNTH_FX
#error "my-settings.h: the MY_MOD_SYNTH_FX line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_SYNTHFX)
#define MT_HAS_SYNTHFX MY_MOD_SYNTH_FX
#endif

#ifndef MY_MOD_SYNTHS
#error "my-settings.h: the MY_MOD_SYNTHS line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_SYNTHS)
#define MT_HAS_SYNTHS MY_MOD_SYNTHS
#endif

#ifndef MY_MOD_TEMPLATES
#error "my-settings.h: the MY_MOD_TEMPLATES line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_TEMPLATES)
#define MT_HAS_TEMPLATES MY_MOD_TEMPLATES
#endif

#ifndef MY_MOD_TRACK_LENGTH
#error "my-settings.h: the MY_MOD_TRACK_LENGTH line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_TRACKLEN)
#define MT_HAS_TRACKLEN MY_MOD_TRACK_LENGTH
#endif

#ifndef MY_MOD_VISUALIZER
#error "my-settings.h: the MY_MOD_VISUALIZER line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_VISUALIZER)
#define MT_HAS_VISUALIZER MY_MOD_VISUALIZER
#endif

#ifndef MY_MOD_WEIGHTED_RANDOM
#error "my-settings.h: the MY_MOD_WEIGHTED_RANDOM line is missing: 1 = in the build, 0 = left out"
#elif !defined(MT_HAS_WR2)
#define MT_HAS_WR2 MY_MOD_WEIGHTED_RANDOM
#endif

// A word such as on or off would count as 0 in an #if, so the line's own text is checked
#ifdef __cplusplus
namespace mods
{
constexpr bool zeroOrOne(const char* text)
{
    return (text[0] == '0' || text[0] == '1') && text[1] == 0;
}
} // namespace mods
#define MT_LINE_TEXT_(x) #x
#define MT_LINE_TEXT(x) MT_LINE_TEXT_(x)
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_ACID_FILL)), "my-settings.h: MY_MOD_ACID_FILL must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_ARP_FILL)), "my-settings.h: MY_MOD_ARP_FILL must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_COLOR_SONG)), "my-settings.h: MY_MOD_COLOR_SONG must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_COPY_TO_NEW)), "my-settings.h: MY_MOD_COPY_TO_NEW must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_GLOBAL_SWING)), "my-settings.h: MY_MOD_GLOBAL_SWING must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_HUMANIZE)), "my-settings.h: MY_MOD_HUMANIZE must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_LEGATO)), "my-settings.h: MY_MOD_LEGATO must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_LIVE_MODE)), "my-settings.h: MY_MOD_LIVE_MODE must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_MASTER_FX)), "my-settings.h: MY_MOD_MASTER_FX must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_PNEM_QOL)), "my-settings.h: MY_MOD_PNEM_QOL must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_RESAMPLE)), "my-settings.h: MY_MOD_RESAMPLE must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_SLICE_LOOP)), "my-settings.h: MY_MOD_SLICE_LOOP must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_SONG_LOOP)), "my-settings.h: MY_MOD_SONG_LOOP must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_SYNTH_FX)), "my-settings.h: MY_MOD_SYNTH_FX must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_SYNTHS)), "my-settings.h: MY_MOD_SYNTHS must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_TEMPLATES)), "my-settings.h: MY_MOD_TEMPLATES must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_TRACK_LENGTH)), "my-settings.h: MY_MOD_TRACK_LENGTH must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_VISUALIZER)), "my-settings.h: MY_MOD_VISUALIZER must be 0 or 1");
static_assert(mods::zeroOrOne(MT_LINE_TEXT(MY_MOD_WEIGHTED_RANDOM)), "my-settings.h: MY_MOD_WEIGHTED_RANDOM must be 0 or 1");
#undef MT_LINE_TEXT
#undef MT_LINE_TEXT_
#endif

#endif /* MODS_MYMODS_H_ */
