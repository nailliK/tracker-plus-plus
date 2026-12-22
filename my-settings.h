// MY SETTINGS: change a value, save, then run ./build.sh
//
// Change only the numbers and the names in quotes. A value that can't work stops the build with a
// message that says why.

#pragma once

// ---- Voices --------------------------------------------------------------------------------------

// Voices that all the synths share. 1 to 96. Polyend's firmware: 8.
// More doesn't slow anything down until they play. Past what the Tracker can keep up with, the synths
// cut out for a moment.
#define MY_TOTAL_VOICES 16

// The most that one synth can have. 1 to 8: the synth engines can't go past 8. Polyend's firmware: 8 (all of
// the total).
#define MY_VOICES_PER_SYNTH 8

// ---- What a new project starts with ---------------------------------------------------------------

// Synths 1 to 6: the synth, then its voices. 0 voices = Off. A project saved before keeps its own.
// Polyend's firmware has 3 synths, at 1 voice each. It picks them by place in the Model list, which is in
// alphabetical order: the 4th, the 1st and the 3rd. With only Polyend's engines on the card, that's PERC,
// ACD and FAT. Polyend's 3 as settings here:
//   MY_SYNTH_1 "PERC", 1   MY_SYNTH_2 "ACD", 1   MY_SYNTH_3 "FAT", 1   and 4 to 6 at 0 voices (Off).
// The number of synths itself (6) is not a setting here: it is MT_SYNTH_PARTS in core/mods/modsBuild.h.
// PERC can have only 1 voice.
// The name is the one the Tracker shows, in capitals. One that isn't on your card gets another synth.
#define MY_SYNTH_1  "PERC", 1
#define MY_SYNTH_2  "ACD",  1
#define MY_SYNTH_3  "FAT",  1
#define MY_SYNTH_4  "WTFM", 1
#define MY_SYNTH_5  "VAP",  1
#define MY_SYNTH_6  "DIRT", 1
