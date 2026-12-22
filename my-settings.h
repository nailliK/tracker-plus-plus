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

// The synths: one MY_SYNTH_n line for each, numbered from 1 with none left out. As many lines, as many
// synths: 3 to 12. Not fewer than 3, because a project file holds three synths and CE's projects use all
// three; not more than 12, because the Global Mixer shows 12 (4 on page 3 and 8 on page 4).
// Each line: the synth, then its voices. 0 voices = the synth is there but starts Off. A project saved
// before keeps its own.
// Polyend's firmware has 3 synths, at 1 voice each. It picks them by place in the Model list, which is in
// alphabetical order: the 4th, the 1st and the 3rd. With only Polyend's engines on the card, that's PERC,
// ACD and FAT. Polyend's 3 as settings here, three lines and no more:
//   #define MY_SYNTH_1  "PERC", 1
//   #define MY_SYNTH_2  "ACD",  1
//   #define MY_SYNTH_3  "FAT",  1
// PERC can have only 1 voice.
// The name is the one the Tracker shows, in capitals. One that isn't on your card gets another synth.
#define MY_SYNTH_1  "PERC", 1
#define MY_SYNTH_2  "ACD",  1
#define MY_SYNTH_3  "FAT",  1
#define MY_SYNTH_4  "WTFM", 1
#define MY_SYNTH_5  "VAP",  1
#define MY_SYNTH_6  "DIRT", 1
