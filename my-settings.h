// MY SETTINGS: change a value, save, then run ./build.sh
//
// Change only the numbers and the names in quotes. A value that can't work stops the build with a
// message that says why. Each value says what Polyend's firmware has, or Tracker+'s where Polyend's has
// nothing like it.

#pragma once

// ---- Voices --------------------------------------------------------------------------------------

// Voices that all the synths share. Polyend's firmware: 8.
// More doesn't slow anything down until they play. Past what the Tracker can keep up with, the synths
// cut out for a moment.
#define MY_TOTAL_VOICES 8

// The most that one synth can have. 1 to 8: the synth engines can't go past 8. Polyend's firmware: 8.
#define MY_VOICES_PER_SYNTH 8

// ---- What a new project starts with ---------------------------------------------------------------

// The synths: one MY_SYNTH_n line for each, numbered from 1 with none left out. As many lines, as many
// synths: at least 3, because a project file holds three synths, and at most 99, because the Pattern
// screen shows a synth as S1 to S99. More synths take more memory: a build that doesn't fit stops.
// The Global Mixer shows Synths 1 to 3 on its page 3, as Polyend's firmware does, and the others eight to
// a page after it. USB audio carries Synths 1 to 3; the others are in the master mix.
// Each line: the synth, then its voices. 0 voices = the synth is there but starts Off. A project saved
// before keeps its own.
// The synth is its name as the Tracker shows it, in quotes and capitals, such as "ACD", or its place in the
// Model list (1 = the first). A place gives another synth when engines are added to the card or taken off it.
// A place past the end of the list, or a name that isn't on your card, gets the first synth in the list.
// PERC can have only 1 voice.
// Polyend's firmware: 3 synths, WTFM, ACD and VAP, at 1 voice each. It has them as places 4, 1 and 3 of a list
// that has since been sorted by name, so its own places now give other synths.
#define MY_SYNTH_1  "WTFM", 1
#define MY_SYNTH_2  "ACD", 1
#define MY_SYNTH_3  "VAP", 1

// ---- Memory ------------------------------------------------------------------------------------------

// KiB of sample memory that the mods' own buffers take. Tracker+: 1024. Polyend's firmware gives all of it
// to samples. A build where the mods' buffers don't fit stops.
#define MY_MODS_MEMORY_KIB 1024

// KiB of sample memory that Live mode takes, in a build with it. Tracker+: 1280. The engine's own
// state comes first; the rest is its room for patterns. A build where that doesn't fit stops.
#define MY_LIVE_MEMORY_KIB 1280

// ---- The mods in the build ---------------------------------------------------------------------------

// 1 = the mod is in the firmware, 0 = it's left out. Polyend's firmware has none of them.
// A mod left out isn't in the Tracker's menus. A project keeps the settings of a mod that's left out, so they're
// there again in a build that has it. Leaving out Live mode gives its MY_LIVE_MEMORY_KIB back to samples; the
// others take none beyond MY_MODS_MEMORY_KIB, which stays as it's set.
// This is not the same as switching a mod Off on the Tracker (Config > Mods), which leaves it in the firmware.
// The names are the ones in Config > Mods. Synths is the WAVE, PHASE and DCO6 engines, not
// the MY_SYNTH_n lines above.
#define MY_MOD_ACID_FILL        1
#define MY_MOD_ARP_FILL         1
#define MY_MOD_COLOR_SONG       1
#define MY_MOD_COPY_TO_NEW      1
#define MY_MOD_GLOBAL_SWING     1
#define MY_MOD_HUMANIZE         1
#define MY_MOD_LEGATO           1
#define MY_MOD_LIVE_MODE        1
#define MY_MOD_MASTER_FX        1
#define MY_MOD_PNEM_QOL         1
#define MY_MOD_RESAMPLE         1
#define MY_MOD_SLICE_LOOP       1
#define MY_MOD_SONG_LOOP        1
#define MY_MOD_SYNTH_FX         1
#define MY_MOD_SYNTHS           1
#define MY_MOD_TEMPLATES        1
#define MY_MOD_TRACK_LENGTH     1
#define MY_MOD_VISUALIZER       1
#define MY_MOD_WEIGHTED_RANDOM  1
